"""OCR skip reasons must survive into session state; programming errors must not."""

import json

import fitz
import pytest

from redactor.config import Settings, get_settings
from redactor.models import ScannedPage
from redactor.ocr.engine import OcrError, OcrWord
from redactor.pdf.document import PdfDocument, clear_pdf_index_cache
from redactor.session.store import SessionStore


def test_legacy_scanned_page_json_loads_without_skip_reason():
    page = ScannedPage.model_validate(
        {"page": 0, "extractable_chars": 0, "ocr_used": False}
    )
    assert page.ocr_used is False
    assert page.ocr_skip_reason is None


def test_programming_error_during_ocr_is_not_swallowed(monkeypatch, tmp_path):
    from redactor.pdf import document as doc_mod

    pdf = tmp_path / "scan.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(pdf)
    doc.close()

    def boom(_path, page):
        raise RuntimeError("synthetic programmer error")

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", boom)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=1, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    with pytest.raises(RuntimeError, match="synthetic programmer error"):
        PdfDocument(pdf, ocr=True)
    get_settings.cache_clear()


def test_ocr_skip_reasons_distinguish_quality_timeout_and_success(monkeypatch, tmp_path):
    pdf = tmp_path / "scan.pdf"
    doc = fitz.open()
    for _ in range(3):
        page = doc.new_page()
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40))
        pix.clear_with(120)
        page.insert_image(fitz.Rect(72, 72, 200, 120), pixmap=pix)
    doc.save(pdf)
    doc.close()

    def fake_ocr(_path, page):
        if page.number == 0:
            return [OcrWord("Hello", 72, 72, 140, 88, 0.9)]
        if page.number == 1:
            raise OcrError(
                "OCR quality is too low to detect safely (language jpn, "
                "median confidence 32%)."
            )
        raise OcrError("tesseract timed out after 60s")

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", fake_ocr)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=1, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    with PdfDocument(pdf, ocr=True) as pdoc:
        assert 0 in pdoc.ocr_pages
        assert 1 not in pdoc.ocr_pages
        assert 2 not in pdoc.ocr_pages
        assert pdoc.ocr_skip_reasons[1] == "low_quality"
        assert pdoc.ocr_skip_reasons[2] == "timeout"
        assert 0 not in pdoc.ocr_skip_reasons
    get_settings.cache_clear()


def test_detection_persists_skip_reason_and_old_sessions_reload(tmp_path, monkeypatch):
    import redactor.service as service

    pdf = tmp_path / "scan.pdf"
    doc = fitz.open()
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40))
    pix.clear_with(120)
    page.insert_image(fitz.Rect(72, 72, 552, 312), pixmap=pix)
    doc.save(pdf)
    doc.close()

    def fake_ocr(_path, _page):
        raise OcrError("tesseract timed out after 60s")

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", fake_ocr)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=1, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("scan.pdf", pdf.read_bytes())
    service.run_detection(store, doc_id, mode="regex")
    state = store.load(doc_id)
    assert state.meta.scanned_pages
    assert state.meta.scanned_pages[0].ocr_used is False
    assert state.meta.scanned_pages[0].ocr_skip_reason == "timeout"

    raw = json.loads(store._state_path(doc_id).read_text())
    raw["meta"]["scanned_pages"] = [
        {"page": 0, "extractable_chars": 0, "ocr_used": False}
    ]
    store._state_path(doc_id).write_text(json.dumps(raw))
    loaded = store.load(doc_id)
    assert loaded.meta.scanned_pages[0].ocr_skip_reason is None

    from fastapi.testclient import TestClient
    from redactor.api.app import create_app

    client = TestClient(create_app(sessions_dir=tmp_path / "sessions"))
    payload = client.get(f"/api/v1/documents/{doc_id}").json()
    # The rewritten on-disk session dropped the field; GET must still load.
    assert payload["meta"]["scanned_pages"][0].get("ocr_skip_reason") is None
    get_settings.cache_clear()


def test_api_document_includes_timeout_skip_reason(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from redactor.api.app import create_app
    import redactor.service as service

    pdf = tmp_path / "scan.pdf"
    doc = fitz.open()
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40))
    pix.clear_with(120)
    page.insert_image(fitz.Rect(72, 72, 552, 312), pixmap=pix)
    doc.save(pdf)
    doc.close()

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    def timeout_ocr(*_a, **_k):
        raise OcrError("tesseract timed out after 60s")

    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", timeout_ocr)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=1, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    sessions = tmp_path / "sessions"
    store = SessionStore(sessions)
    doc_id = store.create_document("scan.pdf", pdf.read_bytes())
    service.run_detection(store, doc_id, mode="regex")
    client = TestClient(create_app(sessions_dir=sessions))
    page = client.get(f"/api/v1/documents/{doc_id}").json()["meta"]["scanned_pages"][0]
    assert page["ocr_used"] is False
    assert page["ocr_skip_reason"] == "timeout"
    get_settings.cache_clear()


