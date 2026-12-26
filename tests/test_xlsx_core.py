"""XLSX document model, cell-level replacement, hardening."""

import zipfile
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment

from redactor.office.xlsx import (
    XlsxDocument,
    apply_xlsx_replacements,
    harden_xlsx,
)


def _make_fixture(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Deals"
    ws["A1"] = "Counterparty"
    ws["B1"] = "Acme Holdings LLC"
    ws["A2"] = "Contact"
    ws["B2"] = "m.ellison@acme.example"
    ws["A3"] = "Value"
    ws["B3"] = 1250000  # numeric cell
    ws["B2"].comment = Comment("approved by Theodore Vance", "Reviewer")
    ws2 = wb.create_sheet("Notes")
    ws2["A1"] = "Lead partner Margaret Ellison signs off."
    wb.properties.creator = "Real Author"
    wb.save(str(path))


def test_canonical_text_covers_cells_and_sheets(tmp_path):
    path = tmp_path / "book.xlsx"
    _make_fixture(path)
    xdoc = XlsxDocument(path)
    assert "Acme Holdings LLC" in xdoc.text
    assert "m.ellison@acme.example" in xdoc.text
    assert "1250000" in xdoc.text          # numeric rendered to text
    assert "Margaret Ellison" in xdoc.text  # second sheet
    for ref in xdoc.cells:
        if ref.coord:
            cell = xdoc.wb[ref.sheet][ref.coord]
            from redactor.office.xlsx import _cell_text

            assert xdoc.text[ref.start : ref.end] == _cell_text(cell.value)


def test_cell_replacement(tmp_path):
    path = tmp_path / "book.xlsx"
    _make_fixture(path)
    xdoc = XlsxDocument(path)
    target = "Acme Holdings LLC"
    start = xdoc.text.index(target)
    out = tmp_path / "censored.xlsx"
    apply_xlsx_replacements(path, [(start, start + len(target), "Birch Corp")], out)
    new = XlsxDocument(out).text
    assert target not in new and "Birch Corp" in new
    assert "m.ellison@acme.example" in new  # untouched


def test_numeric_cell_coerced_to_string(tmp_path):
    path = tmp_path / "book.xlsx"
    _make_fixture(path)
    xdoc = XlsxDocument(path)
    start = xdoc.text.index("1250000")
    out = tmp_path / "censored.xlsx"
    report = apply_xlsx_replacements(path, [(start, start + 7, "[AMOUNT]")], out)
    assert report["coerced_cells"] == 1
    cell = load_workbook(str(out))["Deals"]["B3"]
    assert cell.value == "[AMOUNT]"


def test_harden_clears_metadata_and_comments(tmp_path):
    path = tmp_path / "book.xlsx"
    _make_fixture(path)
    harden_xlsx(path)
    wb = load_workbook(str(path))
    assert wb.properties.creator in (None, "")
    assert wb["Deals"]["B2"].comment is None
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
    assert not any(n.startswith("xl/comments") for n in names)
    assert "xl/workbook.xml" in names  # still valid


def test_comment_text_gone_after_harden(tmp_path):
    path = tmp_path / "book.xlsx"
    _make_fixture(path)
    harden_xlsx(path)
    with zipfile.ZipFile(path) as z:
        blob = b" ".join(z.read(n) for n in z.namelist())
    assert b"Theodore Vance" not in blob


def test_defined_name_constant_is_rewritten(tmp_path):
    """Workbook-level string constants must be edited, not only indexed."""
    from openpyxl.workbook.defined_name import DefinedName
    from redactor.office.service import _native_reread_leaks

    path = tmp_path / "names.xlsx"
    wb = Workbook()
    wb.active["A1"] = "Public body remains."
    wb.defined_names.add(DefinedName(name="HiddenParty", attr_text='"GlobexSecret99"'))
    wb.save(path)

    xdoc = XlsxDocument(path)
    assert "GlobexSecret99" in xdoc.text
    start = xdoc.text.index("GlobexSecret99")
    out = tmp_path / "attempted.xlsx"
    apply_xlsx_replacements(path, [(start, start + len("GlobexSecret99"), "[ORG]")], out)
    leftover = XlsxDocument(out).text
    assert "GlobexSecret99" not in leftover
    assert "[ORG]" in leftover
    assert "Public body remains." in leftover
    assert not _native_reread_leaks("xlsx", out, ["GlobexSecret99"])
    saved = load_workbook(str(out)).defined_names["HiddenParty"]
    assert saved.attr_text == '"[ORG]"'
    from redactor.office.xlsx import _defined_name_text, _excel_unquote

    assert _excel_unquote(saved.attr_text) == "[ORG]"
    assert _defined_name_text(saved) == "[ORG]"


def test_defined_name_embedded_quotes_and_partial_replacement(tmp_path):
    from openpyxl.workbook.defined_name import DefinedName

    path = tmp_path / "quotes.xlsx"
    wb = Workbook()
    wb.active["A1"] = "ok"
    wb.defined_names.add(DefinedName(name="Said", attr_text='"He said ""Hi"""'))
    wb.defined_names.add(DefinedName(name="Range", attr_text="Sheet1!$A$1"))
    wb.save(path)

    xdoc = XlsxDocument(path)
    start = xdoc.text.index("Hi")
    out = tmp_path / "out.xlsx"
    apply_xlsx_replacements(path, [(start, start + 2, "[X]")], out)
    saved = load_workbook(str(out))
    assert saved.defined_names["Said"].attr_text == '"He said ""[X]"""'
    assert saved.defined_names["Range"].attr_text == "Sheet1!$A$1"


def test_defined_name_expression_keeps_formula_tokens(tmp_path):
    """Concatenated string constants must stay an expression, not one quoted literal."""
    from openpyxl.formula.tokenizer import Tokenizer
    from openpyxl.workbook.defined_name import DefinedName

    path = tmp_path / "expr.xlsx"
    wb = Workbook()
    wb.active["A1"] = "ok"
    wb.defined_names.add(DefinedName(name="Name", attr_text='"Secret"&"Public"'))
    wb.save(path)

    xdoc = XlsxDocument(path)
    start = xdoc.text.index("Secret")
    out = tmp_path / "out.xlsx"
    apply_xlsx_replacements(path, [(start, start + len("Secret"), "[ORG]")], out)
    saved = load_workbook(str(out)).defined_names["Name"]
    assert saved.attr_text == '"[ORG]"&"Public"'
    tokens = Tokenizer("=" + saved.attr_text).items
    subtypes = [item.subtype for item in tokens]
    assert subtypes.count("TEXT") == 2
    assert any(item.type.startswith("OPERATOR") for item in tokens)


def _defined_name_xml(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read("xl/workbook.xml").decode("utf-8")


def test_sheet_scoped_defined_names_on_hidden_sheets_are_editable(tmp_path):
    """Sheet-local names live on worksheet.defined_names after reload.

    Independent workbook.xml is the leak oracle; the canonical reader is not.
    """
    from openpyxl.workbook.defined_name import DefinedName

    public = "PublicVisibleCell"
    hidden_secret = "ZypherHiddenName99"
    very_secret = "ZypherVeryHiddenName99"
    path = tmp_path / "scoped.xlsx"
    wb = Workbook()
    visible = wb.active
    visible.title = "Visible"
    visible["A1"] = public
    hidden = wb.create_sheet("Hidden")
    hidden["A1"] = "ok"
    hidden.sheet_state = "hidden"
    very = wb.create_sheet("VeryH")
    very["A1"] = "ok"
    very.sheet_state = "veryHidden"
    wb.defined_names.add(
        DefinedName(name="OnHidden", attr_text=f'"{hidden_secret}"', localSheetId=1)
    )
    hidden.defined_names.add(
        DefinedName(name="SheetLocal", attr_text=f'"{hidden_secret}"')
    )
    wb.defined_names.add(
        DefinedName(name="OnVeryH", attr_text=f'"{very_secret}"', localSheetId=2)
    )
    wb.save(path)

    xml = _defined_name_xml(path)
    assert hidden_secret in xml
    assert very_secret in xml

    xdoc = XlsxDocument(path)
    assert public in xdoc.text
    assert xdoc.text.count(hidden_secret) >= 2
    assert very_secret in xdoc.text

    out = tmp_path / "censored.xlsx"
    edits = []
    start = 0
    while True:
        idx = xdoc.text.find(hidden_secret, start)
        if idx < 0:
            break
        edits.append((idx, idx + len(hidden_secret), "[ORG]"))
        start = idx + 1
    start = xdoc.text.index(very_secret)
    edits.append((start, start + len(very_secret), "[ORG]"))
    apply_xlsx_replacements(path, edits, out)

    leftover = _defined_name_xml(out)
    assert hidden_secret not in leftover
    assert very_secret not in leftover
    assert leftover.count("[ORG]") >= 3
    with zipfile.ZipFile(out) as z:
        sheets = "\n".join(
            z.read(name).decode("utf-8")
            for name in z.namelist()
            if name.startswith("xl/worksheets/")
        )
    assert public in sheets
    assert hidden_secret not in sheets
    assert very_secret not in sheets
