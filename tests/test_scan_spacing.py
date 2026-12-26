"""Spaces a scan reader puts inside words must not hide a name or a number."""
from dataclasses import replace

import fitz
import numpy as np
import pytest

from redactor import service
from redactor.detection.ocr_shapes import recover_scan_shapes
from redactor.ocr import engine
from redactor.ocr.engine import OcrWord, lines_of
from redactor.ocr.spacing import _fit, mark_false_spaces, split_run_on_lines
from redactor.session.store import SessionStore

SIZE = 20


def row(*words, y=100.0):
    return [OcrWord(text=t, x0=x, y0=y, x1=x + len(t) * SIZE, y1=y + SIZE, confidence=0.9, block=1, line=1)
            for t, x in words]


def printed(*starts, y=100):
    """A page with a solid 18-dot syllable at each of these places."""
    page = np.full((300, 700), 255, np.uint8)
    for x in starts:
        page[y + 1:y + SIZE - 1, x + 1:x + SIZE - 1] = 0
    return page


@pytest.mark.parametrize("space", [6, 9, 14])
def test_only_printed_spaces_are_kept(space):
    # 보호자 여준석에게, read as "보호자 여 준석 에게".
    at = [40 + SIZE * i + (space if i >= 3 else 0) for i in range(8)]
    words = row(("보호자", at[0]), ("여", at[3]), ("준석", at[4]), ("에게", at[6]))
    page = printed(*at)
    page[100:120, 0:20] = 255
    assert lines_of(mark_false_spaces(words, page, 1.0)) == "보호자 여준석에게"


def test_a_box_that_is_off_by_a_syllable_does_not_move_the_space():
    # 토스뱅크 1000: the reader's box for 크 lies over the blank after it.
    words = row(("토스", 40), ("뱅", 80), ("크", 100), ("계좌", 130))
    words[1] = replace(words[1], x1=118.0)
    words[2] = replace(words[2], x0=112.0, x1=128.0)
    _, starts = _fit(words, [(40.0, 119.0), (130.0, 169.0)], SIZE)
    assert starts == {0, 3}


def test_latin_words_and_numbers_after_korean_keep_their_space():
    words = row(("Kim", 40), ("Lee", 102), ("번호", 164), ("123", 206))
    assert [w.joined for w in mark_false_spaces(words, printed(164, 184), 1.0)] == [None] * 4


def test_a_line_that_starts_again_at_the_left_is_a_new_line():
    first, second = row(("담당자", 40), ("표지훈", 110)), row(("연락처", 40), y=130.0)
    assert lines_of(split_run_on_lines([*first, *second])) == "담당자 표지훈\n연락처"


@pytest.mark.parametrize("text, found", [
    ("대여금은 (\\35,000,000) 이며", "\\35,000,000"),
    ("카드 자동이체는 5555-5655-5565-4444로 한다", "5555-5655-5565-4444"),
    ("여권번호 15271934를 확인", "15271934"),
    ("접수번호 HN- 2026-00417", "HN- 2026-00417"),
    ("전화는 + 82 10-6620-0957 이다", "+ 82 10-6620-0957"),
    ("Passport No. X40718265=", "X40718265"),
    ("C:\\2024\\reports", None),
    ("표 3-1 및 2026-04-17 회의", None),
])
def test_labelled_numbers_a_scan_got_slightly_wrong(text, found):
    assert [s.text for s in recover_scan_shapes(text, lambda a, b: True)] == ([found] if found else [])
    assert recover_scan_shapes(text, lambda a, b: False) == []


needs_ocr = pytest.mark.skipif(
    not engine.tesseract_available() or not {"kor", "jpn", "chi_sim"} <= engine._tesseract_languages(),
    reason="needs tesseract with Korean, Japanese and Chinese")


def scan(tmp_path, text, dpi=200):
    font = fitz.Font("cjk")
    with fitz.open() as doc:
        page = doc.new_page()
        writer = fitz.TextWriter(page.rect)
        for i, line in enumerate(text.split("\n")):
            writer.append((50, 80 + 26 * i), line, font=font, fontsize=12)
        writer.write_text(page)
        picture = page.get_pixmap(dpi=dpi)
    path = tmp_path / "scan.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_image(fitz.paper_rect("a4"), pixmap=picture)
        doc.save(path)
    return path


def detected(tmp_path, path):
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(path.name, path.read_bytes())
    service.run_detection(store, doc_id)
    return " | ".join(p.span.text for p in store.load(doc_id).proposals if p.span)


@needs_ocr
def test_names_on_a_korean_scan_are_found_whole(tmp_path):
    path = scan(tmp_path, "진단서 발급 동의서\n환자 표은설은 어제 진료를 받았다.\n보호자 감태윤에게 진단서를 교부하였다.\n"
                          "담당의는 빈채원이며, 추가 검사를 시행한다.\n진료비는 우리은행 계좌에서 출금한다.")
    found = detected(tmp_path, path)
    assert "감태윤" in found and "빈채원" in found


@needs_ocr
def test_an_ordinary_korean_scan_stays_clear(tmp_path):
    path = scan(tmp_path, "회의 운영 안내\n회의는 매주 월요일 오전에 개최하며, 참석자는 자료를 미리 검토한다.\n"
                          "의장은 안건을 설명하고 구성원의 의견을 듣는다.\n연구원과 상담원도 같은 절차를 따른다.")
    assert detected(tmp_path, path) == ""


@needs_ocr
@pytest.mark.parametrize("text, lang", [
    ("賃貸借契約書\n賃貸人と賃借人は、次のとおり契約を締結する。\n物件の所在地は東京都世田谷区桜新町である。\n"
     "賃料は月額とし、敷金は契約時に支払うものとする。\n紛争は東京地方裁判所で解決する。", "jpn"),
    ("房屋租赁合同\n出租人与承租人经协商一致，签订本合同。\n租赁房屋位于北京市朝阳区建国路八十八号。\n"
     "承租人应当按时支付租金，不得擅自转租。\n本合同一式两份，双方各执一份。", "chi_sim"),
])
def test_japanese_is_not_taken_for_chinese(tmp_path, text, lang):
    with fitz.open(scan(tmp_path, text)) as doc:
        assert engine.page_ocr_lang(doc[0]) == lang
