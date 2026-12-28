"""The x-ray leak scan: text an opaque fill covers in the uploaded source.

The scan answers one question — does the SOURCE (before Blackbar's own boxes
exist) hide text under opaque rectangles? It reports; it never refuses.
"""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest

from redactor.pdf.bad_redactions import COVER_FRACTION, LeakScan, scan_pdf, scan_source


def _pdf(tmp_path: Path, pages: list) -> Path:
    """pages: list of callables, each drawing on one fresh page."""
    doc = fitz.open()
    for draw in pages:
        page = doc.new_page()
        draw(page)
    path = tmp_path / "source.pdf"
    if doc.page_count:
        doc.save(path)
    else:
        # A zero-page document is the "empty" case; fitz refuses to save it,
        # so write the scan's input as an empty single page instead.
        doc.new_page()
        doc.save(path)
    doc.close()
    return path


# --- the scan itself ---------------------------------------------------------


def test_text_under_black_fill_is_a_leak(tmp_path):
    path = _pdf(tmp_path, [
        lambda p: (
            p.insert_text((72, 100), "SECRET PAYROLL", fontsize=12),
            p.draw_rect(fitz.Rect(60, 88, 220, 106), color=(0, 0, 0), fill=(0, 0, 0)),
        )
    ])
    scan = scan_pdf(path)
    assert scan.source_had_covered_text
    assert scan.leak_count == 1
    leak = scan.pages[0][0]
    assert leak.text == "SECRET PAYROLL"
    assert leak.page == 0


def test_clean_text_is_not_a_leak(tmp_path):
    path = _pdf(tmp_path, [
        lambda p: (
            p.insert_text((72, 100), "hello world", fontsize=12),
            p.insert_text((72, 140), "nothing covers this", fontsize=12),
        )
    ])
    scan = scan_pdf(path)
    assert not scan.source_had_covered_text
    assert scan.leak_count == 0
    assert scan.pages == {}


def test_fill_before_text_does_not_cover_it(tmp_path):
    """Paint order matters: a rect under the text is background, not cover."""
    path = _pdf(tmp_path, [
        lambda p: (
            p.draw_rect(fitz.Rect(60, 88, 220, 106), color=(0.8, 0.8, 0.8),
                        fill=(0.8, 0.8, 0.8)),
            p.insert_text((72, 100), "on top", fontsize=12),
        )
    ])
    scan = scan_pdf(path)
    assert not scan.source_had_covered_text


def test_translucent_fill_does_not_count(tmp_path):
    """A 50% tinted box hides nothing — you can still read through it."""
    path = _pdf(tmp_path, [
        lambda p: (
            p.insert_text((72, 100), "half-hidden", fontsize=12),
            p.draw_rect(fitz.Rect(60, 88, 220, 106), color=(0, 0, 0),
                        fill=(0, 0, 0), fill_opacity=0.3),
        )
    ])
    assert not scan_pdf(path).source_had_covered_text


def test_partial_cover_below_half_is_not_a_leak(tmp_path):
    """A box clipping one corner of a span leaves the span readable."""
    path = _pdf(tmp_path, [
        lambda p: (
            p.insert_text((72, 100), "wide span of text here", fontsize=12),
            p.draw_rect(fitz.Rect(70, 94, 90, 104), color=(0, 0, 0), fill=(0, 0, 0)),
        )
    ])
    scan = scan_pdf(path)
    assert not scan.source_had_covered_text


def test_multi_page_scan_reports_only_the_covered_page(tmp_path):
    path = _pdf(tmp_path, [
        lambda p: p.insert_text((72, 100), "clean page one", fontsize=12),
        lambda p: (
            p.insert_text((72, 100), "hidden", fontsize=12),
            p.draw_rect(fitz.Rect(60, 88, 130, 106), color=(0, 0, 0), fill=(0, 0, 0)),
        ),
        lambda p: p.insert_text((72, 100), "clean page three", fontsize=12),
    ])
    scan = scan_pdf(path)
    assert scan.source_had_covered_text
    assert list(scan.pages) == [1]
    assert scan.leak_count == 1


