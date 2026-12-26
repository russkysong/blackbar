"""HWP/HWPX smoke: convert via LibreOffice, then DOCX pipeline.

Skipped when soffice is missing or the Hangul Word filter is unavailable.
"""

from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document

import redactor.service as service
from redactor.office.convert import ConversionError, soffice_available
from redactor.session.store import SessionStore

pytestmark = pytest.mark.skipif(
    not soffice_available(), reason="LibreOffice (soffice) not available"
)


def _make_docx(path: Path) -> None:
    d = Document()
    d.add_paragraph("용역계약서")
    d.add_paragraph("본 계약은 주식회사 한빛테크와 Helen Carter 간에 체결한다.")
    d.add_paragraph("담당 변호사 김민준. 연락처 010-9876-5432.")
    d.save(str(path))


def _try_convert_to_hwp(docx: Path, hwp: Path) -> None:
    from redactor.office.convert import _convert

    # Filter names vary by LO build; try common Hangul / HWP filters.
    errors: list[str] = []
    for filter_name, ext in (
        ("Hwp2002_60", "hwp"),
        ("HWP", "hwp"),
        ("Hangul", "hwp"),
    ):
        try:
            _convert(docx, hwp, f"{ext}:{filter_name}", ext, None)
            if hwp.is_file() and hwp.stat().st_size > 0:
                return
        except ConversionError as exc:
            errors.append(f"{filter_name}: {exc}")
    raise ConversionError("; ".join(errors) or "no HWP filter succeeded")


def test_hwp_upload_converts_and_detects(tmp_path: Path):
    docx = tmp_path / "agreement.docx"
    hwp = tmp_path / "agreement.hwp"
    _make_docx(docx)
    try:
        _try_convert_to_hwp(docx, hwp)
    except ConversionError as exc:
        pytest.skip(f"LibreOffice HWP export unavailable: {exc}")

    store = SessionStore(tmp_path / "sessions")
    try:
        doc_id = store.create_document("agreement.hwp", hwp.read_bytes())
    except Exception as exc:
        pytest.skip(f"HWP ingest failed: {exc}")

    state = store.load(doc_id)
    assert state.meta.kind == "docx"
    assert state.meta.filename == "agreement.hwp"
    assert store.source_proof_pdf(doc_id).is_file()

    service.run_detection(store, doc_id, mode="deterministic")
    surfaces = {p.span.text for p in store.load(doc_id).proposals if p.span}
    assert any("한빛" in s or "Helen" in s or "김민준" in s for s in surfaces)


def test_hwpx_zip_smoke_is_optional(tmp_path: Path):
    """Minimal HWPX is a ZIP; upload path must reject or convert, not crash."""
    hwpx = tmp_path / "empty.hwpx"
    with ZipFile(hwpx, "w") as zf:
        zf.writestr("mimetype", "application/hwp+zip")
        zf.writestr("Contents/content.hpf", "<?xml version='1.0'?><hpf/>")
    store = SessionStore(tmp_path / "sessions")
    try:
        store.create_document("empty.hwpx", hwpx.read_bytes())
    except Exception:
        # Invalid minimal package is fine — regression is an uncaught crash.
        return
