"""Lay out an HWPX document as DOCX so dxpdf can draw its PDF proof.

Only the proof uses this. The censored file the user downloads stays HWPX.
Keeps what matters for reading a proof: page size and margins, paragraph
alignment, bold / italic / underline / size / colour, tables with merged
cells and column widths, embedded pictures, and header / footer text.
Notes, memos and other side stories go after the body so every word of the
source still appears in the proof (the proof check requires it).

Units: HWPUNIT is 1/7200 inch; charPr ``height`` is 1/100 pt.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from lxml import etree

from redactor.hwpx.document import (
    _PARSER,
    _P,
    _RUN,
    _T,
    HC,
    HP,
    _local,
    manifest_items,
    paragraph_segments,
    proof_safe_text,
    section_parts,
)

HH = "http://www.hancom.co.kr/hwpml/2011/head"
_EMU_PER_HWPUNIT = 914400 / 7200
_ALIGN = {"LEFT": "left", "CENTER": "center", "RIGHT": "right", "JUSTIFY": "justify", "DISTRIBUTE": "justify"}
# Story containers that are not drawn in the body flow.
_SIDE_STORIES = {"header", "footer", "footNote", "endNote", "memo", "hiddenComment"}


def _hp(tag: str) -> str:
    return f"{{{HP}}}{tag}"


def _emu(value, default: int = 0) -> int:
    try:
        return int(int(value) * _EMU_PER_HWPUNIT)
    except (TypeError, ValueError):
        return default


class _Styles:
    def __init__(self, header_xml: bytes | None):
        self.chars: dict[str, dict] = {}
        self.paras: dict[str, str] = {}
        if not header_xml:
            return
        root = etree.fromstring(header_xml, _PARSER)
        for el in root.iter():
            local = _local(el.tag)
            if local == "charPr" and el.get("id") is not None:
                info = {"color": el.get("textColor")}
                try:
                    info["size"] = int(el.get("height")) / 100
                except (TypeError, ValueError):
                    pass
                for child in el:
                    name = _local(child.tag)
                    if name in ("bold", "italic"):
                        info[name] = True
                    if name == "underline" and child.get("type", "NONE") != "NONE":
                        info["underline"] = True
                self.chars[el.get("id")] = info
            elif local == "paraPr" and el.get("id") is not None:
                align = next((c for c in el.iter() if _local(c.tag) == "align"), None)
                if align is not None:
                    self.paras[el.get("id")] = _ALIGN.get(align.get("horizontal", ""), "")


class _Converter:
    def __init__(self, z: zipfile.ZipFile):
        from docx import Document

        self.z = z
        names = set(z.namelist())
        self.styles = _Styles(z.read("Contents/header.xml") if "Contents/header.xml" in names else None)
        self.images = {
            item_id: href for item_id, (href, _media) in manifest_items(z).items() if href in names
        }
        self.doc = Document()
        self.side: list = []  # paragraphs of notes / memos, drawn after the body
        self.headers: list = []
        self.footers: list = []
        self.page_set = False

    # --- page ---------------------------------------------------------------

    def page(self, pagePr) -> None:
        if self.page_set:
            return
        self.page_set = True
        from docx.shared import Emu

        section = self.doc.sections[0]
        width, height = _emu(pagePr.get("width")), _emu(pagePr.get("height"))
        if pagePr.get("landscape") == "NARROWLY" or (width and height and width > height):
            width, height = max(width, height), min(width, height)
        if width and height:
            section.page_width, section.page_height = Emu(width), Emu(height)
        margin = next((c for c in pagePr if _local(c.tag) == "margin"), None)
        if margin is not None:
            section.left_margin = Emu(_emu(margin.get("left"), section.left_margin))
            section.right_margin = Emu(_emu(margin.get("right"), section.right_margin))
            section.top_margin = Emu(_emu(margin.get("top"), section.top_margin) + _emu(margin.get("header")))
            section.bottom_margin = Emu(_emu(margin.get("bottom"), section.bottom_margin) + _emu(margin.get("footer")))

    def text_width(self) -> int:
        s = self.doc.sections[0]
        return int(s.page_width - s.left_margin - s.right_margin)

    # --- paragraphs ---------------------------------------------------------

    def paragraph(self, container, p, width: int) -> None:
        """Draw one hp:p into ``container`` (document, cell, header...)."""
        out = container.add_paragraph()
        align = self.styles.paras.get(p.get("paraPrIDRef", ""))
        if align:
            from docx.enum.text import WD_ALIGN_PARAGRAPH

            out.alignment = {
                "left": WD_ALIGN_PARAGRAPH.LEFT,
                "center": WD_ALIGN_PARAGRAPH.CENTER,
                "right": WD_ALIGN_PARAGRAPH.RIGHT,
                "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
            }[align]
        out.paragraph_format.space_after = 0
        for run in p:
            if run.tag != _RUN:
                continue
            style = self.styles.chars.get(run.get("charPrIDRef", ""), {})
            for child in run:
                local = _local(child.tag)
                if child.tag == _T:
                    sub = etree.Element(_hp("p"))
                    r = etree.SubElement(sub, _RUN)
                    r.append(_copy_t(child))
                    text = proof_safe_text("".join(s.text for s in paragraph_segments(sub)))
                    if text:
                        self._styled_run(out, text, style)
                elif local == "secPr":
                    pagePr = next((c for c in child if _local(c.tag) == "pagePr"), None)
                    if pagePr is not None:
                        self.page(pagePr)
                elif local == "tbl":
                    self.table(container, child, width)
                    self.caption(container, child, width)
                    out = container.add_paragraph()
                elif local == "pic":
                    self.picture(out, child, width)
                    self.caption(container, child, width)
                elif local == "ctrl":
                    self.ctrl(child)
                elif local in _SIDE_STORIES:
                    self.ctrl(run)
                else:
                    # Shapes with text (rect / ellipse drawText, textart...).
                    for sub_list in child.iter(_hp("subList")):
                        if sub_list.getparent() is not None and _owner_story(sub_list) is None:
                            for inner in sub_list:
                                if inner.tag == _P:
                                    self.paragraph(container, inner, width)

    def _styled_run(self, out, text: str, style: dict) -> None:
        from docx.shared import Pt, RGBColor

        run = out.add_run(text)
        if style.get("bold"):
            run.bold = True
        if style.get("italic"):
            run.italic = True
        if style.get("underline"):
            run.underline = True
        if style.get("size"):
            run.font.size = Pt(style["size"])
        color = style.get("color") or ""
        if len(color) == 7 and color.startswith("#") and color.upper() != "#000000":
            try:
                run.font.color.rgb = RGBColor.from_string(color[1:].upper())
            except ValueError:
                pass

    def caption(self, container, obj, width: int) -> None:
        cap = _child(obj, "caption")
        if cap is None:
            return
        for sub in cap.iter(_hp("subList")):
            for p in sub:
                if p.tag == _P:
                    self.paragraph(container, p, width)

    def ctrl(self, ctrl) -> None:
        for story in ctrl:
            local = _local(story.tag)
            if local in _SIDE_STORIES:
                paras = [p for sub in story.iter(_hp("subList")) for p in sub if p.tag == _P]
                target = {"header": self.headers, "footer": self.footers}.get(local, self.side)
                target.extend(paras)

    # --- tables -------------------------------------------------------------

    def table(self, container, tbl, width: int) -> None:
        from docx.shared import Emu

        rows = [tr for tr in tbl if _local(tr.tag) == "tr"]
        try:
            n_rows = int(tbl.get("rowCnt")) or len(rows)
            n_cols = int(tbl.get("colCnt"))
        except (TypeError, ValueError):
            n_rows = len(rows)
            n_cols = max((len([c for c in tr if _local(c.tag) == "tc"]) for tr in rows), default=1)
        if n_rows < 1 or n_cols < 1:
            return
        table = container.add_table(rows=n_rows, cols=n_cols)
        table.style = "Table Grid"
        table.autofit = False
        col_width: dict[int, int] = {}
        for tr in rows:
            for tc in tr:
                if _local(tc.tag) != "tc":
                    continue
                addr = _child(tc, "cellAddr")
                span = _child(tc, "cellSpan")
                size = _child(tc, "cellSz")
                col = _int(addr, "colAddr")
                row = _int(addr, "rowAddr")
                cspan = max(1, _int(span, "colSpan", 1))
                rspan = max(1, _int(span, "rowSpan", 1))
                if not (0 <= row < n_rows and 0 <= col < n_cols):
                    continue
                if cspan == 1 and size is not None:
                    col_width.setdefault(col, _emu(size.get("width")))
                cell = table.cell(row, col)
                end_r = min(n_rows, row + rspan) - 1
                end_c = min(n_cols, col + cspan) - 1
                if (end_r, end_c) != (row, col):
                    cell = cell.merge(table.cell(end_r, end_c))
                cell_width = _emu(size.get("width")) if size is not None else width // n_cols
                first = cell.paragraphs[0]
                for sub in tc.iter(_hp("subList")):
                    if sub.getparent() is not tc:
                        continue
                    for p in sub:
                        if p.tag == _P:
                            self.paragraph(cell, p, cell_width or width // n_cols)
                if first.text == "" and len(cell.paragraphs) > 1:
                    first._element.getparent().remove(first._element)
        total = sum(col_width.values()) or 0
        scale = min(1.0, width / total) if total else 1.0
        for idx, column in enumerate(table.columns):
            w = col_width.get(idx)
            if w:
                for cell in column.cells:
                    cell.width = Emu(int(w * scale))

    # --- pictures -----------------------------------------------------------

    def picture(self, out, pic, width: int) -> None:
        from docx.shared import Emu

        img = next((e for e in pic.iter() if _local(e.tag) == "img"), None)
        href = self.images.get(img.get("binaryItemIDRef", "")) if img is not None else None
        if not href:
            return
        size = _child(pic, "curSz")
        if size is None or not int(size.get("width", "0") or 0):
            size = _child(pic, "sz")
        w = _emu(size.get("width")) if size is not None else 0
        h = _emu(size.get("height")) if size is not None else 0
        if w > width > 0:
            h = int(h * width / w)
            w = width
        try:
            out.add_run().add_picture(
                io.BytesIO(self.z.read(href)),
                width=Emu(w) if w else None,
                height=Emu(h) if h else None,
            )
        except Exception:
            # Formats python-docx cannot place (emf/wmf) are skipped; the
            # native proof guard still refuses when no engine can draw them.
            return

    # --- whole document -----------------------------------------------------

    def run(self) -> None:
        body = self.doc._body._body
        for child in list(body):
            if _local(child.tag) == "p":
                body.remove(child)
        width = None
        for name in section_parts(self.z.namelist()):
            root = etree.fromstring(self.z.read(name), _PARSER)
            for p in root:
                if p.tag == _P:
                    if width is None:
                        self._find_page(p)
                        width = self.text_width()
                    self.paragraph(self.doc, p, width)
        width = width or self.text_width()
        section = self.doc.sections[0]
        for paras, story in ((self.headers, section.header), (self.footers, section.footer)):
            if paras:
                story.is_linked_to_previous = False
                for p in paras:
                    self.paragraph(story, p, width)
        for p in self.side:
            self.paragraph(self.doc, p, width)

    def _find_page(self, p) -> None:
        pagePr = next((e for e in p.iter() if _local(e.tag) == "pagePr"), None)
        if pagePr is not None:
            self.page(pagePr)


def _owner_story(el):
    node = el.getparent()
    while node is not None:
        if _local(node.tag) in _SIDE_STORIES or _local(node.tag) == "tc":
            return node
        if node.tag == _P:
            return None
        node = node.getparent()
    return None


def _copy_t(t):
    return etree.fromstring(etree.tostring(t))


def _child(el, name: str):
    if el is None:
        return None
    return next((c for c in el if _local(c.tag) == name), None)


def _int(el, attr: str, default: int = 0) -> int:
    if el is None:
        return default
    try:
        return int(el.get(attr))
    except (TypeError, ValueError):
        return default


def hwpx_to_docx(source: str | Path, dest: str | Path) -> Path:
    dest = Path(dest)
    with zipfile.ZipFile(source) as z:
        conv = _Converter(z)
        conv.run()
    conv.doc.save(str(dest))
    return dest
