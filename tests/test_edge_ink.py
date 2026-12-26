"""A redaction box on a scan must not leave part of a letter beside it."""
import numpy as np
import pytest

from redactor.models import RedactionBox
from redactor.pdf.edge_ink import cover_cut_letters, cover_missing_digits, cut_letters_in_raster


def page(*blocks, shade=0, background=255):
    gray = np.full((200, 400), background, np.uint8)
    for x0, y0, x1, y1 in blocks:
        gray[y0:y1, x0:x1] = shade
    return gray


def box(x0, y0, x1, y1):
    return RedactionBox(page=0, x0=x0, y0=y0, x1=x1, y1=y1)


def sides(gray, rect, *also):
    return cut_letters_in_raster(gray, 1.0, [box(*rect)], [box(*rect), *(box(*b) for b in also)])[0]


LETTER = (100, 80, 120, 110)


@pytest.mark.parametrize("rect,expected", [
    ((98, 75, 160, 115), ()),
    ((104, 75, 160, 115), ("left",)),
    ((60, 75, 116, 115), ("right",)),
    ((98, 84, 160, 115), ("top",)),
    ((98, 75, 160, 106), ("bottom",)),
])
def test_reports_the_side_that_cuts(rect, expected):
    assert sides(page(LETTER), rect) == expected


def test_faint_rim_and_neighbouring_words_do_not_count():
    gray = page(LETTER, (170, 80, 190, 110))
    gray[80:110, 97:98] = 230
    assert sides(gray, (98, 75, 160, 115)) == ()


def test_light_text_on_dark_and_grey_text_still_count():
    assert sides(page(LETTER, shade=255, background=20), (104, 75, 160, 115)) == ("left",)
    assert sides(page(LETTER, shade=110, background=190), (104, 75, 160, 115)) == ("left",)


def test_underline_and_table_rule_are_not_letters():
    assert sides(page(LETTER, (0, 112, 400, 114)), (98, 75, 160, 115)) == ()
    assert sides(page(LETTER, (130, 0, 132, 200)), (98, 75, 160, 115)) == ()


def test_signature_crossing_the_name_is_not_a_letter():
    gray = page(LETTER)
    for step in range(200):
        gray[199 - step: 202 - step, 60 + step: 63 + step] = 0
    assert sides(gray, (98, 75, 160, 115)) == ()


def test_neighbouring_box_that_covers_the_rest_clears_it():
    assert sides(page(LETTER), (104, 75, 160, 115), (90, 75, 106, 115)) == ()


def test_word_box_grows_over_the_letter_it_cuts_and_no_further():
    gray = page(LETTER, (170, 80, 190, 110))
    assert cover_cut_letters(gray, (108.0, 75.0, 160.0, 115.0)) == (100, 75, 160, 115)
    untouched = (98.5, 75.0, 160.0, 115.0)
    assert cover_cut_letters(gray, untouched) is untouched


def test_word_box_does_not_grow_along_rules_or_signatures():
    ruled = page(LETTER, (0, 100, 400, 102))
    rect = (98.0, 75.0, 160.0, 115.0)
    assert cover_cut_letters(ruled, rect) == rect


def test_speck_on_the_edge_is_not_a_letter():
    gray = page(LETTER, (96, 90, 99, 93))
    assert sides(gray, (98, 75, 160, 115)) == ()


def digits(*starts, comma=None):
    marks = [(x, 80, x + 12, 104) for x in starts]
    return marks + ([(comma, 100, comma + 4, 108)] if comma else [])


def test_number_box_takes_in_a_digit_boxed_with_the_word_before():
    # "金850,000円" with the box starting after the 8.
    gray = page((60, 78, 94, 106), *digits(98, 113, 128, 150, 165, 180, comma=143), (196, 78, 228, 106))
    grown = cover_missing_digits(gray, (112.0, 76.0, 200.0, 110.0), 7)
    assert grown[0] <= 98 and grown[0] > 94


def test_complete_number_box_is_left_alone():
    gray = page((60, 78, 94, 106), *digits(98, 113, 128, 150, 165, 180, comma=143))
    grown = cover_missing_digits(gray, (97.0, 76.0, 193.0, 110.0), 7)
    assert grown == (97.0, 76.0, 193.0, 110.0)


def test_number_box_does_not_take_in_a_distant_digit_or_a_wide_letter():
    far = page(*digits(60, 113, 128, 143))
    assert cover_missing_digits(far, (112.0, 76.0, 156.0, 110.0), 4)[0] == 112.0
    letter = page((84, 78, 110, 106), *digits(113, 128, 143))
    assert cover_missing_digits(letter, (112.0, 76.0, 156.0, 110.0), 4)[0] == 112.0
