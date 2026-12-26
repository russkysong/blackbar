"""Accepted spots on scans and pictures are checked in pixels, whatever OCR reads."""

from __future__ import annotations

import io

import fitz
import pytest
from PIL import Image, ImageDraw

from redactor import service
from redactor.config import get_settings
from redactor.models import Category, Proposal, ProposalStatus, RedactionBox, ScannedPage, Source, TextSpan
from redactor.pdf.cover_check import uncovered_spots
from redactor.pdf.document import PdfDocument
from redactor.pdf.redact import apply_redactions
from redactor.session.store import SessionStore

BOX = RedactionBox(page=0, x0=60.3, y0=80.7, x1=200.2, y1=100.4)
SPOTS = [(BOX, "'Mary Doe'")]


def scan(path, *, mode="RGB", kind="PNG", rotation=0, pixels=1240, hidden_text=False):
    """A page that is one picture full of dark strokes."""
    image = Image.new("RGB", (pixels, pixels), "#f4efe6")
    draw = ImageDraw.Draw(image)
    step = max(pixels // 90, 4)
    for y in range(0, pixels, step):
        draw.line((0, y, pixels, y), fill="#333333", width=max(step // 3, 1))
    data = io.BytesIO()
    image.convert(mode).save(data, kind)
    with fitz.open() as doc:
        page = doc.new_page(width=300, height=300)
        page.insert_image(page.rect, stream=data.getvalue())
        if hidden_text:
            page.insert_text((62, 95), "Mary Doe agrees to the public terms below", fontsize=6, render_mode=3)
        page.set_rotation(rotation)
        doc.save(path)
    return path


@pytest.mark.parametrize("mode,kind", [("RGB", "PNG"), ("L", "JPEG"), ("1", "TIFF"), ("P", "PNG"),
                                       ("CMYK", "JPEG"), ("RGBA", "PNG")])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("label", [None, "Person 1"])
def test_a_covered_spot_passes_on_any_picture(tmp_path, mode, kind, rotation, label):
    source = scan(tmp_path / "scan.pdf", mode=mode, kind=kind, rotation=rotation)
    apply_redactions(source, [(BOX, label)], tmp_path / "out.pdf")
    assert uncovered_spots(tmp_path / "out.pdf", SPOTS, {0}) == []


@pytest.mark.parametrize("pixels", [150, 300, 620, 2500])
def test_coarse_and_fine_pictures_pass(tmp_path, pixels):
    apply_redactions(scan(tmp_path / "scan.pdf", pixels=pixels), [BOX], tmp_path / "out.pdf")
    assert uncovered_spots(tmp_path / "out.pdf", SPOTS, {0}) == []


@pytest.mark.parametrize("rotation", [0, 90])
@pytest.mark.parametrize("scanned", [{0}, set()])
def test_a_missing_bar_is_reported(tmp_path, rotation, scanned):
    source = scan(tmp_path / "scan.pdf", rotation=rotation)
    assert uncovered_spots(source, SPOTS, scanned) == ["page 1: 'Mary Doe' is not blacked out"]


def test_a_bar_that_only_hides_the_picture_is_reported(tmp_path):
    with fitz.open(scan(tmp_path / "scan.pdf")) as doc:
        doc[0].draw_rect(fitz.Rect(BOX.x0, BOX.y0, BOX.x1, BOX.y1), color=(0, 0, 0), fill=(0, 0, 0))
        doc.save(tmp_path / "out.pdf")
    assert uncovered_spots(tmp_path / "out.pdf", SPOTS, {0}) == [
        "page 1: 'Mary Doe' is still in the picture under its black box"]


@pytest.mark.parametrize("side,by", [("x0", 6), ("x1", -6), ("y0", 3), ("y1", -3)])
def test_a_bar_that_is_too_small_is_reported(tmp_path, side, by):
    short = BOX.model_copy(update={side: getattr(BOX, side) + by})
    apply_redactions(scan(tmp_path / "scan.pdf"), [short], tmp_path / "out.pdf")
    assert uncovered_spots(tmp_path / "out.pdf", SPOTS, {0}) == ["page 1: 'Mary Doe' is not blacked out"]


def test_a_stand_in_typed_over_an_intact_picture_is_reported(tmp_path):
    source = scan(tmp_path / "scan.pdf")
    assert uncovered_spots(source, [], set(), typed_over=SPOTS) == [
        "page 1: 'Mary Doe' is still in the picture under its stand-in"]
    apply_redactions(source, [BOX], tmp_path / "out.pdf")
    assert uncovered_spots(tmp_path / "out.pdf", [], set(), typed_over=SPOTS) == []


def test_plain_text_pages_without_pictures_are_left_to_the_text_checks(tmp_path):
    with fitz.open() as doc:
        doc.new_page().insert_text((60, 95), "Mary Doe")
        doc.save(tmp_path / "text.pdf")
    assert uncovered_spots(tmp_path / "text.pdf", SPOTS, set()) == []


@pytest.fixture
def exported(tmp_path, monkeypatch):
    """Export one accepted name on a page where OCR never recognizes anything again."""
    monkeypatch.setenv("REDACTOR_PSEUDONYMS_PATH", str(tmp_path / "vault.json"))
    get_settings.cache_clear()
    monkeypatch.setattr("redactor.ocr.engine.ocr_page", lambda page, *a, **k: [])

    def run(box=BOX, *, mode="box", searchable=False, rotation=0):
        source = scan(tmp_path / "source.pdf", hidden_text=searchable, rotation=rotation)
        if not searchable:
            def words(doc):
                doc.ocr_pages = {0}
                return [[(62, 82, 120, 99, "Mary", 0, 0, 0, .99), (124, 82, 198, 99, "Doe", 0, 0, 1, .99)]]

            monkeypatch.setattr(PdfDocument, "_collect_page_word_lists", words)
        store = SessionStore(tmp_path / "sessions")
        doc_id = store.create_document(source.name, source.read_bytes())
        state = store.load(doc_id)
        state.meta.scanned_pages = (
            [] if searchable else [ScannedPage(page=0, extractable_chars=0, ocr_used=True)])
        state.proposals = [Proposal(
            id="p", boxes=[box], status=ProposalStatus.ACCEPTED,
            span=TextSpan(start=0, end=8, text="Mary Doe", category=Category.PERSON, sources=[Source.OCR]))]
        store.save(doc_id, state)
        return store, doc_id, lambda: service.export_document(store, doc_id, mode=mode)

    yield run
    get_settings.cache_clear()


def refusal(store, doc_id, export):
    with pytest.raises(service.ExportRefused) as refused:
        export()
    assert refused.value.code == "verification_failed"
    assert not store.redacted_pdf(doc_id).exists()
    return refused.value.leaks


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("mode", ["box", "label", "replace"])
def test_export_passes_when_the_spot_is_covered(exported, mode, rotation):
    assert exported(mode=mode, rotation=rotation)[2]()[2].safe


@pytest.mark.parametrize("searchable", [False, True])
def test_export_refuses_a_bar_that_was_never_drawn_even_if_ocr_reads_nothing(exported, monkeypatch, searchable):
    store, doc_id, export = exported(searchable=searchable)

    def text_only(src, boxes, out):
        with fitz.open(src) as doc:
            page = doc[0]
            page.add_redact_annot(page.rect, fill=False)
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
            doc.save(out)

    monkeypatch.setattr(service, "apply_redactions", text_only)
    assert refusal(store, doc_id, export) == ["page 1: 'Mary Doe' is not blacked out"]


@pytest.mark.parametrize("mode", ["box", "label", "replace"])
def test_export_of_a_searchable_scan_passes(exported, mode):
    assert exported(searchable=True, mode=mode, box=BOX.model_copy(update={"x0": 58, "x1": 92}))[2]()[2].safe


def test_export_refuses_a_box_moved_off_its_text(exported):
    moved = RedactionBox(page=0, x0=60, y0=200, x1=200, y1=220)
    assert refusal(*exported(box=moved)) == ["page 1: 'Mary Doe' is not under its box"]
