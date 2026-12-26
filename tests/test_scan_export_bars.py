"""Export of reviewed scans: no false refusals, and text left behind is still caught."""

from __future__ import annotations

import io

import fitz
import pytest
from PIL import Image, ImageDraw

from redactor.models import RedactionBox
from redactor.ocr import engine
from redactor.ocr.engine import OcrQualityError, OcrWord
from redactor.pdf.raster_verify import RasterVerificationError, verify_scan_pages
from redactor.pdf.redact import apply_redactions, verify_ocr_pages

# 150 dpi: 2.0833 pixels per point, so 69.6 pt is pixel 145 give or take a float error.
PIXELS = (1240, 900)
PAGE = (595.2, 432.0)
BOX = RedactionBox(page=0, x0=69.6, y0=97.92, x1=167.76, y1=114.24)


def scan(path):
    """A one-image page with grey all around the box, so any pixel left behind shows."""
    image = Image.new("RGB", PIXELS, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((100, 180, 420, 260), fill=(90, 90, 90))
    data = io.BytesIO()
    image.save(data, "PNG")
    with fitz.open() as doc:
        doc.new_page(width=PAGE[0], height=PAGE[1]).insert_image(fitz.Rect(0, 0, *PAGE), stream=data.getvalue())
        doc.save(path)
    return path


def redacted(source, out, box=BOX):
    apply_redactions(source, [(box, None)], out)
    return out


def test_an_edge_on_a_pixel_line_does_not_demand_the_next_pixel(tmp_path):
    source = scan(tmp_path / "scan.pdf")
    assert list(verify_scan_pages(source, redacted(source, tmp_path / "out.pdf"), [BOX])) == [0]


@pytest.mark.parametrize("side", ["x0", "y0", "x1", "y1"])
def test_one_pixel_left_inside_the_box_is_still_refused(tmp_path, side):
    source = scan(tmp_path / "scan.pdf")
    pixel = 72 / 150
    short = BOX.model_copy(update={side: getattr(BOX, side) + (pixel if side.endswith("0") else -pixel)})
    out = redacted(source, tmp_path / "out.pdf", short)
    with pytest.raises(RasterVerificationError, match="not cleared"):
        verify_scan_pages(source, out, [BOX])


def words(*texts, confidence=0.95):
    return [OcrWord(text=t, x0=0, y0=0, x1=1, y1=1, confidence=confidence, block=0, line=0) for t in texts]


@pytest.fixture
def reader(monkeypatch):
    """An OCR engine that finds the page unreadable until its solid black bars are gone."""
    seen = []

    def install(clean, poor=()):
        def ocr_page(page, lang=None, *, enforce_quality=True):
            pix = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY)
            x, y = (int(v * 150 / 72) for v in (120, 106))
            barred = pix.pixel(x, y)[0] < 128
            seen.append(barred)
            if barred and enforce_quality:
                raise OcrQualityError("too low")
            return words(*poor, confidence=0.1) if barred else words(*clean)

        monkeypatch.setattr(engine, "ocr_page", ocr_page)
        monkeypatch.setattr(engine, "page_ocr_lang", lambda page: "kor")
        return seen

    return install


def test_black_bars_do_not_make_a_redacted_page_unreadable(tmp_path, reader):
    seen = reader(["Contract"], poor=["ㅁ", "ㅠ"])
    out = redacted(scan(tmp_path / "scan.pdf"), tmp_path / "out.pdf")
    assert verify_ocr_pages(out, [0], ["Mary Doe"], bars=[BOX]).safe
    assert seen == [True, False, True]


@pytest.mark.parametrize("found", [{"clean": ["Mary", "Doe"]}, {"clean": [], "poor": ["Mary", "Doe"]}])
def test_a_name_seen_in_either_reading_is_still_refused(tmp_path, reader, found):
    reader(**found)
    out = redacted(scan(tmp_path / "scan.pdf"), tmp_path / "out.pdf")
    assert not verify_ocr_pages(out, [0], ["Mary Doe"], bars=[BOX]).safe


def test_a_page_that_stays_unreadable_is_still_refused(tmp_path, monkeypatch):
    def unreadable(page, lang=None, *, enforce_quality=True):
        raise OcrQualityError("too low")

    monkeypatch.setattr(engine, "ocr_page", unreadable)
    monkeypatch.setattr(engine, "page_ocr_lang", lambda page: "kor")
    out = redacted(scan(tmp_path / "scan.pdf"), tmp_path / "out.pdf")
    with pytest.raises(OcrQualityError):
        verify_ocr_pages(out, [0], ["Mary Doe"], bars=[BOX])


def test_a_box_that_is_not_solid_black_is_never_painted_out(tmp_path, reader):
    seen = reader(["Contract"])
    uncovered = scan(tmp_path / "scan.pdf")
    with fitz.open(uncovered) as doc:
        page = doc[0]
        page.draw_rect(fitz.Rect(BOX.x0, BOX.y0, BOX.x1, BOX.y1), color=(0, 0, 0), fill=(0, 0, 0))
        page.insert_text((75, 110), "Mary Doe", color=(1, 1, 1), fontsize=9)
        doc.save(tmp_path / "out.pdf")
    with pytest.raises(OcrQualityError):
        verify_ocr_pages(tmp_path / "out.pdf", [0], ["Mary Doe"], bars=[BOX])
    assert seen == [True]


