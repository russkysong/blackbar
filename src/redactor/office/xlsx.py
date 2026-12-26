"""XLSX canonical text, cell-level offset-exact replacement, hardening.

The spreadsheet analog of redactor.docx: one canonical string over every
non-empty cell value (sheet → row → column order) plus defined-name values,
with an offset index back to (sheet, coordinate). Detection offsets become
exact per-cell edits.

The canonical text is built from the EDITABLE workbook (formulas as their
"=..." text, numbers as their literal value), so what is detected is exactly
what is edited — offset-exact. Limitation (documented, "match original"):
replacing part of a numeric or formula cell turns it into a string, and a
formula elsewhere that referenced it will show a stale value in the proof.
The PDF proof verification and a native openpyxl re-read both operate on this
same representation, so safety is never over-claimed.
"""

from __future__ import annotations

import datetime as _dt
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    return str(value)


def _excel_unquote(attr_text: str) -> str | None:
    """Decoded inner text when attr_text is a single Excel string constant."""
    if not attr_text:
        return None
    try:
        from openpyxl.formula.tokenizer import Tokenizer

        tokens = Tokenizer("=" + attr_text).items
    except Exception:
        return None
    if len(tokens) == 1 and tokens[0].subtype == "TEXT":
        if len(attr_text) >= 2 and attr_text[0] == '"' and attr_text[-1] == '"':
            return attr_text[1:-1].replace('""', '"')
    return None


def _defined_name_text(defn) -> str:
    attr = getattr(defn, "attr_text", "") or ""
    inner = _excel_unquote(attr)
    if inner is not None:
        return inner
    return attr or _cell_text(getattr(defn, "value", None))


def _defined_name_attr_text(original_attr: str, new_text: str) -> str:
    """Encode once. new_text is the decoded spliced value."""
    if _excel_unquote(original_attr) is not None:
        return '"' + new_text.replace('"', '""') + '"'
    return new_text


@dataclass(frozen=True)
class CellRef:
    start: int
    end: int  # exclusive
    sheet: str
    coord: str  # e.g. "B7"; "" for a defined name or a sheet title
    name: str = ""  # defined-name key, when coord == ""
    title: bool = False  # the worksheet's own name ("Robert Kim" as a tab)