def test_parallel_ocr_records_skip_reasons_and_keeps_good_pages(monkeypatch, tmp_path):
    pdf = tmp_path / "scan.pdf"
    doc = fitz.open()
    for _ in range(3):
        page = doc.new_page()
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40))
        pix.clear_with(120)
        page.insert_image(fitz.Rect(72, 72, 200, 120), pixmap=pix)
    doc.save(pdf)
    doc.close()

    def fake_ocr(_path, page):
        if page.number == 0:
            return [OcrWord("Hello", 72, 72, 140, 88, 0.9)]
        if page.number == 1:
            raise OcrError("OCR quality is too low to detect safely (median confidence 32%).")
        raise OcrError("tesseract timed out after 60s")

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", fake_ocr)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=3, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    with PdfDocument(pdf, ocr=True) as pdoc:
        assert 0 in pdoc.ocr_pages
        assert pdoc.ocr_skip_reasons[1] == "low_quality"
        assert pdoc.ocr_skip_reasons[2] == "timeout"
    get_settings.cache_clear()


def _image_only_pdf(path, pages=1):
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40))
        pix.clear_with(120)
        page.insert_image(fitz.Rect(72, 72, 200, 120), pixmap=pix)
    doc.save(path)
    doc.close()


def test_empty_ocr_success_is_not_treated_as_indexed(monkeypatch, tmp_path):
    """Tesseract returning no words is not a successful OCR of a scanned page."""
    pdf = tmp_path / "blank_scan.pdf"
    _image_only_pdf(pdf)

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", lambda _path, _page: [])
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=1, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    with PdfDocument(pdf, ocr=True) as pdoc:
        assert 0 not in pdoc.ocr_pages
        assert pdoc.ocr_skip_reasons[0] == "empty"
    get_settings.cache_clear()


def test_missing_tesseract_records_unavailable_not_silence(monkeypatch, tmp_path):
    pdf = tmp_path / "scan.pdf"
    _image_only_pdf(pdf)

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: False)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=1, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    with PdfDocument(pdf, ocr=True) as pdoc:
        assert pdoc.ocr_pages == set()
        assert pdoc.ocr_skip_reasons[0] == "unavailable"
    get_settings.cache_clear()


def test_detection_persists_empty_ocr_skip_reason(tmp_path, monkeypatch):
    import redactor.service as service

    pdf = tmp_path / "blank_scan.pdf"
    _image_only_pdf(pdf)

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", lambda *_a, **_k: [])
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=1, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("blank_scan.pdf", pdf.read_bytes())
    service.run_detection(store, doc_id, mode="regex")
    state = store.load(doc_id)
    assert state.meta.scanned_pages
    assert state.meta.scanned_pages[0].ocr_used is False
    assert state.meta.scanned_pages[0].ocr_skip_reason == "empty"
    get_settings.cache_clear()


def test_osd_timeout_keeps_good_pages_and_records_timeout(monkeypatch, tmp_path):
    import subprocess

    pdf = tmp_path / "mixed.pdf"
    doc = fitz.open()
    page0 = doc.new_page()
    page0.insert_text((72, 72), "Keep this extractable sentence for detection.")
    page1 = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40))
    pix.clear_with(120)
    page1.insert_image(fitz.Rect(72, 72, 200, 120), pixmap=pix)
    doc.save(pdf)
    doc.close()

    def fake_ocr(_path, page):
        if page.number == 1:
            raise subprocess.TimeoutExpired(cmd="tesseract", timeout=1)
        return [OcrWord("Hello", 72, 72, 140, 88, 0.9)]

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", fake_ocr)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=1, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    with PdfDocument(pdf, ocr=True) as pdoc:
        assert "Keep this extractable" in pdoc.text
        assert 1 not in pdoc.ocr_pages
        assert pdoc.ocr_skip_reasons[1] == "timeout"
    get_settings.cache_clear()


def test_osd_timeout_parallel_keeps_good_pages(monkeypatch, tmp_path):
    import subprocess

    pdf = tmp_path / "scans.pdf"
    _image_only_pdf(pdf, pages=2)

    def fake_ocr(_path, page):
        raise subprocess.TimeoutExpired(cmd="tesseract", timeout=1)

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", fake_ocr)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=2, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    with PdfDocument(pdf, ocr=True) as pdoc:
        assert pdoc.ocr_pages == set()
        assert pdoc.ocr_skip_reasons[0] == "timeout"
        assert pdoc.ocr_skip_reasons[1] == "timeout"
    get_settings.cache_clear()


def test_ocr_false_does_not_probe_tesseract(monkeypatch, tmp_path):
    pdf = tmp_path / "native.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Native extractable text for a digital page.")
    doc.save(pdf)
    doc.close()

    calls = {"n": 0}

    def probe():
        calls["n"] += 1
        return True

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", probe)
    clear_pdf_index_cache()
    with PdfDocument(pdf, ocr=False) as pdoc:
        assert "Native extractable" in pdoc.text
    assert calls["n"] == 0