def test_empty_document_scans_clean(tmp_path):
    # A blank page: fitz will not save a zero-page document.
    path = _pdf(tmp_path, [lambda p: None])
    scan = scan_pdf(path)
    assert not scan.source_had_covered_text
    assert scan.leak_count == 0


# --- dispatch ----------------------------------------------------------------


def test_scan_source_dispatches_on_extension(tmp_path):
    pdf = _pdf(tmp_path, [lambda p: p.insert_text((72, 100), "x", fontsize=12)])
    assert scan_source(pdf).leak_count == 0  # clean PDF scans clean

    docx = tmp_path / "source.docx"
    docx.write_bytes(b"PK\x03\x04 not really a docx")
    # Non-PDF sources carry no drawing-layer coverage of their own.
    assert scan_source(docx) == LeakScan()


# --- integration: upload -> manifest -> receipt ------------------------------


def test_upload_flags_covered_source(tmp_path):
    from redactor.session.store import SessionStore

    store = SessionStore(tmp_path)
    path = _pdf(tmp_path, [
        lambda p: (
            p.insert_text((72, 100), "covered name", fontsize=12),
            p.draw_rect(fitz.Rect(60, 88, 190, 106), color=(0, 0, 0), fill=(0, 0, 0)),
        )
    ])
    doc_id = store.create_document("covered.pdf", path.read_bytes())
    assert store.load(doc_id).meta.source_had_covered_text is True


def test_upload_clean_source_stays_false(tmp_path):
    from redactor.session.store import SessionStore

    store = SessionStore(tmp_path)
    path = _pdf(tmp_path, [lambda p: p.insert_text((72, 100), "plain", fontsize=12)])
    doc_id = store.create_document("plain.pdf", path.read_bytes())
    assert store.load(doc_id).meta.source_had_covered_text is False


def test_receipt_carries_the_boolean(tmp_path):
    from redactor.models import Manifest
    from redactor.session.manifest import build_receipt
    from redactor.session.store import SessionStore

    store = SessionStore(tmp_path)
    path = _pdf(tmp_path, [
        lambda p: (
            p.insert_text((72, 100), "hidden", fontsize=12),
            p.draw_rect(fitz.Rect(60, 88, 130, 106), color=(0, 0, 0), fill=(0, 0, 0)),
        )
    ])
    doc_id = store.create_document("hidden.pdf", path.read_bytes())
    assert store.load(doc_id).meta.source_had_covered_text is True
    manifest = Manifest(
        tool_version="0.2.0a1", input_filename="hidden.pdf",
        input_sha256=store.load(doc_id).meta.sha256, output_sha256="x" * 64,
        page_count=1, proposals=[], accepted_count=0, rejected_count=0,
        extraction_safe=True, source_had_covered_text=True,
    )
    receipt = build_receipt(manifest)
    assert receipt["source_had_covered_text"] is True


# --- API ---------------------------------------------------------------------


def test_leaks_route(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from redactor.api.routes import router
    from redactor.session.store import SessionStore

    store = SessionStore(tmp_path)
    app = FastAPI()
    app.state.store = store
    app.include_router(router)
    client = TestClient(app)

    covered = _pdf(tmp_path, [
        lambda p: (
            p.insert_text((72, 100), "leaky", fontsize=12),
            p.draw_rect(fitz.Rect(60, 88, 140, 106), color=(0, 0, 0), fill=(0, 0, 0)),
        )
    ])
    doc_id = store.create_document("leaky.pdf", covered.read_bytes())

    resp = client.get(f"/api/v1/documents/{doc_id}/leaks")
    assert resp.status_code == 200
    body = resp.json()
    assert body["doc_id"] == doc_id
    assert body["source_had_covered_text"] is True
    assert body["leaks"][0]["text"] == "leaky"
    assert body["leaks"][0]["page"] == 0
    assert len(body["leaks"]) == 1

    clean = _pdf(tmp_path, [lambda p: p.insert_text((72, 100), "fine", fontsize=12)])
    clean_id = store.create_document("fine.pdf", clean.read_bytes())
    clean_resp = client.get(f"/api/v1/documents/{clean_id}/leaks")
    assert clean_resp.json() == {
        "doc_id": clean_id,
        "source_had_covered_text": False,
        "leaks": [],
    }

    assert client.get("/api/v1/documents/nope/leaks").status_code == 404