class XlsxDocument:
    """Canonical text with offsets mapping back to worksheet cells."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.wb = load_workbook(str(self.path))  # editable (formulas preserved)
        self.cells: list[CellRef] = []
        parts: list[str] = []
        offset = 0
        for ws in self.wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    text = _cell_text(cell.value)
                    if not text:
                        continue
                    self.cells.append(
                        CellRef(offset, offset + len(text), ws.title, cell.coordinate)
                    )
                    parts.append(text)
                    offset += len(text) + 1
        for name, defn in self.wb.defined_names.items():
            text = _defined_name_text(defn)
            if not text:
                continue
            self.cells.append(CellRef(offset, offset + len(text), "", "", name))
            parts.append(text)
            offset += len(text) + 1
        for ws in self.wb.worksheets:
            for name, defn in ws.defined_names.items():
                text = _defined_name_text(defn)
                if not text:
                    continue
                self.cells.append(CellRef(offset, offset + len(text), ws.title, "", name))
                parts.append(text)
                offset += len(text) + 1
        # Sheet names are text a reader sees (tabs, the proof's "Sheet:" label,
        # docProps). They go last, so offsets of cells stored by earlier
        # sessions never move.
        for ws in self.wb.worksheets:
            self.cells.append(CellRef(offset, offset + len(ws.title), ws.title, "", title=True))
            parts.append(ws.title)
            offset += len(ws.title) + 1
        self.text = "\n".join(parts)

    def slices_for(self, start: int, end: int) -> list[tuple[CellRef, int, int]]:
        out: list[tuple[CellRef, int, int]] = []
        for ref in self.cells:
            s = max(start, ref.start)
            e = min(end, ref.end)
            if s < e:
                out.append((ref, s - ref.start, e - ref.start))
        return out


def apply_xlsx_replacements(
    src: str | Path,
    edits: list[tuple[int, int, str]],
    out: str | Path,
) -> dict:
    """Apply (start, end, replacement) edits over XlsxDocument(src).text.

    Returns {"applied": int, "coerced_cells": int} — coerced counts cells
    whose numeric/formula value became a string because a replacement was
    spliced into it."""
    xdoc = XlsxDocument(src)
    for start, end, _ in edits:
        if not 0 <= start < end <= len(xdoc.text) + 1:
            raise ValueError(f"edit ({start}, {end}) outside canonical text")

    # Group per cell: (local_start, local_end, replacement_or_None).
    per_cell: dict[int, list[tuple[int, int, str | None]]] = {}
    ref_by_idx: dict[int, CellRef] = {}
    for i, ref in enumerate(xdoc.cells):
        ref_by_idx[i] = ref
    index_of = {id(ref): i for i, ref in enumerate(xdoc.cells)}

    for start, end, replacement in sorted(edits):
        slices = xdoc.slices_for(start, end)
        for j, (ref, ls, le) in enumerate(slices):
            idx = index_of[id(ref)]
            per_cell.setdefault(idx, []).append(
                (ls, le, replacement if j == 0 else None)
            )

    coerced = 0
    renames: dict[str, str] = {}
    for idx, local_edits in per_cell.items():
        ref = ref_by_idx[idx]
        if ref.title:
            renames[ref.sheet] = _splice(ref.sheet, local_edits)
            continue
        if not ref.coord:
            if ref.sheet:
                defn = xdoc.wb[ref.sheet].defined_names[ref.name]
            else:
                defn = xdoc.wb.defined_names[ref.name]
            original_text = _defined_name_text(defn)
            new_text = _splice(original_text, local_edits)
            defn.attr_text = _defined_name_attr_text(
                getattr(defn, "attr_text", "") or "", new_text
            )
            continue
        cell = xdoc.wb[ref.sheet][ref.coord]
        original_text = _cell_text(cell.value)
        new_text = _splice(original_text, local_edits)
        if not isinstance(cell.value, str) and new_text != original_text:
            coerced += 1
        cell.value = new_text

    _rename_sheets(xdoc.wb, renames)
    xdoc.wb.save(str(out))
    return {"applied": len(edits), "coerced_cells": coerced}


_SHEET_FORBIDDEN = str.maketrans({c: " " for c in "[]:*?/\\"})


def _rename_sheets(wb, renames: dict[str, str]) -> None:
    """Rename redacted sheets and repoint formulas and defined names at them.

    Excel names hold at most 31 characters, none of []:*?/\\, and are unique;
    a name that cannot be kept becomes "Sheet<n>".
    """
    if not renames:
        return
    taken = {ws.title for ws in wb.worksheets if ws.title not in renames}
    final: dict[str, str] = {}
    for index, ws in enumerate(wb.worksheets, 1):
        if ws.title not in renames:
            continue
        new = " ".join(renames[ws.title].translate(_SHEET_FORBIDDEN).split())[:31].strip("'")
        if not new or new in taken:
            new = next(f"Sheet{n}" for n in range(index, index + len(wb.worksheets) + 2)
                       if f"Sheet{n}" not in taken)
        taken.add(new)
        final[ws.title] = new
    for old, new in final.items():
        wb[old].title = new

    def repoint(formula: str) -> str:
        for old, new in final.items():
            quoted = "'" + new.replace("'", "''") + "'"
            formula = formula.replace("'" + old.replace("'", "''") + "'!", quoted + "!")
            formula = re.sub(r"(?<![\w'.])" + re.escape(old) + r"!", lambda _m: quoted + "!", formula)
        return formula

    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    cell.value = repoint(cell.value)
        for defn in ws.defined_names.values():
            if getattr(defn, "attr_text", None):
                defn.attr_text = repoint(defn.attr_text)
    for defn in wb.defined_names.values():
        if getattr(defn, "attr_text", None):
            defn.attr_text = repoint(defn.attr_text)


def _splice(text: str, edits: list[tuple[int, int, str | None]]) -> str:
    covered: set[int] = set()
    emit_at: dict[int, str] = {}
    for ls, le, replacement in edits:
        covered.update(range(ls, le))
        if replacement is not None:
            emit_at[ls] = replacement
    out = []
    for i, ch in enumerate(text):
        if i in emit_at:
            out.append(emit_at[i])
        if i not in covered:
            out.append(ch)
    if len(text) in emit_at:
        out.append(emit_at[len(text)])
    return "".join(out)


# --- hardening -------------------------------------------------------------


def _match_table_headers(ws) -> None:
    """A table keeps its own copy of each column header: make it follow the cell.

    Excel repairs a file whose table columns are blank or repeat, as two redacted
    headers do, so such a table becomes plain cells.
    """
    for table in list(ws.tables.values()):
        if not table.headerRowCount or not table.tableColumns:
            continue
        headers = ["" if cell.value is None else str(cell.value) for cell in ws[table.ref][0]]
        if headers == [column.name for column in table.tableColumns]:
            continue
        if "" in headers or len({h.casefold() for h in headers}) < len(headers):
            del ws.tables[table.name]
            continue
        for column, header in zip(table.tableColumns, headers):
            column.name = header


def harden_xlsx(path: str | Path) -> dict:
    """Clear core-property metadata and strip comment/author parts in place."""
    path = Path(path)
    wb = load_workbook(str(path))
    props = wb.properties
    # Empty string, not None: openpyxl resets some fields (e.g. creator) to a
    # default placeholder when set to None.
    for attr in (
        "creator", "lastModifiedBy", "title", "subject", "description",
        "keywords", "category", "identifier", "contentStatus", "manager",
        "company",
    ):
        try:
            setattr(props, attr, "")
        except Exception:
            pass
    # Drop cell comments (they carry author + free text).
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.comment is not None:
                    cell.comment = None
        _match_table_headers(ws)
    wb.save(str(path))
    return {"dropped_parts": _zip_strip_xlsx(path)}


def _zip_strip_xlsx(path: Path) -> list[str]:
    import re

    with zipfile.ZipFile(path) as zin:
        names = list(zin.namelist())
    drop = [
        n
        for n in names
        if n.startswith("xl/comments")
        or n.startswith("xl/threadedComments")
        or n.startswith("xl/persons")
        or n == "docProps/custom.xml"
    ]
    has_app = "docProps/app.xml" in names
    if not drop and not has_app:
        return []
    drop_set = set(drop)
    with tempfile.NamedTemporaryFile(suffix=path.suffix, dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                name = item.filename
                if name in drop_set:
                    continue
                data = zin.read(name)
                if name == "[Content_Types].xml":
                    text = data.decode("utf-8", "ignore")
                    for part in drop_set:
                        text = re.sub(
                            r'<Override PartName="/' + re.escape(part) + r'"[^>]*/>', "", text
                        )
                    data = text.encode("utf-8")
                elif name.endswith(".rels"):
                    text = data.decode("utf-8", "ignore")
                    for part in drop_set:
                        base = part.split("/")[-1]
                        text = re.sub(
                            r'<Relationship[^>]*Target="[^"]*' + re.escape(base) + r'"[^>]*/>',
                            "",
                            text,
                        )
                    data = text.encode("utf-8")
                elif name == "docProps/app.xml":
                    text = data.decode("utf-8", "ignore")
                    text = re.sub(r"<Company>.*?</Company>", "<Company></Company>", text, flags=re.DOTALL)
                    text = re.sub(r"<Manager>.*?</Manager>", "<Manager></Manager>", text, flags=re.DOTALL)
                    data = text.encode("utf-8")
                zout.writestr(item, data)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return sorted(drop_set)