def test_without_known_bars_nothing_changes(tmp_path, reader):
    reader(["Contract"])
    out = redacted(scan(tmp_path / "scan.pdf"), tmp_path / "out.pdf")
    with pytest.raises(OcrQualityError):
        verify_ocr_pages(out, [0], ["Mary Doe"])


def test_painting_out_a_bar_leaves_no_frame_and_spares_its_neighbours(tmp_path, monkeypatch):
    pages = []

    def ocr_page(page, lang=None, *, enforce_quality=True):
        pages.append(page.get_pixmap(dpi=300, colorspace=fitz.csGRAY))
        if enforce_quality and len(pages) == 1:
            raise OcrQualityError("too low")
        return words("Contract")

    monkeypatch.setattr(engine, "ocr_page", ocr_page)
    monkeypatch.setattr(engine, "page_ocr_lang", lambda page: "kor")
    source = tmp_path / "scan.pdf"
    mark = fitz.Rect(BOX.x1 + 1.5, BOX.y0, BOX.x1 + 6, BOX.y1)  # ink 1.5 pt to the right
    with fitz.open(scan(tmp_path / "plain.pdf")) as doc:
        doc[0].draw_rect(mark, color=None, fill=(0, 0, 0))
        doc.save(source)
    out = redacted(source, tmp_path / "out.pdf")
    assert verify_ocr_pages(out, [0], ["Mary Doe"], bars=[BOX]).safe

    barred, clean = pages[0], pages[1]
    scale, middle = 300 / 72, int((BOX.y0 + BOX.y1) / 2 * 300 / 72)
    left = [clean.pixel(x, middle)[0] for x in range(int((BOX.x0 - 1) * scale), int(BOX.x1 * scale))]
    assert min(left[4:]) == 255
    beside = [(p.pixel(x, middle)[0]) for p in (barred, clean)
              for x in range(int(mark.x0 * scale) + 1, int(mark.x1 * scale) - 1)]
    assert max(beside) == 0


def test_a_few_poorly_read_words_do_not_pass_as_a_check(tmp_path, monkeypatch):
    def ocr_page(page, lang=None, *, enforce_quality=True):
        if enforce_quality and lang is None:
            raise OcrQualityError("too low")
        return words("ALOE", "otetn:", confidence=0.2)

    monkeypatch.setattr(engine, "ocr_page", ocr_page)
    monkeypatch.setattr(engine, "page_ocr_lang", lambda page: "kor")
    out = redacted(scan(tmp_path / "scan.pdf"), tmp_path / "out.pdf")
    with pytest.raises(OcrQualityError):
        verify_ocr_pages(out, [0], ["Mary Doe"], bars=[BOX])


LINES = ["계약서", "갑: 주식회사 한빛물산  대표 김민수", "연락처: 010-1234-5678",
         "이메일: minsu.kim@example.com", "주민등록번호: 900101-1234568"]


def korean_scan(path):
    """A made-up Korean contract page as a scan, and the box around each term on it."""
    font = fitz.Font("korea")
    boxes = {}
    with fitz.open() as doc:
        page = doc.new_page(width=PAGE[0], height=PAGE[1])
        writer = fitz.TextWriter(page.rect)
        for number, line in enumerate(LINES):
            y = 60 + number * 52
            writer.append((43, y), line, font=font, fontsize=18)
            for term in ("주식회사 한빛물산", "김민수", "010-1234-5678", "900101-1234568"):
                if term in line:
                    x0 = 43 + font.text_length(line[: line.index(term)], 18)
                    boxes[term] = RedactionBox(page=0, x0=x0 - 1, y0=y - 17, y1=y + 5,
                                               x1=x0 + font.text_length(term, 18) + 1)
        writer.write_text(page)
        data = page.get_pixmap(dpi=150).tobytes("png")
    with fitz.open() as doc:
        doc.new_page(width=PAGE[0], height=PAGE[1]).insert_image(fitz.Rect(0, 0, *PAGE), stream=data)
        doc.save(path)
    return boxes


@pytest.mark.skipif(
    not engine.tesseract_available() or "kor" not in engine._tesseract_languages(),
    reason="needs Tesseract with Korean",
)
@pytest.mark.parametrize("missed", [None, "김민수", "주식회사 한빛물산", "010-1234-5678", "900101-1234568"])
def test_real_korean_scan_passes_only_when_every_term_is_covered(tmp_path, missed):
    boxes = korean_scan(tmp_path / "scan.pdf")
    bars = [box for term, box in boxes.items() if term != missed]
    apply_redactions(tmp_path / "scan.pdf", bars, tmp_path / "out.pdf")
    try:
        safe = verify_ocr_pages(tmp_path / "out.pdf", [0], list(boxes),
                                bars=list(boxes.values()), visible={0: "계약서 갑: 대표 연락처: 이메일:"}).safe
    except OcrQualityError:
        safe = False
    assert safe is (missed is None)
