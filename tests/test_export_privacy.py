"""Privacy regressions beyond visible page text, and export lifecycle checks."""

import json

import fitz
import pytest
from fastapi.testclient import TestClient

from redactor import service
from redactor.api.app import create_app
from redactor.pdf.redact import TextRequirement, verify_absent, verify_redaction
from redactor.session.store import SessionStore

SECRET = "AstraReviewSecret8472"


@pytest.fixture
def review(tmp_path):
    source = tmp_path / f"{SECRET}.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), f"Confidential contract for {SECRET}. Ordinary terms follow.")
        doc.embfile_add("notes.txt", SECRET.encode())
        doc.set_toc([[1, SECRET, 1]])
        page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(72, 140, 170, 160),
                          "uri": f"https://example.invalid/{SECRET}"})
        doc.save(source)
    app = create_app(sessions_dir=tmp_path / "sessions")
    store = app.state.store
    doc_id = store.create_document(source.name, source.read_bytes())
    service.redact_text_everywhere(store, doc_id, SECRET, replacement="Replacement Person")
    return store, doc_id, TestClient(app)


@pytest.mark.parametrize("mode", ["box", "label", "replace"])
def test_export_strips_nonpage_carriers(review, mode, monkeypatch, tmp_path):
    from redactor.pseudonyms import PseudonymVault

    monkeypatch.setattr(service, "get_vault", lambda: PseudonymVault(tmp_path / "vault.json"))
    store, doc_id, _ = review
    out, _, result = service.export_document(store, doc_id, mode=mode)
    assert result.safe
    with fitz.open(out) as doc:
        assert SECRET not in "".join(p.get_text() for p in doc)
        assert doc.embfile_count() == 0
        assert doc.get_toc() == []
        assert all(not p.get_links() for p in doc)
        # Full save must also garbage-collect the removed payloads.
        for xref in range(1, doc.xref_length()):
            assert SECRET not in doc.xref_object(xref)
            if doc.xref_is_stream(xref):
                assert SECRET.encode() not in doc.xref_stream(xref)


@pytest.mark.parametrize("carrier", ["attachment", "bookmark", "link"])
def test_verifiers_refuse_nonpage_carriers(review, tmp_path, carrier):
    store, doc_id, _ = review
    out, _, _ = service.export_document(store, doc_id)
    tampered = tmp_path / "tampered.pdf"
    with fitz.open(out) as doc:
        if carrier == "attachment":
            doc.embfile_add("tampered-notes.txt", SECRET.encode())
        elif carrier == "bookmark":
            doc.set_toc([[1, SECRET, 1]])
        else:
            doc[0].insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(72, 140, 170, 160),
                                "uri": f"https://example.invalid/{SECRET}"})
        doc.save(tampered)
    assert not verify_absent(tampered, [SECRET]).safe
    assert not verify_redaction(
        store.original_pdf(doc_id), tampered, [TextRequirement(SECRET, 1)]
    ).safe


