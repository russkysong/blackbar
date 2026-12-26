"""Labels and stand-ins on pages stored sideways read the way the page is displayed."""

from __future__ import annotations

import fitz
import pytest
from pdfminer.high_level import extract_text

from redactor.models import RedactionBox
from redactor.pdf.redact import TextInsertionError, apply_redactions, apply_replacements

BOX = RedactionBox(page=0, x0=100, y0=100, x1=220, y1=118)


def draw(tmp_path, kind, text, rotation, box=BOX):
    source, out = tmp_path / "source.pdf", tmp_path / "out.pdf"
    with fitz.open() as doc:
        doc.new_page(width=400, height=600).set_rotation(rotation)
        doc.save(source)
    if kind == "label":
        apply_redactions(source, [(box, text)], out)
    else:
        apply_replacements(source, [([box], text)], out)
    return out


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("kind,text", [("label", "Person 12"), ("replace", "Alex Smith"), ("replace", "김민준")])
def test_text_is_upright_in_one_piece_and_inside_its_box(tmp_path, kind, text, rotation):
    out = draw(tmp_path, kind, text, rotation)
    with fitz.open(out) as doc:
        page = doc[0]
        lines = [line for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])]
        assert ["".join(span["text"] for span in line["spans"]) for line in lines] == [text]
        upright = fitz.Matrix(page.rotation)
        direction = fitz.Point(lines[0]["dir"]) * upright
        assert (round(direction.x), round(direction.y)) == (1, 0)
        shown = fitz.Rect(lines[0]["bbox"]) * page.rotation_matrix
        assert fitz.Rect(BOX.x0 - .01, BOX.y0 - .01, BOX.x1 + .01, BOX.y1 + .01).contains(shown)
    assert text in extract_text(out)


@pytest.mark.parametrize("rotation", [90, 180, 270])
@pytest.mark.parametrize("kind,text", [("label", "Person 12"), ("replace", "Alex Smith")])
def test_a_turned_page_looks_exactly_like_an_unturned_one_around_the_box(tmp_path, kind, text, rotation):
    def picture(turn):
        with fitz.open(draw(tmp_path, kind, text, turn)) as doc:
            clip = fitz.Rect(BOX.x0 - 4, BOX.y0 - 4, BOX.x1 + 4, BOX.y1 + 4)
            pix = doc[0].get_pixmap(dpi=144, clip=clip, colorspace=fitz.csGRAY)
            return pix.width, pix.height, pix.samples

    (width, height, plain), (w, h, turned) = picture(0), picture(rotation)
    assert (width, height) == (w, h)
    assert sum(abs(a - b) for a, b in zip(plain, turned)) / len(plain) < 6


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_text_that_does_not_fit_is_refused_the_same_at_every_rotation(tmp_path, rotation):
    narrow = BOX.model_copy(update={"x1": 108})
    with pytest.raises(TextInsertionError):
        draw(tmp_path, "replace", "Jonathan Christopher Smith", rotation, narrow)


@pytest.mark.parametrize("rotation", [90, 270])
@pytest.mark.parametrize("kind,text", [("label", "Person 12"), ("replace", "김민준")])
def test_a_tall_narrow_box_keeps_the_text_in_one_line_along_the_box(tmp_path, kind, text, rotation):
    tall = RedactionBox(page=0, x0=100, y0=100, x1=114, y1=170)
    with fitz.open(draw(tmp_path, kind, text, rotation, tall)) as doc:
        hits = doc[0].search_for(text)
        assert len(hits) == 1
        assert fitz.Rect(99.9, 99.9, 114.1, 170.1).contains(hits[0] * doc[0].rotation_matrix)
