"""Flatten export: the pixels are the only layer left, and the receipt proves it."""

import json
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

import redactor.service as service
from redactor import cli
from redactor.api.app import create_app
from redactor.pdf.render import FLATTEN_DPI, flatten_to_images
from redactor.session.store import SessionStore

SECRET = "AstraReviewSecret8472"


@pytest.fixture
def review(tmp_path):
    source = tmp_path / f"{SECRET}.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), f"Confidential contract for {SECRET}. Ordinary terms follow.")
        doc.save(source)
    app = create_app(sessions_dir=tmp_path / "sessions")
    store = app.state.store
    doc_id = store.create_document(source.name, source.read_bytes())
    service.redact_text_everywhere(store, doc_id, SECRET, replacement="Replacement Person")
    return store, doc_id, TestClient(app)


def test_flatten_to_images_keeps_geometry_and_hashes_each_page(tmp_path):
    source = tmp_path / "src.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 100), "One")
        wide = doc.new_page(width=792, height=612)
        wide.insert_text((72, 100), "Two")
        doc.save(source)
    out = tmp_path / "flat.pdf"
    hashes = flatten_to_images(source, out)
    assert len(hashes) == 2
    assert len(set(hashes)) == 2
    assert all(len(h) == 64 and int(h, 16) >= 0 for h in hashes)
    with fitz.open(out) as doc:
        assert doc.page_count == 2
        assert doc[0].rect.width == 595 and doc[0].rect.height == 842
        assert abs(doc[1].rect.width - 792) < 1 and abs(doc[1].rect.height - 612) < 1
        # Nothing selectable, searchable or copyable.
        assert not any(page.get_text().strip() for page in doc)
    # Same input, same hashes — they are pixel digests, stable for the receipt.
    again = flatten_to_images(source, tmp_path / "flat2.pdf")
    assert again == hashes


def test_export_flatten_produces_pixel_pages_with_no_text(review):
    store, doc_id, _ = review
    out, manifest_path, result = service.export_document(store, doc_id, flatten=True)
    assert result.safe
    manifest = json.loads(manifest_path.read_text())
    assert manifest["flatten"] is True
    assert len(manifest["flatten_page_hashes"]) == 1
    assert any("no text layer" in note for note in manifest["notes"])
    with fitz.open(out) as doc:
        assert doc.page_count == 1
        assert not doc[0].get_text().strip()


def test_export_without_flatten_keeps_the_text_layer(review):
    store, doc_id, _ = review
    out, manifest_path, _ = service.export_document(store, doc_id)
    manifest = json.loads(manifest_path.read_text())
    assert manifest["flatten"] is False
    assert manifest["flatten_page_hashes"] == []
    with fitz.open(out) as doc:
        assert doc[0].get_text().strip()


def test_receipt_records_the_flatten_style_and_page_hashes(review):
    store, doc_id, client = review
    body = client.post(f"/api/v1/documents/{doc_id}/export",
                       json={"flatten": True}).json()
    receipt = client.get(body["receipt_url"]).json()
    assert receipt["flatten"] is True
    assert len(receipt["flatten_page_hashes"]) == 1
    assert SECRET not in json.dumps(receipt)


def test_receipt_without_flatten_has_no_flatten_keys(review):
    store, doc_id, client = review
    body = client.post(f"/api/v1/documents/{doc_id}/export", json={}).json()
    receipt = client.get(body["receipt_url"]).json()
    assert "flatten" not in receipt
    assert "flatten_page_hashes" not in receipt


def test_cli_flatten_flag_redacts_to_pixels(tmp_path):
    corpus = Path(__file__).parent / "corpus" / "pdf" / "msa_acme.pdf"
    out = tmp_path / "out.pdf"
    assert cli.main(["redact", str(corpus), "-o", str(out), "--flatten"]) == 0
    with fitz.open(out) as doc:
        assert doc.page_count >= 1
        assert not any(page.get_text().strip() for page in doc)


def test_cli_require_reviewed_refuses_unreviewed_proposals(tmp_path, monkeypatch):
    source = tmp_path / "source.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 100), f"Agreement with {SECRET} today.")
        doc.save(source)

    def detect_one(store, doc_id, **_):
        from redactor.models import Category, Proposal, ProposalStatus, Source, TextSpan
        from redactor.pdf.document import PdfDocument
        from redactor.pdf.locate import locate
        with PdfDocument(store.original_pdf(doc_id)) as pdf:
            start = pdf.text.index(SECRET)
            boxes = locate(pdf, start, start + len(SECRET))
        state = store.load(doc_id)
        state.proposals.append(Proposal(
            id="p0", boxes=boxes, status=ProposalStatus.PROPOSED,
            span=TextSpan(start=start, end=start + len(SECRET), text=SECRET,
                          category=Category.ORG, sources=[Source.NER])))
        store.save(doc_id, state)

    monkeypatch.setattr(service, "run_detection", detect_one)
    out = tmp_path / "out.pdf"
    assert cli.main(["redact", str(source), "-o", str(out),
                     "--require-reviewed"]) == 1
    assert not out.exists()
    # Without the flag the same document exports unattended.
    assert cli.main(["redact", str(source), "-o", str(out)]) == 0
    assert out.exists()