def test_receipt_excludes_sensitive_audit_fields(review):
    store, doc_id, client = review
    state = store.load(doc_id)
    state.detection.warnings = [f"private warning: {SECRET}"]
    store.save(doc_id, state)
    response = client.post(f"/api/v1/documents/{doc_id}/export", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    receipt_response = client.get(body["receipt_url"])
    assert receipt_response.status_code == 200
    receipt = receipt_response.json()
    assert SECRET not in receipt_response.text
    assert "Replacement Person" not in receipt_response.text
    assert set(receipt) == {
        "schema_version", "tool_version", "created_at", "output_sha256",
        "accepted_count", "rejected_count", "review_complete", "unattended_accept_all",
        "extraction_safe", "source_had_covered_text", "scope", "verification",
    }
    manifest = client.get(body["manifest_url"]).json()
    assert manifest["contains_sensitive_data"] is True
    assert SECRET in json.dumps(manifest)
    assert receipt["output_sha256"] == manifest["output_sha256"]
    assert receipt_response.headers["cache-control"] == "no-store"


def test_receipt_verification_drops_unknown_private_values(review):
    from redactor.models import Manifest
    from redactor.session.manifest import build_receipt
    store,doc_id,_=review
    _,path,_=service.export_document(store,doc_id)
    manifest=Manifest.model_validate_json(path.read_text())
    manifest.verification={'private_text':SECRET,'extractors':[SECRET,{'original':SECRET},'metadata'],
                           'raster_pages_checked':[SECRET,0,-1,True]}
    receipt=build_receipt(manifest)
    assert SECRET not in json.dumps(receipt)
    assert receipt['verification']['extractors']==['metadata']
    assert receipt['verification']['raster_pages_checked']==[0]


@pytest.mark.parametrize("change", ["status", "boxes", "replacement", "add", "delete", "bulk", "search"])
def test_review_edits_invalidate_export_files(review, change):
    store, doc_id, client = review
    base = f"/api/v1/documents/{doc_id}"
    body = client.post(base + "/export", json={}).json()
    p = store.load(doc_id).proposals[0]
    if change in ("status", "boxes", "replacement"):
        edits = {"status": "rejected", "boxes": [{"page": 0, "x0": 72, "y0": 80, "x1": 550, "y1": 110}],
                 "replacement": "New Replacement"}
        response = client.patch(base + f"/proposals/{p.id}", json={change: edits[change]})
    elif change == "add":
        response = client.post(base + "/boxes", json={"page": 0, "x0": 72, "y0": 80, "x1": 550, "y1": 110})
    elif change == "delete":
        response = client.delete(base + f"/proposals/{p.id}")
    elif change == "bulk":
        response = client.patch(base + "/proposals", json={"ids": [p.id], "status": "rejected"})
    else:
        response = client.post(base + "/redact-text", json={"text": "Ordinary"})
    assert response.status_code == 200, response.text
    assert store.load(doc_id).exported is False
    for key in ("redacted_url", "manifest_url", "receipt_url"):
        assert client.get(body[key]).status_code == 404
    assert not store.export_dir(doc_id).exists()


def test_failed_conversion_does_not_serve_old_export(tmp_path, monkeypatch):
    import docx
    from redactor.office.convert import ConversionError
    import redactor.office.convert as conversion
    import redactor.office.service as office_service

    source = tmp_path / "source.docx"
    native = docx.Document()
    native.add_paragraph(f"Confidential contract for {SECRET}. Ordinary terms follow.")
    native.save(source)

    def convert(src, out):
        text = "\n".join(p.text for p in docx.Document(src).paragraphs)
        with fitz.open() as proof:
            page = proof.new_page()
            page.insert_text((72, 100), text)
            proof.save(out)
        return out

    monkeypatch.setattr(conversion, "convert_to_pdf", convert)
    monkeypatch.setattr(office_service, "convert_to_pdf", convert)
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(source.name, source.read_bytes())
    service.redact_text_everywhere(store, doc_id, SECRET)
    first, _, result = service.export_document(store, doc_id)
    assert result.safe
    assert first.is_file()

    def boom(*_a, **_k):
        raise ConversionError("LibreOffice crashed while converting the document.")

    monkeypatch.setattr(conversion, "convert_to_pdf", boom)
    monkeypatch.setattr(office_service, "convert_to_pdf", boom)
    with pytest.raises(ConversionError, match="LibreOffice crashed"):
        service.export_document(store, doc_id)
    assert store.load(doc_id).exported is False
    assert not store.export_dir(doc_id).exists()
    assert not first.exists()


def test_failed_reexport_does_not_serve_old_or_partial_files(review, monkeypatch):
    store, doc_id, client = review
    base = f"/api/v1/documents/{doc_id}"
    body = client.post(base + "/export", json={}).json()

    def fail_verification(*args):
        # Rendering has written the new file, but it is not verified yet.
        assert client.get(body["redacted_url"]).status_code == 404
        raise RuntimeError("verification crashed")

    monkeypatch.setattr(service, "verify_redaction", fail_verification)
    with pytest.raises(RuntimeError, match="verification crashed"):
        service.export_document(store, doc_id)
    assert not store.load(doc_id).exported
    assert not store.export_dir(doc_id).exists()


def test_detection_invalidates_export_and_blocks_export_until_complete(review):
    from redactor.session.store import DetectionStatus

    store, doc_id, _ = review
    service.export_document(store, doc_id)
    state = store.load(doc_id)
    state.detection.status = DetectionStatus.RUNNING
    store.save(doc_id, state)
    assert not store.load(doc_id).exported
    with pytest.raises(service.ExportRefused, match="[Dd]etection"):
        service.export_document(store, doc_id)


def test_office_proof_is_scrubbed_before_verification(tmp_path, monkeypatch):
    """Exercise native DOCX edits with a converter that emits private carriers.
    The real LibreOffice integration suite separately checks conversion.
    """
    import docx
    import redactor.office.convert as conversion
    import redactor.office.service as office_service

    source = tmp_path / "source.docx"
    native = docx.Document()
    native.add_paragraph(f"Confidential contract for {SECRET}. Ordinary terms follow.")
    native.save(source)

    def convert(src, out):
        text = "\n".join(p.text for p in docx.Document(src).paragraphs)
        with fitz.open() as proof:
            page = proof.new_page()
            page.insert_text((72, 100), text)
            proof.set_toc([[1, SECRET, 1]])
            proof.embfile_add("private.txt", SECRET.encode())
            proof.save(out)
        return out

    monkeypatch.setattr(conversion, "convert_to_pdf", convert)
    monkeypatch.setattr(office_service, "convert_to_pdf", convert)
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(source.name, source.read_bytes())
    service.redact_text_everywhere(store, doc_id, SECRET)
    out, _, result = service.export_document(store, doc_id)
    assert result.safe
    assert verify_absent(out, [SECRET]).safe
    assert SECRET not in store.receipt_json(doc_id).read_text()
    with fitz.open(out) as proof:
        assert not proof.get_toc()
        assert not proof.embfile_count()


def test_receipt_obeys_artifact_auth(review):
    store, doc_id, client = review
    body = client.post(f"/api/v1/documents/{doc_id}/export", json={}).json()
    client.app.state.app_token = "test-token"
    assert client.get(body["receipt_url"]).status_code == 401
    assert client.get(body["receipt_url"] + "?bb_token=test-token").status_code == 200


@pytest.mark.parametrize("artifact", ["redacted", "manifest", "receipt"])
def test_download_stays_bound_to_verified_file_during_reexport(review, artifact):
    import asyncio
    from starlette.requests import Request
    from redactor.api import routes

    store, doc_id, client = review
    service.export_document(store, doc_id)
    path = {
        "redacted": store.redacted_pdf(doc_id),
        "manifest": store.manifest_json(doc_id),
        "receipt": store.receipt_json(doc_id),
    }[artifact]
    verified_bytes = path.read_bytes()
    response = getattr(routes, f"get_{artifact}")(
        Request({"type": "http", "app": client.app}), doc_id
    )
    # A new export removes the previous file before rendering to the same
    # pathname. A response that opens that path later would serve raw output.
    store.remove_exports(doc_id)
    path.parent.mkdir()
    path.write_bytes(b"NEW UNVERIFIED OUTPUT")
    chunks = []

    async def send(message):
        if message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    async def receive():
        return {"type": "http.disconnect"}

    asyncio.run(response({"type": "http", "method": "GET", "headers": [],
                          "asgi": {"spec_version": "2.4"}}, receive, send))
    assert b"".join(chunks) == verified_bytes
