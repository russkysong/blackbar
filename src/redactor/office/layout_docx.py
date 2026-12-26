"""Lay out XLSX and PPTX as DOCX so dxpdf can draw a PDF proof.

Used only when LibreOffice cannot run. Without it, these formats used to get
a one-column text transcript (and were refused outright when they held a
picture). The layout here keeps what a reviewer needs to recognise the file:

- XLSX: one section per sheet (hidden sheets too, labelled), the used range
  as a grid with merged cells and relative column widths, pictures after the
  grid. Cells show the same text Blackbar redacts (formulas as written).
- PPTX: one page per slide at the slide's size. Shapes are grouped into rows
  by vertical overlap and placed side by side in proportion to their width,
  so a two-column slide stays two columns. Tables and pictures are drawn;
  hidden slides are labelled; speaker notes follow each slide.

Charts and vector drawings cannot be drawn here; the caller refuses those
files rather than drop them from the proof.
"""

from __future__ import annotations

import io
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.shared import Emu, Pt

_EMU_PER_INCH = 914400
_ALIGN = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "centerContinuous": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}


def _fix_widths(table, widths: list[int]) -> None:
    """Pin column widths: grid, cell widths, fixed layout, no indent.

    Renderers that lay tables out from tblGrid ignore per-cell widths, so a
    table python-docx makes would otherwise spread evenly over the page.
    """
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tbl = table._tbl
    grid = tbl.tblGrid
    for col, width in zip(grid.findall(qn("w:gridCol")), widths):
        col.set(qn("w:w"), str(max(1, width // 635)))
    pr = tbl.tblPr
    for tag in ("w:tblW", "w:tblLayout", "w:tblInd", "w:jc"):
        for old in pr.findall(qn(tag)):
            pr.remove(old)
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), str(sum(widths) // 635))
    tbl_w.set(qn("w:type"), "dxa")
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    ind = OxmlElement("w:tblInd")
    ind.set(qn("w:w"), "0")
    ind.set(qn("w:type"), "dxa")
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "left")
    for el in (tbl_w, jc, ind, layout):
        pr.append(el)
    for row in table.rows:
        for cell, width in zip(row.cells, widths):
            cell.width = Emu(width)


def _clear_body(doc) -> None:
    body = doc._body._body
    for child in list(body):
        if child.tag.endswith("}p"):
            body.remove(child)


def _text_width(section) -> int:
    return int(section.page_width - section.left_margin - section.right_margin)


def _label(container, text: str) -> None:
    para = container.add_paragraph()
    run = para.add_run(text)
    run.bold = True
    run.font.size = Pt(9)


def _picture(container, data: bytes, width: int, max_width: int) -> None:
    width = min(width or max_width, max_width)
    try:
        container.add_paragraph().add_run().add_picture(io.BytesIO(data), width=Emu(width))
    except Exception:
        # Pillow-unreadable formats: the caller's visual guard decides.
        return


# --- XLSX ------------------------------------------------------------------


def _col_width_units(ws, col: int) -> float:
    from openpyxl.utils import get_column_letter

    dim = ws.column_dimensions.get(get_column_letter(col))
    width = getattr(dim, "width", None) if dim is not None else None
    return float(width) if width else 9.0


def xlsx_to_docx(source: str | Path, dest: str | Path) -> Path:
    from openpyxl import load_workbook

    from redactor.office.xlsx import _cell_text

    wb = load_workbook(str(source))
    doc = Document()
    _clear_body(doc)
    first = True
    for ws in wb.worksheets:
        section = doc.sections[0] if first else doc.add_section()
        first = False
        cols = range(ws.min_column, ws.max_column + 1)
        landscape = len(cols) > 6
        if landscape and section.page_width < section.page_height:
            section.orientation = WD_ORIENT.LANDSCAPE
            section.page_width, section.page_height = section.page_height, section.page_width
        for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
            setattr(section, side, Emu(_EMU_PER_INCH // 2))
        hidden = (ws.sheet_state or "visible").lower() != "visible"
        _label(doc, f"Sheet: {ws.title}" + (" (hidden)" if hidden else ""))
        width = _text_width(section)

        rows = range(ws.min_row, ws.max_row + 1)
        has_cells = any(
            _cell_text(ws.cell(r, c).value) for r in rows for c in cols
        )
        if has_cells:
            table = doc.add_table(rows=len(rows), cols=len(cols))
            table.style = "Table Grid"
            table.autofit = False
            units = [_col_width_units(ws, c) for c in cols]
            total = sum(units) or 1.0
            widths = [int(width * u / total) for u in units]
            font = Pt(8 if len(cols) > 10 else 9)
            for ri, r in enumerate(rows):
                for ci, c in enumerate(cols):
                    cell = ws.cell(r, c)
                    text = _cell_text(cell.value)
                    out = table.cell(ri, ci)
                    out.width = Emu(widths[ci])
                    if not text:
                        continue
                    para = out.paragraphs[0]
                    run = para.add_run(text)
                    run.font.size = font
                    if cell.font is not None and cell.font.b:
                        run.bold = True
                    align = _ALIGN.get(getattr(cell.alignment, "horizontal", None) or "")
                    if align is not None:
                        para.alignment = align
            _fix_widths(table, widths)
            for merged in ws.merged_cells.ranges:
                r0, r1 = merged.min_row - ws.min_row, merged.max_row - ws.min_row
                c0, c1 = merged.min_col - ws.min_column, merged.max_col - ws.min_column
                if 0 <= r0 <= r1 < len(rows) and 0 <= c0 <= c1 < len(cols):
                    anchor = table.cell(r0, c0)
                    keep = anchor.text
                    merged_cell = anchor.merge(table.cell(r1, c1))
                    # merge() concatenates every cell's paragraphs; Excel
                    # shows only the anchor's value, which is all that exists.
                    if merged_cell.text != keep:
                        for para in merged_cell.paragraphs[1:]:
                            para._element.getparent().remove(para._element)
        for image in getattr(ws, "_images", []):
            try:
                data = image._data()
            except Exception:
                continue
            _picture(doc, data, int((getattr(image, "width", 0) or 0) * 9525), width)
    doc.save(str(dest))
    return Path(dest)


# --- PPTX ------------------------------------------------------------------


def _flatten_shapes(shapes, dx: int = 0, dy: int = 0):
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _flatten_shapes(shape.shapes, dx, dy)
            continue
        yield shape, (shape.left or 0) + dx, (shape.top or 0) + dy


def _shape_has_content(shape) -> bool:
    if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
        return True
    if getattr(shape, "has_table", False):
        return True
    return _is_picture(shape)


def _is_picture(shape) -> bool:
    try:
        shape.image  # noqa: B018 - raises when the shape is not a picture
        return True
    except Exception:
        return False


def _printable(text: str) -> str:
    """PowerPoint's soft line break is a vertical tab, which XML cannot hold."""
    return "".join(ch for ch in text.replace("\x0b", "\n") if ch in "\t\n\r" or ch >= " ")


def _fill_text(cell, text_frame) -> None:
    first = True
    for paragraph in text_frame.paragraphs:
        para = cell.paragraphs[0] if first else cell.add_paragraph()
        first = False
        if paragraph.alignment is not None:
            name = str(paragraph.alignment).split(".")[-1].split(" ")[0].lower()
            align = _ALIGN.get(name)
            if align is not None:
                para.alignment = align
        runs = paragraph.runs
        if not runs:
            # Line breaks and fields leave runs short of the visible text.
            if paragraph.text:
                para.add_run(_printable(paragraph.text))
            continue
        if "".join(r.text for r in runs) != paragraph.text:
            para.add_run(_printable(paragraph.text))
            continue
        for src in runs:
            run = para.add_run(_printable(src.text))
            if src.font.bold:
                run.bold = True
            if src.font.italic:
                run.italic = True
            if src.font.size:
                run.font.size = Pt(min(src.font.size.pt, 40))


def _fill_cell(cell, shape, width: int) -> None:
    if _is_picture(shape):
        try:
            cell.paragraphs[0].add_run().add_picture(
                io.BytesIO(shape.image.blob), width=Emu(min(int(shape.width or width), width))
            )
        except Exception:
            pass
        return
    if getattr(shape, "has_table", False):
        rows = list(shape.table.rows)
        n_cols = len(shape.table.columns)
        inner = cell.add_table(rows=len(rows), cols=n_cols)
        inner.style = "Table Grid"
        for ri, row in enumerate(rows):
            for ci, src in enumerate(row.cells):
                if ci < n_cols:
                    _fill_text(inner.cell(ri, ci), src.text_frame)
        return
    _fill_text(cell, shape.text_frame)


def _slide_rows(items):
    """Group (shape, left, top) items into rows by vertical overlap."""
    rows: list[list] = []
    bottom = None
    for item in sorted(items, key=lambda it: (it[2], it[1])):
        shape, _left, top = item
        height = int(shape.height or 0)
        if rows and bottom is not None and top < bottom:
            rows[-1].append(item)
            bottom = max(bottom, top + height)
        else:
            rows.append([item])
            bottom = top + height
    return [sorted(row, key=lambda it: it[1]) for row in rows]


def pptx_to_docx(source: str | Path, dest: str | Path) -> Path:
    from pptx import Presentation

    from redactor.office.proof_backends import _pptx_slide_hidden

    prs = Presentation(str(source))
    doc = Document()
    _clear_body(doc)
    section = doc.sections[0]
    slide_w = int(prs.slide_width or 9144000)
    slide_h = int(prs.slide_height or 6858000)
    section.orientation = WD_ORIENT.LANDSCAPE if slide_w > slide_h else WD_ORIENT.PORTRAIT
    section.page_width, section.page_height = Emu(slide_w), Emu(slide_h)
    margin = _EMU_PER_INCH * 3 // 10
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Emu(margin))
    width = _text_width(section)
    scale = width / max(1, slide_w - 2 * margin)

    for index, slide in enumerate(prs.slides, start=1):
        if index > 1:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        if _pptx_slide_hidden(slide):
            _label(doc, f"Slide {index} (hidden)")
        items = [it for it in _flatten_shapes(slide.shapes) if _shape_has_content(it[0])]
        y = margin
        for row in _slide_rows(items):
            row_top = min(top for _s, _l, top in row)
            gap_y = int((row_top - y) * scale)
            if gap_y > _EMU_PER_INCH // 20:
                spacer = doc.add_paragraph()
                spacer.paragraph_format.space_before = Emu(0)
                spacer.paragraph_format.space_after = Emu(0)
                spacer.paragraph_format.line_spacing = Emu(min(gap_y, slide_h))
            y = max(row_top + int(s.height or 0) for s, _l, row_top in row)
            cells: list[tuple[object | None, int]] = []
            cursor = margin
            for shape, left, _top in row:
                gap = int((left - cursor) * scale)
                if gap > _EMU_PER_INCH // 10:
                    cells.append((None, gap))
                cells.append((shape, max(_EMU_PER_INCH // 2, int((shape.width or 0) * scale))))
                cursor = max(cursor, left + int(shape.width or 0))
            total = sum(w for _, w in cells)
            if total > width:
                cells = [(s, int(w * width / total)) for s, w in cells]
            table = doc.add_table(rows=1, cols=len(cells))
            table.autofit = False
            _fix_widths(table, [w for _, w in cells])
            for ci, (shape, w) in enumerate(cells):
                if shape is not None:
                    _fill_cell(table.cell(0, ci), shape, w)
        if slide.has_notes_slide:
            notes = [
                s for s in slide.notes_slide.shapes
                if getattr(s, "has_text_frame", False) and s.text_frame.text.strip()
            ]
            if notes:
                _label(doc, "Speaker notes")
                for shape in notes:
                    for paragraph in shape.text_frame.paragraphs:
                        if paragraph.text.strip():
                            run = doc.add_paragraph().add_run(paragraph.text)
                            run.font.size = Pt(10)
    doc.save(str(dest))
    return Path(dest)


LAYOUTS = {".xlsx": xlsx_to_docx, ".pptx": pptx_to_docx}
