"""Ordinary Office files that used to be refused at upload."""
import io

import pytest
from openpyxl import Workbook
from pptx import Presentation

from redactor import service
from redactor.ocr.engine import _tesseract_languages, tesseract_available
from redactor.session.store import SessionStore


def test_a_slide_with_a_soft_line_break_opens_and_exports(tmp_path):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "The director is Tiberius\vLockwood and more"
    data = io.BytesIO()
    deck.save(data)
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("a.pptx", data.getvalue())
    service.redact_text_everywhere(store, doc_id, "Tiberius Lockwood")
    service.export_document(store, doc_id)
    after = Presentation(str(store.censored_office(doc_id, "pptx"))).slides[0].shapes.title.text
    assert "Lockwood" not in after and "The director is" in after


@pytest.mark.skipif(not tesseract_available() or "kor" not in _tesseract_languages(),
                    reason="Korean tesseract not available")
def test_a_small_korean_sheet_opens(tmp_path):
    book = Workbook()
    for row in (["구분", "성명", "계좌"], ["채무자", "여준석", "신한은행 110-482-930175"],
                ["보증인", "명재희", "카카오뱅크 3333-07-4418206"]):
        book.active.append(row)
    data = io.BytesIO()
    book.save(data)
    assert SessionStore(tmp_path / "sessions").create_document("a.xlsx", data.getvalue())
