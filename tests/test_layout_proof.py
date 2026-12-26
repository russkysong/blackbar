"""PPTX / XLSX layout proofs drawn by dxpdf when LibreOffice cannot run."""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.drawing.image import Image as XImg
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

import redactor.office.convert as convert_mod
from redactor.office.convert import ConversionError, convert_to_pdf
from redactor.office.proof_backends import DxpdfBackend

pytestmark = pytest.mark.skipif(
    not DxpdfBackend().available(Path("probe.docx")),
    reason="dxpdf cannot run in this environment",
)


@pytest.fixture(autouse=True)
def no_libreoffice(monkeypatch):
    monkeypatch.setattr(convert_mod, "soffice_status", lambda *a, **k: (False, "blocked"))


def _png(path: Path) -> Path:
    Image.new("RGB", (60, 30), (200, 0, 0)).save(path)
    return path


def _words(pdf: Path) -> dict[str, tuple]:
    with fitz.open(pdf) as doc:
        assert doc.metadata.get("producer") != "Blackbar native text proof"
        return {w[4]: w for page in doc for w in page.get_text("words")}


def test_two_column_slide_stays_side_by_side_with_picture_and_notes(tmp_path):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_textbox(Inches(0.5), Inches(1.5), Inches(4), Inches(2)).text_frame.text = "갑: 글로벡스"
    slide.shapes.add_textbox(Inches(5.2), Inches(1.5), Inches(4), Inches(2)).text_frame.text = "Party Globex"
    slide.shapes.add_picture(str(_png(tmp_path / "p.png")), Inches(4), Inches(5), Inches(2))
    slide.notes_slide.notes_text_frame.text = "Speaker reminder"
    hidden = prs.slides.add_slide(prs.slide_layouts[6])
    hidden.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.text = "Hidden draft"
    hidden._element.set("show", "0")
    src = tmp_path / "deck.pptx"
    prs.save(src)

    pdf = convert_to_pdf(src, tmp_path / "deck.pdf")
    words = _words(pdf)
    left, right = words["글로벡스"], words["Party"]
    assert right[0] > left[2] and abs(right[1] - left[1]) < 12
    assert "reminder" in words and "draft" in words
    with fitz.open(pdf) as doc:
        assert doc[0].get_images()
        assert doc.page_count == 2


def test_sheet_with_picture_gets_a_grid_proof_instead_of_refusal(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["구분", "Party", "Contact"])
    ws.append(["갑", "Globex Industries", "Helena Vossberg"])
    ws.merge_cells("A4:C4")
    ws["A4"] = "Total"
    ws.add_image(XImg(str(_png(tmp_path / "p.png"))), "E2")
    secret = wb.create_sheet("notes")
    secret["A1"] = "hidden sheet note"
    secret.sheet_state = "hidden"
    src = tmp_path / "book.xlsx"
    wb.save(src)

    pdf = convert_to_pdf(src, tmp_path / "book.pdf")
    words = _words(pdf)
    # Cells of one row line up left to right.
    assert words["Globex"][0] > words["갑"][2]
    assert words["Helena"][0] > words["Industries"][2]
    assert abs(words["Helena"][1] - words["갑"][1]) < 6
    assert "hidden" in words and "Total" in words
    with fitz.open(pdf) as doc:
        assert any(page.get_images() for page in doc)


def test_sheet_with_a_chart_is_refused_not_silently_dropped(tmp_path):
    wb = Workbook()
    ws = wb.active
    for row in (["a", 1], ["b", 2]):
        ws.append(row)
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=2))
    ws.add_chart(chart, "D2")
    src = tmp_path / "chart.xlsx"
    wb.save(src)
    with pytest.raises(ConversionError):
        convert_to_pdf(src, tmp_path / "chart.pdf")


def test_libreoffice_keeps_priority_for_slides_and_sheets(monkeypatch):
    monkeypatch.setattr(convert_mod, "soffice_status", lambda *a, **k: (True, None))
    assert not DxpdfBackend().available(Path("deck.pptx"))
    assert not DxpdfBackend().available(Path("book.xlsx"))
    assert DxpdfBackend().available(Path("memo.docx"))
