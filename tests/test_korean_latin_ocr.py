"""Addresses, names and numbers in Latin letters on Korean scans, without losing the Korean."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from redactor.ocr import engine
from redactor.ocr.engine import OcrError, OcrWord
from redactor.ocr.mixed_script import combine_readings, join_underscored, replace_runs, unsure_runs


def words(*items, y=0, line=0):
    """(text, confidence, x0, x1) on one line, ten units high."""
    return [OcrWord(text=t, x0=x0, y0=y, x1=x1, y1=y + 10, confidence=c, block=1, line=line)
            for t, c, x0, x1 in items]


def texts(found):
    return [w.text for w in found]


def test_a_garbled_address_is_taken_from_the_mixed_reading():
    korean = words(("이메일", .93, 0, 30), ("01054.1101(@@×31010168", .11, 34, 120))
    mixed = words(("이메일", .93, 0, 30), ("minsu.kim@example.com", .89, 34, 121))
    assert texts(combine_readings(korean, mixed)) == ["이메일", "minsu.kim@example.com"]


def test_korean_read_with_certainty_is_never_turned_into_capitals():
    korean = words(("조", .75, 0, 10), ("건", .75, 11, 20), ("을", .75, 21, 30))
    mixed = words(("AUS", .99, 0, 30))
    assert texts(combine_readings(korean, mixed)) == ["조", "건", "을"]


def test_an_ending_glued_to_an_address_must_survive():
    korean = words(("0105@06×2017", .1, 0, 80), ("으", .93, 81, 90), ("로", .93, 91, 100))
    assert texts(combine_readings(korean, words(("a.kim@example.com으로", .8, 0, 100)))) == ["a.kim@example.com으로"]
    assert len(combine_readings(korean, words(("a.kim@example.com22", .99, 0, 100)))) == 3


def test_a_surer_number_wins_and_a_less_sure_one_does_not():
    wrong, right = words(("010-1234-56178", .06, 0, 80)), words(("010-1234-5678", .87, 0, 80))
    assert texts(combine_readings(wrong, right)) == ["010-1234-5678"]
    assert texts(combine_readings(right, wrong)) == ["010-1234-5678"]


def test_replaced_words_stay_on_their_line_and_in_order():
    korean = words(("가", .9, 0, 10), ("33", .1, 20, 40), ("나", .9, 50, 60), line=4)
    mixed = words(("Mary", .9, 20, 29), ("Doe", .9, 31, 40), line=9)
    found = combine_readings(korean, mixed)
    assert texts(found) == ["가", "Mary", "Doe", "나"]
    assert {(w.block, w.line) for w in found} == {(1, 4)}


def test_only_doubtful_bits_are_read_again():
    line = words(("은", .93, 0, 10), ("팀장", .5, 12, 30), ("68048", .4, 32, 60), (".860@0", .0, 62, 90),
                 ("또는", .93, 92, 110), ("4417", .93, 112, 130))
    assert unsure_runs(line) == [[2, 3]]


def test_an_address_is_believed_by_its_shape():
    old = words(("9600)11", .41, 0, 30), ("360@06×2170016", .13, 32, 90))
    new = words(("soojin_", .19, 0, 30), ("bae@example.com2’", .19, 32, 90))
    found = replace_runs(old, [([0, 1], new)])
    assert texts(found) == ["soojin_bae@example.com"]
    assert (found[0].x0, found[0].x1) == (0, 90)


def test_doubtful_korean_is_not_replaced_by_unsure_english():
    old = words(("층", .39, 0, 10))
    assert texts(replace_runs(old, [([0], words(("SE", .7, 0, 10)))])) == ["층"]
    assert texts(replace_runs(old, [([0], [])])) == ["층"]


@pytest.mark.parametrize("separator,joined", [("_", True), (" ", False)])
@pytest.mark.parametrize("size", [30, 40, 50])
@pytest.mark.parametrize("stretched", [False, True])
def test_an_underscore_is_told_from_a_space_by_its_ink(separator, joined, size, stretched):
    image = Image.new("L", (900, 160), 255)
    draw, font = ImageDraw.Draw(image), ImageFont.load_default(size)
    draw.text((40, 50), f"soojin{separator}bae@example.com", font=font, fill=25)
    end = 40 + draw.textlength("soojin", font=font)
    start = 40 + draw.textlength(f"soojin{separator}", font=font)
    if stretched and joined:
        end = start
    _, top, _, foot = draw.textbbox((40, 50), "soojin_bae@", font=font)
    pair = [OcrWord(text="soojin", x0=40, y0=top, x1=end, y1=foot, confidence=.7),
            OcrWord(text="bae@example.com", x0=start, y0=top, x1=800, y1=foot, confidence=.7)]
    found = texts(join_underscored(pair, np.asarray(image), 1.0))
    assert found == (["soojin_bae@example.com"] if joined else ["soojin", "bae@example.com"])


FONT = Path("/System/Library/Fonts/Supplemental/AppleGothic.ttf")


@pytest.fixture
def real():
    if not FONT.exists() or not shutil.which("tesseract") or not {"kor", "eng"} <= engine._tesseract_languages():
        pytest.skip("needs Tesseract with kor and eng, and a Korean font")


@pytest.fixture
def page(tmp_path):
    """A made-up page, plus the pixels one address takes up on it."""
    image = Image.new("L", (2480, 700), 255)
    draw, font = ImageDraw.Draw(image), ImageFont.truetype(str(FONT), 42)
    lines = ["계약 조건을 다음과 같이 정하고 서명한다.", "담당자 이메일은 minsu.kim@example.com 입니다.",
             "을은 매월 말일에 보수를 지급받는다.", "수리 요청은 repair-desk@example.org에 접수한다."]
    for n, line in enumerate(lines):
        draw.text((190, 110 + n * 110), line, font=font, fill=25)
    before = 190 + draw.textlength("담당자 이메일은 ", font=font)
    path = tmp_path / "page.png"
    image.save(path)
    return path, (before, before + draw.textlength("minsu.kim@example.com", font=font))


def test_real_reading_finds_the_addresses_and_keeps_the_korean(real, page):
    path, (left, right) = page
    found = engine._run_tesseract(path, 1.0, "kor")
    everything = "".join(texts(found))
    for part in ("조건을", "minsu.kim@example.com", "을은매월말일에", "repair-desk@example.org", "접수한다"):
        assert part in everything
    x0, _, x1, _ = next(w for w in found if "minsu" in w.text).redact_rect
    assert x0 <= left + 4 and x1 >= right - 4


def test_a_failed_second_reading_leaves_the_korean_one(real, page, monkeypatch):
    run = engine._run_tesseract

    def only_korean(path, scale, lang=None, **options):
        if lang != "kor":
            raise OcrError("no")
        return run(path, scale, lang, **options)

    monkeypatch.setattr(engine, "_run_tesseract", only_korean)
    assert "조건을" in "".join(texts(only_korean(page[0], 1.0, "kor")))


def test_a_language_set_by_hand_is_used_as_is(real, page, monkeypatch):
    monkeypatch.setenv("REDACTOR_OCR_LANG", "kor")
    engine.get_settings.cache_clear()
    try:
        assert "minsu.kim@example.com" not in "".join(texts(engine._run_tesseract(page[0], 1.0)))
    finally:
        monkeypatch.undo()
        engine.get_settings.cache_clear()


def test_a_surname_read_as_digits_is_put_right_even_with_a_korean_ending_stuck_to_it():
    old = words(("Leopold", .93, 0, 40), ("\\82006(", .48, 44, 90))
    new = words(("Leopold", .93, 0, 40), ("Vance(#]", .57, 45, 92), ("=", .22, 93, 95))
    found = replace_runs(old, [([0, 1], new)])
    assert texts(found) == ["Leopold", "Vance"]
    assert found[1].redact_rect[0] == 44 and found[1].redact_rect[2] == 92


def test_words_read_as_digits_are_not_guessed_at():
    # A number, a sure reading and Korean stay, whatever the English model says.
    for text, confidence in (("391-910284", .9), ("보안", .3), ("\\78,400", .7)):
        old = words((text, confidence, 0, 40), ("ok", .99, 44, 50))
        assert texts(replace_runs(old, [([0, 1], words(("Vance", .5, 0, 40)))])) == [text, "ok"]
    junk = words(("\\82006", .1, 0, 40), ("of", .99, 44, 50))
    assert texts(replace_runs(junk, [([0, 1], words(("Wqzx=", .3, 0, 40)))])) == ["\\82006", "of"]


@pytest.mark.parametrize("read,kept", [
    ("Vance2]", "Vance"), ("Solheim=}", "Solheim"), ("Royalty=", "Royalty"),
    ("a.kim@example.com|", "a.kim@example.com|"), ("Ltd.", "Ltd."), ("Room12", "Room12"), ("(Doha", "(Doha"),
])
def test_what_a_korean_ending_became_is_cut_from_an_english_word(read, kept):
    assert texts(replace_runs(words((read, .9, 0, 40)), [])) == [kept]


def test_a_name_that_wraps_is_read_again_line_by_line():
    wrapped = words(("Marguerite", .95, 150, 208), ("^&9700", .45, 61, 132))
    assert unsure_runs(wrapped) == [[1]]
