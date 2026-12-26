"""PDF failure classes as executable controls.

Each class records the expected product outcome. A refusal that matches the
product contract is not a defect. Do not add a minimum-length filter to
re-OCR matching. Do not read user Documents.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

import redactor.service as service
from redactor.api.app import create_app
from redactor.models import ProposalStatus, ScannedPage
from redactor.ocr.engine import OcrError, OcrWord
from redactor.pdf.document import PdfDocument, clear_pdf_index_cache
from redactor.pdf.locate import find_all_occurrences, locate
from redactor.pdf.redact import (
    TextRequirement,
    apply_redactions,
    verify_absent,
    verify_ocr_pages,
    verify_redaction,
)
from redactor.session.store import SessionStore

SYNTHETIC_PERSON = "Zypher Name"
SYNTHETIC_EMAIL = "zypher@example.test"
SHORT_NEEDLE = "Pres"


def _write_text_pdf(path: Path, lines: list[str]) -> None:
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    y = 72.0
    for line in lines:
        page.insert_text((72, y), line)
        y += 16
    doc.save(path)
    doc.close()


def _image_only_pdf(path: Path, page_count: int) -> None:
    doc = fitz.open()
    for _ in range(page_count):
        page = doc.new_page(width=612, height=792)
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40))
        pix.clear_with(120)
        page.insert_image(fitz.Rect(72, 72, 552, 312), pixmap=pix)
    doc.save(path)
    doc.close()


def _session(tmp_path: Path, pdf: Path) -> tuple[SessionStore, str]:
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(pdf.name, pdf.read_bytes())
    return store, doc_id


# --- Short re-OCR needles ---------------------------------------------------


def test_reocr_surviving_short_token_is_a_leak(tmp_path, monkeypatch):
    """An accepted short token that re-OCR still reads must refuse export."""
    pdf = tmp_path / "scan.pdf"
    _write_text_pdf(pdf, ["placeholder"])
    monkeypatch.setattr("redactor.ocr.engine.ocr_text", lambda _page: SHORT_NEEDLE)
    result = verify_ocr_pages(pdf, [0], [SHORT_NEEDLE])
    assert not result.safe
    assert any("re-OCR" in leak for leak in result.leaks)


def test_reocr_clean_page_is_safe_for_short_token(tmp_path, monkeypatch):
    pdf = tmp_path / "scan.pdf"
    _write_text_pdf(pdf, ["placeholder"])
    monkeypatch.setattr(
        "redactor.ocr.engine.ocr_text", lambda _page: "the parties agree today"
    )
    result = verify_ocr_pages(pdf, [0], [SHORT_NEEDLE])
    assert result.safe, result.leaks


def test_reocr_coincidental_substring_is_conservative_refusal(tmp_path, monkeypatch):
    """Correct refusal: ambiguous OCR substring of an accepted short token.

    Do not add a broad minimum-length filter to make this pass.
    """
    pdf = tmp_path / "scan.pdf"
    _write_text_pdf(pdf, ["placeholder"])
    monkeypatch.setattr(
        "redactor.ocr.engine.ocr_text", lambda _page: "President of the Court"
    )
    result = verify_ocr_pages(pdf, [0], [SHORT_NEEDLE])
    assert not result.safe
    assert any(SHORT_NEEDLE in leak for leak in result.leaks)


def test_reocr_mid_token_match_is_not_a_leak(tmp_path, monkeypatch):
    """IRS inside "first" is not the token IRS. A real IRS mention still refuses."""
    pdf = tmp_path / "scan.pdf"
    _write_text_pdf(pdf, ["placeholder"])
    monkeypatch.setattr(
        "redactor.ocr.engine.ocr_text",
        lambda _page: "the date first above written",
    )
    result = verify_ocr_pages(pdf, [0], ["IRS"])
    assert result.safe, result.leaks

    monkeypatch.setattr(
        "redactor.ocr.engine.ocr_text",
        lambda _page: "pay the IRS today",
    )
    result = verify_ocr_pages(pdf, [0], ["IRS"])
    assert not result.safe
    assert any("IRS" in leak for leak in result.leaks)


# --- Extractable remnants ---------------------------------------------------


def test_accept_all_removes_repeated_and_wrapped_and_punctuated(tmp_path):
    src = tmp_path / "repeat.pdf"
    out = tmp_path / "out.pdf"
    _write_text_pdf(
        src,
        [
            f"First {SYNTHETIC_PERSON} called.",
            f"Second {SYNTHETIC_PERSON} replied.",
            "Wrapped Zypher",
            "Name on the next line.",
            "See R. Evid. later.",
        ],
    )
    needles = [SYNTHETIC_PERSON, "R. Evid"]
    boxes = []
    with PdfDocument(src) as doc:
        for needle in needles:
            hits = find_all_occurrences(doc.text, needle)
            assert hits, needle
            for start, end in hits:
                boxes.extend(locate(doc, start, end))
    apply_redactions(src, boxes, out)
    result = verify_absent(out, needles)
    assert result.safe, result.leaks
    with PdfDocument(src) as doc:
        counts = [
            TextRequirement(
                text=needle,
                accepted_occurrences=len(find_all_occurrences(doc.text, needle)),
            )
            for needle in needles
        ]
    counted = verify_redaction(src, out, counts)
    assert counted.safe, counted.leaks


def test_rejecting_one_occurrence_preserves_that_surface(tmp_path):
    src = tmp_path / "partial.pdf"
    out = tmp_path / "out.pdf"
    _write_text_pdf(
        src,
        [
            f"Alpha {SYNTHETIC_PERSON} here.",
            f"Beta {SYNTHETIC_PERSON} there.",
        ],
    )
    with PdfDocument(src) as doc:
        hits = find_all_occurrences(doc.text, SYNTHETIC_PERSON)
        assert len(hits) == 2
        boxes = locate(doc, *hits[0])
    apply_redactions(src, boxes, out)
    ok = verify_redaction(src, out, [TextRequirement(SYNTHETIC_PERSON, 1)])
    assert ok.safe, ok.leaks
    leftover = verify_redaction(src, out, [TextRequirement(SYNTHETIC_PERSON, 2)])
    assert not leftover.safe
    remaining = verify_absent(out, [SYNTHETIC_PERSON])
    assert not remaining.safe


# --- Timeouts ---------------------------------------------------------------


def test_export_reocr_timeout_leaves_no_success_artifact(tmp_path, monkeypatch):
    src = tmp_path / "synth.pdf"
    _write_text_pdf(src, [f"Contact {SYNTHETIC_PERSON} today."])
    store, doc_id = _session(tmp_path, src)
    service.redact_text_everywhere(store, doc_id, SYNTHETIC_PERSON)
    with store.lock(doc_id):
        state = store.load(doc_id)
        state.meta.scanned_pages = [
            ScannedPage(page=0, extractable_chars=0, ocr_used=True)
        ]
        store.save(doc_id, state)

    def boom(_page):
        raise subprocess.TimeoutExpired(cmd="tesseract", timeout=60)

    monkeypatch.setattr("redactor.ocr.engine.ocr_text", boom)
    with pytest.raises((OcrError, subprocess.TimeoutExpired, service.ExportRefused)):
        service.export_document(store, doc_id)
    state = store.load(doc_id)
    assert state.exported is False
    assert not store.redacted_pdf(doc_id).is_file()
    assert not store.receipt_json(doc_id).is_file()
    assert not store.manifest_json(doc_id).is_file()

    monkeypatch.setattr(
        "redactor.ocr.engine.ocr_text", lambda _page: "the parties agree today"
    )
    out, receipt_src, result = service.export_document(store, doc_id)
    assert result.safe
    assert store.load(doc_id).exported is True
    assert out.is_file()


def test_api_timeout_is_failed_operation_not_a_download(tmp_path, monkeypatch):
    pdf = tmp_path / "synth.pdf"
    _write_text_pdf(pdf, [f"Contact {SYNTHETIC_PERSON} today."])
    app = create_app(sessions_dir=tmp_path / "api-sessions")
    client = TestClient(app)
    resp = client.post(
        "/api/v1/documents",
        files={"file": ("synth.pdf", io.BytesIO(pdf.read_bytes()), "application/pdf")},
    )
    assert resp.status_code == 200
    doc_id = resp.json()["meta"]["id"]
    redacted = client.post(
        f"/api/v1/documents/{doc_id}/redact-text",
        json={"text": SYNTHETIC_PERSON},
    )
    assert redacted.status_code == 200, redacted.text
    store = app.state.store
    with store.lock(doc_id):
        state = store.load(doc_id)
        state.meta.scanned_pages = [
            ScannedPage(page=0, extractable_chars=0, ocr_used=True)
        ]
        store.save(doc_id, state)

    def boom(_page):
        raise subprocess.TimeoutExpired(cmd="tesseract", timeout=60)

    monkeypatch.setattr("redactor.ocr.engine.ocr_text", boom)
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={})
    assert resp.status_code in (409, 422)
    assert store.load(doc_id).exported is False
    assert client.get(f"/api/v1/documents/{doc_id}/export/redacted.pdf").status_code == 404
    assert client.get(f"/api/v1/documents/{doc_id}/export/receipt.json").status_code == 404

    monkeypatch.setattr(
        "redactor.ocr.engine.ocr_text", lambda _page: "the parties agree today"
    )
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={})
    assert resp.status_code == 200
    assert client.get(f"/api/v1/documents/{doc_id}/export/redacted.pdf").status_code == 200


# --- no_redactions ---------------------------------------------------------


def test_no_redactions_refuses_when_nothing_is_accepted(tmp_path):
    src = tmp_path / "plain.pdf"
    _write_text_pdf(src, ["No sensitive tokens here."])
    store, doc_id = _session(tmp_path, src)
    with pytest.raises(service.ExportRefused) as exc:
        service.export_document(store, doc_id)
    assert exc.value.code == "no_redactions"
    assert store.load(doc_id).exported is False
    assert not store.redacted_pdf(doc_id).is_file()


def test_no_redactions_when_all_proposals_rejected_is_not_a_sanitized_export(tmp_path):
    src = tmp_path / "rejected.pdf"
    _write_text_pdf(src, [f"Contact {SYNTHETIC_PERSON} today."])
    store, doc_id = _session(tmp_path, src)
    service.redact_text_everywhere(store, doc_id, SYNTHETIC_PERSON)
    with store.lock(doc_id):
        state = store.load(doc_id)
        assert state.proposals
        state.proposals = [
            p.model_copy(update={"status": ProposalStatus.REJECTED})
            for p in state.proposals
        ]
        store.save(doc_id, state)
    with pytest.raises(service.ExportRefused) as exc:
        service.export_document(store, doc_id)
    assert exc.value.code == "no_redactions"
    assert store.load(doc_id).exported is False


# --- scanned_pages after skipped OCR ----------------------------------------


def test_skipped_ocr_page_keeps_good_page_proposals_and_refuses_export(
    tmp_path, monkeypatch
):
    from redactor.config import Settings, get_settings

    pdf = tmp_path / "mixed-scan.pdf"
    _image_only_pdf(pdf, 2)

    def fake_ocr(_path, page):
        if page.number == 1:
            raise OcrError("OCR quality is too low to detect safely (language jpn).")
        return [
            OcrWord("Contact", 80, 80, 140, 96, 0.9),
            OcrWord(SYNTHETIC_EMAIL, 150, 80, 320, 96, 0.9),
        ]

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", fake_ocr)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=2, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    store, doc_id = _session(tmp_path, pdf)
    assert {sp.page for sp in store.load(doc_id).meta.scanned_pages} == {0, 1}

    service.run_detection(store, doc_id, mode="regex")
    state = store.load(doc_id)
    used = {sp.page: sp.ocr_used for sp in state.meta.scanned_pages}
    assert used.get(0) is True
    assert used.get(1) is False
    surfaces = {p.span.text for p in state.proposals if p.span}
    assert any(SYNTHETIC_EMAIL in text for text in surfaces)

    with pytest.raises(service.ExportRefused) as exc:
        service.export_document(store, doc_id)
    assert exc.value.code == "scanned_pages"
    assert store.load(doc_id).exported is False
    reloaded = store.load(doc_id)
    assert {p.span.text for p in reloaded.proposals if p.span} == surfaces
    get_settings.cache_clear()
