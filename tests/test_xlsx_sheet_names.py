"""Sheet names are text: they are scanned, redacted, and formulas follow the rename.

Before: a tab named after a client ("Robert Kim") was not in the canonical
text, so the native workbook kept it and the PDF proof printed it; export
was blocked by verification with no way to accept it.
"""

from openpyxl import Workbook, load_workbook

from redactor.office.xlsx import XlsxDocument, apply_xlsx_replacements


def _book(path, title="Robert Kim"):
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws["A1"] = "Signed by Robert Kim"
    ws["B1"] = 100
    other = wb.create_sheet("Summary")
    other["A1"] = f"='{title}'!B1*2"
    other["A2"] = f"=SUM('{title}'!B1:B1)"
    wb.save(path)


def test_sheet_names_are_in_the_canonical_text_after_cells(tmp_path):
    path = tmp_path / "book.xlsx"
    _book(path)
    doc = XlsxDocument(path)
    assert doc.text.splitlines()[-2:] == ["Robert Kim", "Summary"]
    # Cell offsets come first and are unchanged by the titles.
    assert doc.text.startswith("Signed by Robert Kim\n100\n")


def test_redacted_sheet_is_renamed_and_formulas_follow(tmp_path):
    src, out = tmp_path / "book.xlsx", tmp_path / "out.xlsx"
    _book(src)
    doc = XlsxDocument(src)
    title_at = doc.text.rindex("Robert Kim")
    cell_at = doc.text.index("Robert Kim")
    apply_xlsx_replacements(
        src,
        [(cell_at, cell_at + 10, "David Ross"), (title_at, title_at + 10, "David Ross")],
        out,
    )
    wb = load_workbook(out)
    assert wb.sheetnames == ["David Ross", "Summary"]
    assert wb["David Ross"]["A1"].value == "Signed by David Ross"
    assert wb["Summary"]["A1"].value == "='David Ross'!B1*2"
    assert wb["Summary"]["A2"].value == "=SUM('David Ross'!B1:B1)"


def test_unusable_sheet_name_falls_back_to_sheet_n(tmp_path):
    src, out = tmp_path / "book.xlsx", tmp_path / "out.xlsx"
    _book(src)
    doc = XlsxDocument(src)
    title_at = doc.text.rindex("Robert Kim")
    # A stand-in made only of forbidden characters, then one that collides.
    apply_xlsx_replacements(src, [(title_at, title_at + 10, "[]*?")], out)
    assert load_workbook(out).sheetnames == ["Sheet1", "Summary"]
    apply_xlsx_replacements(src, [(title_at, title_at + 10, "Summary")], out)
    names = load_workbook(out).sheetnames
    assert names[1] == "Summary" and names[0] != "Summary" and "Robert Kim" not in names


def test_client_named_tab_exports_without_leaks(tmp_path, monkeypatch):
    import io
    import re
    import time
    import zipfile

    import fitz
    from starlette.testclient import TestClient

    monkeypatch.setenv("REDACTOR_PSEUDONYMS_PATH", str(tmp_path / "vault.json"))
    from redactor.config import get_settings

    get_settings.cache_clear()
    from redactor.api.app import create_app

    src = tmp_path / "book.xlsx"
    _book(src)
    client = TestClient(create_app(sessions_dir=tmp_path / "s"), base_url="http://127.0.0.1:8000")
    doc = client.post(
        "/api/v1/documents",
        files={"file": ("book.xlsx", src.read_bytes(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()["meta"]["id"]
    client.post(f"/api/v1/documents/{doc}/detect", json={"level": "standard"})
    for _ in range(240):
        if client.get(f"/api/v1/jobs/{doc}").json()["status"] != "running":
            break
        time.sleep(0.25)
    ids = [p["id"] for p in client.get(f"/api/v1/documents/{doc}/proposals").json()["proposals"]]
    client.patch(f"/api/v1/documents/{doc}/proposals", json={"ids": ids, "status": "accepted"})
    response = client.post(f"/api/v1/documents/{doc}/export", json={"mode": "box"})
    assert response.status_code == 200, response.text

    pdf = client.get(f"/api/v1/documents/{doc}/export/redacted.pdf").content
    proof = "".join(page.get_text() for page in fitz.open(stream=pdf, filetype="pdf"))
    native = zipfile.ZipFile(io.BytesIO(client.get(f"/api/v1/documents/{doc}/export/censored.xlsx").content))
    raw = "".join(native.read(n).decode("utf8", "ignore") for n in native.namelist() if n.endswith(".xml"))
    assert "Robert Kim" not in re.sub(r"\s+", " ", proof)
    assert "Robert Kim" not in raw
    get_settings.cache_clear()
