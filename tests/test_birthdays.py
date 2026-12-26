"""Birthdays in every written form, and dates that are not birthdays."""
import pytest

from redactor.detection.birthdays import BirthdayDetector
from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")
C = []
for d in ("7 Feb 1984","07-Feb-1984","Feb 7, 1984","7th February 1984","February 7th, 1984","07.02.1984","7/2/84","1984-02-07","07 02 1984","7-2-1984","07FEB1984","'84.2.7"):
    for f in ("DOB {} matches","D.O.B. {}","Date of birth: {}.","born {} in Leeds","Born on {}.","b. {}","Birthday - {}","Birthdate {}","DOB={}"): C.append((f.format(d),d))
for d in ("1984.2.7","84.02.07","1984년 2월 7일","1984-02-07","84년 2월 7일","19840207","840207","1984/02/07","1984. 2. 7."):
    for f in ("생년월일 {} 확인","생일은 {}이에요","생일: {}","{}생","{} 출생","생년월일({})"): C.append((f.format(d),d))
for d in ("1984年2月7日","1984/2/7","昭和59年2月7日","S59.2.7","1984.2.7","19840207","昭和五十九年二月七日","59年2月7日"):
    for f in ("生年月日 {} 確認","誕生日は{}です","{}生まれ","{}生","生年月日：{}"): C.append((f.format(d),d))
for d in ("07.02.1984","7 февраля 1984","7 февраля 1984 года","07.02.84","07/02/1984","7 фев. 1984","1984-02-07","07-02-1984"):
    for f in ("дата рождения {}","{} г.р.","родился {} в Туле","родилась {}","д.р. {}","ДР: {}","{} — дата рождения"): C.append((f.format(d),d))


def test_every_written_form_of_a_birthday_is_marked():
    missed = []
    for text, date in C:
        covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
        if any(c.isalnum() and text.index(date) + i not in covered for i, c in enumerate(date)):
            missed.append(text)
    assert missed == []


def test_the_same_date_without_its_label_is_marked_too():
    text = "07.02.1984 — дата рождения. Паспорт при нем, дата 07.02.1984. Осмотр 08.02.2024."
    assert [s.text for s in BirthdayDetector().detect(text)] == ["07.02.1984", "07.02.1984"]


@pytest.mark.parametrize("text", [
    "1984년생 직원 200명", "2024.05.01 생산 완료", "20240501생산", "2024年5月1日生産", "2024年5月1日生効", "fig. b. 12.5.10 shows",
    "rebar b. 10 12 2020", "생일 파티 2024-12-24 예정", "reborn 12.12.12", "2024년 5월 1일 출생률 발표", "The company was born 2019-01-02-03",
])
def test_other_dates_are_not_birthdays(text):
    assert [s.text for s in BirthdayDetector().detect(text)] == []
