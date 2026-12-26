"""Independent proof-content attacks.

ZIP XML and PDF extraction are the leak oracles. The application's canonical
reader is not. Simulated layout backends are labeled as such.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from openpyxl.workbook.defined_name import DefinedName
from pptx import Presentation
from pptx.util import Inches

import redactor.service as service
from redactor.api.app import create_app
from redactor.office import convert
from redactor.office import proof_backends as pb
from redactor.office.convert import proof_available_for
from redactor.session.store import SessionStore

pytestmark = pytest.mark.skipif(
    not proof_available_for(".pptx"),
    reason="no PDF proof backend for Office files",
)

PUBLIC = "PublicSlideClause"
SECRET = "ZypherSecret99"
AZ1 = "PublicAzOneSentinel"
HIDDEN = "UniqueHiddenSheetSentinel"


def _zip_xml(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return "\n".join(
            z.read(name).decode("utf-8", "replace")
            for name in z.namelist()
            if name.endswith(".xml")
        )


def _pdf_text(path: Path) -> str:
    with fitz.open(path) as doc:
        return "".join(page.get_text() for page in doc)


def _inject_notes_textbox(src: Path, dest: Path, text: str) -> None:
    extra = (
        "<p:sp>"
        '<p:nvSpPr><p:cNvPr id="99" name="Extra Notes Box"/>'
        '<p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        "<p:spPr><a:xfrm><a:off x='457200' y='4114800'/>"
        "<a:ext cx='7315200' cy='914400'/></a:xfrm></p:spPr>"
        "<p:txBody><a:bodyPr/><a:lstStyle/>"
        f"<a:p><a:r><a:t>{text}</a:t></a:r></a:p>"
        "</p:txBody></p:sp>"
    )
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if name == "ppt/notesSlides/notesSlide1.xml":
                data = data.replace(b"</p:spTree>", extra.encode("utf-8") + b"</p:spTree>")
            zout.writestr(name, data)


def _pptx_notes(path: Path, slide_text: str, note_text: str) -> None:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1))
    box.text_frame.text = slide_text
    slide.notes_slide.notes_text_frame.text = note_text
    prs.save(str(path))


def _relocate_notes(src: Path, dest: Path) -> None:
    old_part = "ppt/notesSlides/notesSlide1.xml"
    old_rels = "ppt/notesSlides/_rels/notesSlide1.xml.rels"
    new_part = "ppt/notes/custom.xml"
    new_rels = "ppt/notes/_rels/custom.xml.rels"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if name == old_part:
                zout.writestr(new_part, data)
                continue
            if name == old_rels:
                zout.writestr(new_rels, data)
                continue
            if name == "ppt/slides/_rels/slide1.xml.rels":
                data = data.replace(
                    b'Target="../notesSlides/notesSlide1.xml"',
                    b'Target="../notes/custom.xml"',
                )
            if name == "[Content_Types].xml":
                data = data.replace(
                    b"/ppt/notesSlides/notesSlide1.xml",
                    b"/ppt/notes/custom.xml",
                )
            zout.writestr(name, data)


def _export_search(tmp_path: Path, filename: str, data: bytes, secret: str):
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(filename, data)
    created = service.redact_text_everywhere(store, doc_id, secret)
    assert created, f"search did not find {secret!r}"
    out, _manifest, result = service.export_document(store, doc_id, mode="box")
    return store, doc_id, out, result


def test_export_removes_extra_notes_textbox_from_zip(tmp_path):
    base = tmp_path / "base.pptx"
    _pptx_notes(base, f"{PUBLIC} and {SECRET}", "Placeholder only")
    src = tmp_path / "extra.pptx"
    _inject_notes_textbox(base, src, SECRET)
    store, doc_id, proof, result = _export_search(tmp_path, "extra.pptx", src.read_bytes(), SECRET)
    assert result.safe
    censored = store.censored_office(doc_id, "pptx")
    blob = _zip_xml(censored)
    assert SECRET not in blob
    assert PUBLIC in blob
    assert SECRET not in _pdf_text(proof)
    assert PUBLIC in _pdf_text(proof)


def test_export_removes_sheet_scoped_defined_names_from_workbook_xml(tmp_path):
    path = tmp_path / "scoped.xlsx"
    wb = Workbook()
    visible = wb.active
    visible.title = "Visible"
    visible["A1"] = PUBLIC
    hidden = wb.create_sheet("Hidden")
    hidden["A1"] = "ok"
    hidden.sheet_state = "hidden"
    very = wb.create_sheet("VeryH")
    very["A1"] = "ok"
    very.sheet_state = "veryHidden"
    wb.defined_names.add(DefinedName(name="OnHidden", attr_text=f'"{SECRET}"', localSheetId=1))
    hidden.defined_names.add(DefinedName(name="SheetLocal", attr_text=f'"{SECRET}"'))
    wb.defined_names.add(DefinedName(name="OnVeryH", attr_text=f'"{SECRET}"', localSheetId=2))
    wb.save(path)
    store, doc_id, proof, result = _export_search(tmp_path, "scoped.xlsx", path.read_bytes(), SECRET)
    assert result.safe
    censored = store.censored_office(doc_id, "xlsx")
    with zipfile.ZipFile(censored) as z:
        workbook = z.read("xl/workbook.xml").decode("utf-8")
        sheets = "\n".join(
            z.read(name).decode("utf-8")
            for name in z.namelist()
            if name.startswith("xl/worksheets/")
        )
    assert SECRET not in workbook
    assert SECRET not in sheets
    assert PUBLIC in sheets
    assert PUBLIC in _pdf_text(proof)


def test_relocated_notes_part_is_found_and_redacted(tmp_path):
    base = tmp_path / "base.pptx"
    _pptx_notes(base, PUBLIC, SECRET)
    src = tmp_path / "relocated.pptx"
    _relocate_notes(base, src)
    with zipfile.ZipFile(src) as z:
        assert "ppt/notes/custom.xml" in z.namelist()
        assert SECRET in z.read("ppt/notes/custom.xml").decode("utf-8")
    store, doc_id, proof, result = _export_search(
        tmp_path, "relocated.pptx", src.read_bytes(), SECRET
    )
    assert result.safe
    censored = store.censored_office(doc_id, "pptx")
    blob = _zip_xml(censored)
    assert SECRET not in blob
    assert PUBLIC in blob
    assert SECRET not in _pdf_text(proof)
    assert PUBLIC in _pdf_text(proof)


_PPTX_UPLOAD_TYPE = (
    "application/vnd.openxmlformats-officedocument.presentationml.presentation"
)
_UNAVAILABLE = {400, 404, 409, 422}
_DOWNLOAD_GETS = (
    "",
    "/file",
    "/preview.pdf",
    "/export/redacted.pdf",
    "/export/manifest.json",
    "/export/receipt.json",
    "/export/legend.json",
    "/export/censored.pptx",
)


def _upload_pptx(client: TestClient, name: str, data: bytes):
    return client.post(
        "/api/v1/documents",
        files={"file": (name, io.BytesIO(data), _PPTX_UPLOAD_TYPE)},
    )


def _pptx_notes_with_picture(path: Path) -> Path:
    from PIL import Image

    img = path.parent / "dot.png"
    Image.new("RGB", (40, 40), "red").save(img)
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text_frame.text = PUBLIC
    slide.shapes.add_picture(str(img), Inches(1), Inches(3), Inches(1), Inches(1))
    slide.notes_slide.notes_text_frame.text = SECRET
    prs.save(str(path))
    return path


def _pptx_notes_with_chart(path: Path) -> Path:
    """A chart no local proof engine here can draw: the upload must refuse."""
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text_frame.text = PUBLIC
    data = CategoryChartData()
    data.categories = ["a", "b"]
    data.add_series("s", (1, 2))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(3), Inches(4), Inches(3), data)
    slide.notes_slide.notes_text_frame.text = SECRET
    prs.save(str(path))
    return path


def _payload_is_finished_artifact(body: bytes) -> bool:
    if body.startswith(b"%PDF") or body.startswith(b"PK\x03\x04"):
        return True
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    if data.get("exported") is True or data.get("extraction_safe") is True:
        return True
    return data.get("status") in {"done", "complete", "verified"}


def _assert_download_routes_unavailable(client: TestClient, doc_id: str) -> None:
    base = f"/api/v1/documents/{doc_id}"
    responses = [client.get(base + suffix) for suffix in _DOWNLOAD_GETS]
    responses.append(client.get(f"/api/v1/jobs/{doc_id}"))
    responses.append(client.post(f"{base}/export", json={}))
    responses.append(client.post(f"{base}/preview", json={}))
    for resp in responses:
        assert resp.status_code in _UNAVAILABLE, resp.text
        assert not _payload_is_finished_artifact(resp.content)


def test_notes_plus_undrawable_chart_refuses_and_leaves_no_download(tmp_path, monkeypatch):
    monkeypatch.setattr(convert, "soffice_status", lambda *a, **k: (False, "blocked"))
    monkeypatch.setattr(convert, "soffice_available", lambda: False)
    src = _pptx_notes_with_chart(tmp_path / "notes-image.pptx")
    store = SessionStore(tmp_path / "sessions")
    with pytest.raises(convert.ConversionError, match="visual"):
        store.create_document("notes-image.pptx", src.read_bytes())
    leftovers = list((tmp_path / "sessions").rglob("*")) if (tmp_path / "sessions").exists() else []
    assert not any(path.suffix in {".pdf", ".pptx", ".json"} for path in leftovers)


def test_refused_upload_download_routes_are_unavailable(tmp_path, monkeypatch):
    issued = iter(["aaaaaaaaaaaa", "bbbbbbbbbbbb"])
    monkeypatch.setattr(
        "redactor.session.store.uuid.uuid4",
        lambda: SimpleNamespace(hex=next(issued) + "deadbeefcafebabe"),
    )
    sessions = tmp_path / "sessions"
    client = TestClient(create_app(sessions_dir=sessions))

    ok = tmp_path / "notes.pptx"
    _pptx_notes(ok, PUBLIC, SECRET)
    uploaded = _upload_pptx(client, "notes.pptx", ok.read_bytes())
    assert uploaded.status_code == 200, uploaded.text
    control_id = uploaded.json()["meta"]["id"]
    assert control_id == "aaaaaaaaaaaa"
    source_pdf = client.get(f"/api/v1/documents/{control_id}/file")
    assert source_pdf.status_code == 200
    assert source_pdf.content.startswith(b"%PDF")
    accepted = client.post(
        f"/api/v1/documents/{control_id}/redact-text", json={"text": SECRET}
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["proposals"]
    exported = client.post(
        f"/api/v1/documents/{control_id}/export", json={"mode": "box"}
    )
    assert exported.status_code == 200, exported.text
    export_body = exported.json()
    assert export_body["extraction_safe"] is True
    redacted = client.get(export_body["redacted_url"])
    assert redacted.status_code == 200
    assert redacted.content.startswith(b"%PDF")
    receipt = client.get(export_body["receipt_url"])
    assert receipt.status_code == 200
    assert receipt.json()["extraction_safe"] is True
    censored = client.get(export_body["censored_url"])
    assert censored.status_code == 200
    assert censored.content.startswith(b"PK\x03\x04")

    refused = _upload_pptx(
        client,
        "notes-image.pptx",
        _pptx_notes_with_picture(tmp_path / "notes-image.pptx").read_bytes(),
    )
    assert refused.status_code in _UNAVAILABLE, refused.text
    assert not _payload_is_finished_artifact(refused.content)
    _assert_download_routes_unavailable(client, "bbbbbbbbbbbb")
    leftover_ids = [
        path.name
        for path in sessions.iterdir()
        if path.is_dir() and path.name != control_id
    ]
    for leftover_id in leftover_ids:
        _assert_download_routes_unavailable(client, leftover_id)

    still_source = client.get(f"/api/v1/documents/{control_id}/file")
    assert still_source.status_code == 200
    assert still_source.content.startswith(b"%PDF")
    still_redacted = client.get(export_body["redacted_url"])
    assert still_redacted.status_code == 200
    assert still_redacted.content.startswith(b"%PDF")


def test_refused_upload_leaves_no_verified_state_and_allows_another_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(convert, "soffice_status", lambda *a, **k: (False, "blocked"))
    monkeypatch.setattr(convert, "soffice_available", lambda: False)
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions"))
    refused = _upload_pptx(
        client,
        "notes-image.pptx",
        _pptx_notes_with_chart(tmp_path / "notes-image.pptx").read_bytes(),
    )
    assert refused.status_code == 422, refused.text
    detail = refused.json()["detail"]
    message = detail["message"] if isinstance(detail, dict) else str(detail)
    assert "visual" in message.lower()
    assert "could not open document" not in message.lower()
    if isinstance(detail, dict):
        assert detail.get("extraction_safe") is not True
        assert detail.get("exported") is not True
    assert not _payload_is_finished_artifact(refused.content)

    ok = tmp_path / "notes.pptx"
    _pptx_notes(ok, PUBLIC, SECRET)
    uploaded = _upload_pptx(client, "notes.pptx", ok.read_bytes())
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    assert body["exported"] is False
    doc_id = body["meta"]["id"]
    source = client.get(f"/api/v1/documents/{doc_id}/file")
    assert source.status_code == 200
    assert source.content.startswith(b"%PDF")
    assert client.get(f"/api/v1/documents/{doc_id}/export/redacted.pdf").status_code == 404


@pytest.mark.skipif(
    not pb.DxpdfBackend().available(Path("probe.docx")), reason="dxpdf cannot run here"
)
def test_notes_plus_picture_now_gets_a_drawn_proof_with_notes(tmp_path, monkeypatch):
    """Without LibreOffice the layout proof draws the picture instead of refusing,
    and the speaker notes still have to be in it (and redacted on export)."""
    monkeypatch.setattr(convert, "soffice_status", lambda *a, **k: (False, "blocked"))
    src = _pptx_notes_with_picture(tmp_path / "notes-image.pptx")
    store, doc_id, proof, result = _export_search(
        tmp_path, "notes-image.pptx", src.read_bytes(), SECRET
    )
    assert result.safe
    assert PUBLIC in _pdf_text(proof)
    assert SECRET not in _pdf_text(proof)
    with fitz.open(store.source_proof_pdf(doc_id)) as doc:
        assert SECRET in " ".join(page.get_text() for page in doc)
        assert any(page.get_images() for page in doc)


def test_notes_without_image_is_the_positive_control(tmp_path):
    src = tmp_path / "notes.pptx"
    _pptx_notes(src, PUBLIC, SECRET)
    store, doc_id, proof, result = _export_search(tmp_path, "notes.pptx", src.read_bytes(), SECRET)
    assert result.safe
    assert PUBLIC in _pdf_text(proof)
    assert SECRET not in _pdf_text(proof)
    assert PUBLIC in _zip_xml(store.censored_office(doc_id, "pptx"))
    assert SECRET not in _zip_xml(store.censored_office(doc_id, "pptx"))


def _dropping_xlsx(visible: str, hidden: str | None = None):
    class Drop:
        name = "simulated-layout"

        def available(self, source: Path) -> bool:
            return source.suffix.lower() == ".xlsx"

        def convert(self, source: Path, dest: Path, timeout=None):
            text = visible if hidden is None else f"{visible}\n{hidden}"
            convert.write_native_proof_pdf(text, dest)
            return dest

    return Drop()


def test_truncated_visible_sheet_cannot_pass_because_hidden_cells_are_present(
    tmp_path, monkeypatch
):
    path = tmp_path / "wide.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Visible"
    ws["A1"] = PUBLIC
    ws["AZ1"] = AZ1
    hidden = wb.create_sheet("Hidden")
    hidden["A1"] = HIDDEN
    hidden.sheet_state = "hidden"
    wb.save(path)
    monkeypatch.setattr(
        pb,
        "iter_proof_backends",
        lambda _: [_dropping_xlsx(PUBLIC, HIDDEN), pb.NativeBackend()],
    )
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(path, out)
    text = _pdf_text(out)
    assert AZ1 in text
    assert PUBLIC in text
    assert HIDDEN in text


def test_duplicate_html_lines_cannot_be_satisfied_by_one_occurrence(
    tmp_path, monkeypatch
):
    src = tmp_path / "dup.html"
    src.write_text(
        f"<html><body><p>{PUBLIC}</p><p>{PUBLIC}</p><p>Other public clause.</p></body></html>",
        encoding="utf-8",
    )

    class Once:
        name = "simulated-layout"

        def available(self, source: Path) -> bool:
            return True

        def convert(self, source: Path, dest: Path, timeout=None):
            convert.write_native_proof_pdf(f"{PUBLIC}\nOther public clause.", dest)
            return dest

    monkeypatch.setattr(
        pb, "iter_proof_backends", lambda _: [Once(), pb.NativeBackend()]
    )
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(src, out)
    assert _pdf_text(out).count(PUBLIC) >= 2
    assert "Other public clause." in _pdf_text(out)


def test_layout_omitting_extra_notes_textbox_falls_through_to_native(
    tmp_path, monkeypatch
):
    base = tmp_path / "base.pptx"
    _pptx_notes(base, PUBLIC, "Placeholder only")
    src = tmp_path / "extra.pptx"
    _inject_notes_textbox(base, src, SECRET)

    class DropBox:
        name = "simulated-layout"

        def available(self, source: Path) -> bool:
            return True

        def convert(self, source: Path, dest: Path, timeout=None):
            convert.write_native_proof_pdf(f"{PUBLIC}\nPlaceholder only", dest)
            return dest

    monkeypatch.setattr(
        pb, "iter_proof_backends", lambda _: [DropBox(), pb.NativeBackend()]
    )
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(src, out)
    text = _pdf_text(out)
    assert SECRET in text
    assert PUBLIC in text
