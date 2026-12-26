"""Embedded-image OCR + media I/O (Stage 1) and end-to-end redaction."""

import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from redactor.ocr.engine import ocr_image, tesseract_available
from redactor.office.media import (
    ImageWord,
    list_media,
    ocr_media,
    read_media,
    redact_media,
)

tess = pytest.mark.skipif(not tesseract_available(), reason="tesseract not available")


def _text_png(text: str, path: Path, size=(600, 200)) -> None:
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    # default PIL font is small; scale the canvas text by drawing big-ish
    draw.text((20, 80), text, fill="black")
    img.save(path)


def _docx_with_image(path: Path, img_path: Path) -> None:
    from docx import Document
    from docx.shared import Inches

    doc = Document()
    doc.add_paragraph("See attached exhibit:")
    doc.add_picture(str(img_path), width=Inches(6))
    doc.save(str(path))


@tess
def test_ocr_image_reads_text(tmp_path):
    p = tmp_path / "exhibit.png"
    _text_png("Globex Industries Inc", p)
    words = ocr_image(p)
    joined = " ".join(w.text for w in words)
    assert "Globex" in joined
    for w in words:
        assert 0 <= w.x0 < w.x1 and 0 <= w.y0 < w.y1  # pixel-space bbox
        assert 0.0 <= w.confidence <= 1.0


def test_list_media_finds_embedded_image(tmp_path):
    img = tmp_path / "exhibit.png"
    _text_png("Confidential", img)
    docx = tmp_path / "doc.docx"
    _docx_with_image(docx, img)
    media = list_media(docx)
    assert media and all(m.startswith("word/media/") for m in media)
    assert read_media(docx, media[0])  # bytes readable


def test_office_fuzzy_recovery_scoped_to_image_region():
    """Office OCR-fuzzy recovery re-emits a checksum the regex layer dropped
    only when it lands in the embedded-image region (start >= doc_len); the
    same near-miss in the clean document layer stays dropped. Mirrors the PDF
    scanned-page gate; no tesseract needed (exercises the predicate, not OCR)."""
    from redactor.detection.ocr_fuzzy import recover_fuzzy_checksums
    from redactor.models import Category, Source

    near = "4111 1111 1111 1112"  # one digit off a Luhn-valid card -> dropped by regex
    doc_text = f"card {near} on file\n"   # near-miss in the clean DOC layer
    doc_len = len(doc_text)
    image_text = f"card {near}"           # same near-miss in the OCR'd IMAGE layer
    text = doc_text + "\f" + image_text

    recovered = recover_fuzzy_checksums(text, lambda s, e: s >= doc_len)

    assert len(recovered) == 1, [s.text for s in recovered]
    rec = recovered[0]
    assert rec.text == near
    assert rec.category is Category.CREDIT_CARD
    assert rec.start >= doc_len          # the image-region occurrence, not the doc one
    assert Source.OCR in rec.sources


@tess
def test_ocr_media_surfaces_embedded_text(tmp_path):
    img = tmp_path / "exhibit.png"
    _text_png("Helena Vossberg", img)
    docx = tmp_path / "doc.docx"
    _docx_with_image(docx, img)
    words = ocr_media(docx)
    assert any("Helena" in w.text or "Vossberg" in w.text for w in words)
    assert all(isinstance(w, ImageWord) for w in words)


def test_redact_media_paints_and_preserves_untouched(tmp_path):
    img = tmp_path / "exhibit.png"
    _text_png("SECRET TEXT", img)
    docx = tmp_path / "doc.docx"
    _docx_with_image(docx, img)
    part = list_media(docx)[0]

    out = tmp_path / "censored.docx"
    n = redact_media(docx, out, {part: [(0, 0, 600, 200)]})  # whole image
    assert n == 1

    # the redacted media is now (almost) entirely black
    data = read_media(out, part)
    im = Image.open(io.BytesIO(data)).convert("L")
    pixels = im.tobytes()
    black_ratio = sum(1 for px in pixels if px < 10) / len(pixels)
    assert black_ratio > 0.9

    # untouched parts (document.xml) are byte-identical
    with zipfile.ZipFile(docx) as a, zipfile.ZipFile(out) as b:
        assert a.read("word/document.xml") == b.read("word/document.xml")


@tess
def test_redact_media_destroys_ocr_text(tmp_path):
    img = tmp_path / "exhibit.png"
    _text_png("Margaret Ellison", img)
    docx = tmp_path / "doc.docx"
    _docx_with_image(docx, img)
    part = list_media(docx)[0]
    words = [w for w in ocr_media(docx) if w.part == part]
    assert words
    rects = [(w.x0 - 2, w.y0 - 2, w.x1 + 2, w.y1 + 2) for w in words]

    out = tmp_path / "censored.docx"
    redact_media(docx, out, {part: rects})
    after = " ".join(w.text for w in ocr_media(out))
    assert "Margaret" not in after and "Ellison" not in after


# --- end-to-end through the service (Stage 2-3) -----------------------------


def _big_text_png(text: str, path: Path) -> None:
    """Larger canvas/font so OCR is reliable on the embedded image."""
    from PIL import ImageFont

    img = Image.new("RGB", (900, 160), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 48)
    except Exception:
        font = ImageFont.load_default()
    draw.text((20, 50), text, fill="black", font=font)
    img.save(path)


@pytest.mark.skipif(
    not __import__("redactor.office.convert", fromlist=["visual_proof_available_for"]).visual_proof_available_for(".docx"),
    reason="no layout PDF proof backend for DOCX",
)
@tess
def test_embedded_image_text_detected_and_redacted_end_to_end(tmp_path, monkeypatch):
    import redactor.service as service
    from redactor.models import ProposalStatus
    from redactor.office.service import verify_office_images
    from redactor.session.store import SessionStore

    # A checksummed identifier that exists ONLY inside an embedded image.
    # (Digits OCR reliably and the SSN rule needs no gazetteer/NER — robust
    # for a deterministic test; a misspelled OCR'd *name* would not be, which
    # is exactly why low-confidence OCR proposals get flagged for review.)
    ssn = "545-12-0734"
    img = tmp_path / "sig.png"
    _big_text_png(f"SSN {ssn}", img)
    docx = tmp_path / "deal.docx"
    _docx_with_image(docx, img)

    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("deal.docx", docx.read_bytes())
    service.run_detection(store, doc_id, mode="deterministic")

    from redactor.models import Source
    from redactor.office.media import ocr_media

    state = store.load(doc_id)
    # The image text surfaced as a proposal (OCR may transcribe a separator
    # imperfectly, so match on the digit groups, not the exact string).
    img_props = [
        p for p in state.proposals if p.span and Source.OCR in p.span.sources
    ]
    assert img_props, [p.span.text for p in state.proposals if p.span]
    assert any("545" in p.span.text and "0734" in p.span.text for p in img_props)
    assert any("embedded image" in w for w in state.detection.warnings)

    with store.lock(doc_id):
        st = store.load(doc_id)
        st.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED}) for p in st.proposals
        ]
        store.save(doc_id, st)

    out, _, result = service.export_document(store, doc_id, mode="box")
    assert result.safe
    # re-OCR the censored docx's image: the digits are painted out.
    after = " ".join(w.text for w in ocr_media(store.censored_office(doc_id, "docx")))
    assert "545" not in after and "0734" not in after, after
