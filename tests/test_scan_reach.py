"""Text a first scan reading skips or misreads must still be found, or stop the export."""
import fitz
import numpy as np
import pytest

from redactor.ocr.engine import OcrWord, insert_rows, script_to_ocr_lang, unread_ink
from redactor.service import _verify_replacements_present
from redactor.pdf.redact import VerificationResult
from redactor.survivors import misread_copies


def word(text, x, y, block=1, line=1):
    return OcrWord(text=text, x0=x, y0=y, x1=x + 60, y1=y + 20, confidence=0.9, block=block, line=line)


def test_a_skipped_row_is_noticed_and_ruled_lines_are_not():
    page = np.full((600, 900), 255, np.uint8)
    page[100, 50:850] = page[300, 50:850] = 0
    page[100:300, 50] = 0
    assert unread_ink(page, [], 1.0) is None
    page[180:210, 200:400:6] = page[180:210, 201:400:6] = page[180:210, 202:400:6] = 0
    assert unread_ink(page, [], 1.0) is not None
    read = OcrWord(text="x", x0=195, y0=175, x1=405, y1=215, confidence=0.9)
    assert unread_ink(page, [read], 1.0) is None


def test_a_skipped_row_goes_between_the_rows_around_it():
    words = [word("above", 0, 0, 1, 1), word("below", 0, 100, 1, 2)]
    out = insert_rows(words, [word("Vance", 80, 50), word("Leopold", 0, 50)])
    assert [w.text for w in out] == ["above", "Leopold", "Vance", "below"]


def test_cyrillic_pages_are_read_as_russian():
    assert script_to_ocr_lang("Cyrillic", {"eng", "rus"}) == "rus+eng"


@pytest.mark.parametrize("text, expected", [
    ("5. Leopold Vance2] met", "Leopold Vance"),
    ("Leopold \\82006( met", "Leopold \\82006("),
    ("Leopold met Ingrid", None),
    ("Leopold (CEO) met", None),
])
def test_a_misread_copy_of_a_name_is_offered(text, expected):
    found = [text[a:b] for a, b in misread_copies(text, "Leopold Vance", person=True)]
    assert found == ([expected] if expected else [])


def test_a_won_amount_typed_in_the_cjk_font_counts_as_readable(tmp_path):
    out = tmp_path / "a.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        writer = fitz.TextWriter(page.rect)
        writer.append((50, 50), "₩47,915,968", font=fitz.Font("cjk"), fontsize=11)
        writer.write_text(page)
        doc.save(out)
    base = VerificationResult(safe=True, leaks=[])
    assert _verify_replacements_present(out, ["₩47,915,968"], base).safe
    assert not _verify_replacements_present(out, ["₩11,111,111"], base).safe


def test_text_found_by_the_re_read_becomes_a_box_to_accept():
    from redactor.survivors import found_on_page

    words = [word("Name", 0, 0), word("Leopold", 80, 0), word("Vance", 160, 0)]
    found = found_on_page(words, ["Leopold Vance"], [], 0)
    assert [(p.span, p.boxes[0].x0, p.boxes[0].x1) for p in found] == [(None, 80, 220)]
    assert found_on_page(words, ["Leopold Vance"], found[0].boxes, 0) == []
