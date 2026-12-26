"""Names, numbers and addresses that run over the end of a line or a page."""
import time

import fitz
import pytest

from redactor.detection.engine import build_engine
from redactor.models import RedactionBox
from redactor.pdf.redact import _text_anchor

ENGINE = build_engine("deterministic")


@pytest.mark.parametrize("text, values", [
    ("보증인은 김\n민준이며 주소는 서울이다", ["김\n민준"]),
    ("담당 간호사 박서\n연이 확인하였다.", ["박서\n연"]),
    ("계약자 이도현과 그 배우자 최수\n아는 함께 서명한다.", ["이도현", "최수\n아"]),
    ("The guarantor is Theodore\nVance of Leeds.", ["Theodore\nVance"]),
    ("signed by Margaret Ellen Fitz-\ngerald on Monday", ["Margaret Ellen Fitz-\ngerald"]),
    ("Call 020 7946\n0958 after six.", ["020 7946\n0958"]),
    ("email margaret.fitz@\nexample.org today", ["margaret.fitz@\nexample.org"]),
    ("연락처 010-2345-\n6789로 전화", ["010-2345-\n6789"]),
    ("주민등록번호 850214-\n1234567", ["850214-\n1234567"]),
    ("주소: 서울특별시 강남구\n테헤란로 152, 1203호", ["서울특별시 강남구\n테헤란로 152, 1203호"]),
    ("保証人の佐藤\n健一は署名した。", ["佐藤\n健一"]),
    ("電話は03-1234-\n5678です", ["03-1234-\n5678"]),
    ("住所：東京都新宿区西新宿\n2-8-1", ["東京都新宿区西新宿\n2-8-1"]),
    ("Поручитель Иванов\nСергей Петрович подписал", ["Иванов\nСергей Петрович"]),
    ("телефон +7 916 123-\n45-67 вечером", ["+7 916 123-\n45-67"]),
    ("проживает: г. Москва, ул. Тверская,\nд. 12, кв. 45", ["г. Москва, ул. Тверская,\nд. 12, кв. 45"]),
    ("IBAN GB29 NWBK 6016\n1331 9268 19", ["GB29 NWBK 6016\n1331 9268 19"]),
    ("Card 4111 1111 1111\n1111 exp 12/27", ["4111 1111 1111\n1111"]),
    ("passport number 5330\n12894", ["5330\n12894"]),
    ("NI number QQ 12 34\n56 C", ["QQ 12 34\n56 C"]),
    ("계좌 국민은행 123456-\n01-234567", ["123456-\n01-234567"]),
    ("Name\n\nSiobhan Kearney\n\nPhone\n\n0151 496 0733", ["Siobhan Kearney", "0151 496 0733"]),
    ("성명\n\n편가온\n\n연락처\n\n010 2345 6789", ["편가온", "010 2345 6789"]),
    ("氏名\n\n蛭子井 凪\n\n電話\n\n090 1234 5678", ["蛭子井 凪", "090 1234 5678"]),
    ("ФИО\n\nЖурба Лада\n\nТелефон\n\n8 916 123 45 67", ["Журба Лада", "8 916 123 45 67"]),
    ("The keys are held by Ingrid Solheim at 61 Harrow\fRoad, London W6 7XZ until June", ["61 Harrow\fRoad, London W6 7XZ"]),
    ("계약자는 담당 간호사 박서\f연이 확인하였다", ["박서\f연"]),
    ("입금 계좌는 三菱UFJ銀行 普通\n1342486に入金を受けることにした。", ["1342486"]),
    ("Ключи хранит сторож по адресу г. Москва, ул.\nТверская, д. 15, кв. 16, пока счёт", ["г. Москва, ул.\nТверская, д. 15, кв. 16"]),
])
def test_found_across_the_break(text, values):
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    assert [v for v in values if any(c.isalnum() and text.index(v) + i not in covered for i, c in enumerate(v))] == []


@pytest.mark.parametrize("text", [
    "후보자 인사청문회 개요\n후보자 프로필",
    "First paragraph ends with Rose\n\nHolt Street is closed",
    "Open the valve and wait for the green\nlight before you press the button again.",
    "다음 주 수요일 회의에서는 예산을\n검토하고 일정을 다시 정하기로 했다.",
    "Total for the first quarter is 1204\n5678 units were returned in the second.",
])
def test_nothing_is_made_up_from_two_lines(text):
    assert [s.text for s in ENGINE.detect(text) if "\n" in s.text] == []


def test_two_people_on_two_lines_stay_two():
    found = [s.text for s in ENGINE.detect("Present were our guests Theodore Vance\nMargaret Kearney and the board")]
    assert not any("\n" in name for name in found)


def test_no_span_crosses_a_page():
    assert not any("\f" in s.text for s in ENGINE.detect("The keys are held by Margaret\n\fKearney until the summer"))


def test_a_label_goes_where_it_fits_on_one_line():
    stub = RedactionBox(page=0, x0=184, y0=244, x1=200, y1=258)
    rest = RedactionBox(page=0, x0=30, y0=258, x1=110, y1=272)
    with fitz.open() as doc:
        doc.new_page()
        assert _text_anchor([stub, rest], "Phone 3", 7, doc=doc) is rest


def test_long_text_with_many_breaks_is_quick():
    from redactor.detection.wrapped_lines import _joined

    began = time.process_time()
    _joined("Aa bb-\n" * 40_000, solid=True)
    assert time.process_time() - began < 2
