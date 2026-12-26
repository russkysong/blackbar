"""Wave W3: standalone raster images as documents.

An uploaded image is wrapped in a single-page PDF and redacted by the
scanned-PDF pipeline — OCR detection, PDF_REDACT_IMAGE_PIXELS pixel destruction,
and re-OCR verification. These tests cover the wrapping/upload (no OCR needed)
and, when tesseract is present, the end-to-end extraction-safe export.
"""

import hashlib

import fitz
import pytest
from PIL import Image, ImageDraw

import redactor.service as service
from redactor.models import ProposalStatus
from redactor.ocr.engine import tesseract_available
from redactor.session.store import _image_to_pdf_bytes, SessionStore

tesseract = pytest.mark.skipif(not tesseract_available(), reason="tesseract not available")


def _make_image(path, lines=("Vossberg Holdings LLC", "Theodore Vance")) -> None:
    img = Image.new("RGB", (1100, 90 + 70 * len(lines)), "white")
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((30, 30 + 70 * i), line, fill="black")
    img.save(str(path))


# --- image -> PDF wrapping ---------------------------------------------------


def test_image_to_pdf_single_page(tmp_path):
    png = tmp_path / "x.png"
    _make_image(png)
    pdf_bytes = _image_to_pdf_bytes(png.read_bytes(), "png")
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        assert doc.page_count == 1
        assert doc[0].get_images(full=True)  # the raster is embedded
        assert len("".join(doc[0].get_text().split())) == 0  # no text layer
    finally:
        doc.close()


def test_upload_image_becomes_scanned_pdf(tmp_path):
    png = tmp_path / "scan.png"
    _make_image(png)
    raw = png.read_bytes()
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("scan.png", raw)
    meta = store.load(doc_id).meta
    assert meta.kind == "pdf"  # handled by the PDF pipeline
    assert meta.page_count == 1
    assert [s.page for s in meta.scanned_pages] == [0]  # flagged scanned
    assert meta.sha256 == hashlib.sha256(raw).hexdigest()  # ORIGINAL image hash
    assert store.original_pdf(doc_id).is_file()


# --- API acceptance (upload converts; no OCR needed) ------------------------


def test_api_accepts_image_upload(tmp_path):
    from fastapi.testclient import TestClient

    from redactor.api.app import create_app

    png = tmp_path / "scan.png"
    _make_image(png)
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions"))
    with open(png, "rb") as f:
        resp = client.post("/api/v1/documents", files={"file": ("scan.png", f, "image/png")})
    assert resp.status_code == 200, resp.text
    assert resp.json()["meta"]["kind"] == "pdf"


def test_api_rejects_unknown_extension(tmp_path):
    from fastapi.testclient import TestClient

    from redactor.api.app import create_app

    client = TestClient(create_app(sessions_dir=tmp_path / "sessions"))
    resp = client.post("/api/v1/documents", files={"file": ("x.exe", b"MZ\x00", "application/octet-stream")})
    assert resp.status_code == 400


# --- end-to-end pixel redaction (tesseract-gated) ---------------------------


@tesseract
def test_image_export_extraction_safe(tmp_path):
    png = tmp_path / "scan.png"
    _make_image(png, lines=["Counterparty: Vossberg Holdings LLC", "Signed by Theodore Vance"])
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("scan.png", png.read_bytes())

    service.run_detection(store, doc_id, mode="deterministic")
    proposals = store.load(doc_id).proposals
    surfaces = " ".join(p.span.text for p in proposals if p.span)
    assert "Vossberg" in surfaces or "Theodore" in surfaces  # OCR found a name

    with store.lock(doc_id):
        s = store.load(doc_id)
        s.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED}) for p in s.proposals
        ]
        store.save(doc_id, s)

    # acknowledge_scanned not required because OCR ran (ocr_used set); pass it
    # anyway to be explicit about the scanned origin.
    out, _, result = service.export_document(
        store, doc_id, mode="box", acknowledge_scanned=True
    )
    assert result.safe and not result.leaks
    # re-OCR the redacted page: an accepted name must not be recognizable
    from redactor.ocr.engine import ocr_text

    doc = fitz.open(out)
    try:
        recognized = " ".join(ocr_text(p) for p in doc).lower()
    finally:
        doc.close()
    accepted_names = [p.span.text for p in store.load(doc_id).proposals if p.span]
    for name in accepted_names:
        assert name.lower() not in recognized
