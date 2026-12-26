"""The "Name" column of a table: unusual names, missing cells, and tables that list no people."""
import time

import pytest

from redactor.detection.name_columns import NameColumnDetector


def found(text):
    spans = NameColumnDetector().detect(text)
    assert all(text[s.start:s.end] == s.text for s in spans)
    return [s.text for s in sorted(spans, key=lambda s: s.start)]


def cells(*rows):
    return "\n".join(c for row in rows for c in row if c)


@pytest.mark.parametrize("rows, names", [
    ([("번호", "성명", "부서", "내선"), ("1", "남궁솔", "재무팀", "4417"), ("2", "뇌만근", "", "4432"), ("3", "편소이", "영업팀", ""), ("4", "제갈윤", "전산팀", "4419")],
     ["남궁솔", "뇌만근", "편소이", "제갈윤"]),
    ([("番号", "氏名", "部署", "内線"), ("1", "勅使河原 蒼", "経理部", "4417"), ("2", "小鳥遊 凪", "倉庫", "4432")], ["勅使河原 蒼", "小鳥遊 凪"]),
    ([("№", "ФИО", "Отдел", "Телефон"), ("1", "Цой Вилена", "Склад", "4417"), ("2", "Ким Радмила", "ИТ", "4432")], ["Цой Вилена", "Ким Радмила"]),
    ([("First name", "Last name", "Role", "City"), ("Bjarne", "Skúlason", "Driver", "York"), ("Oona", "Pellinen", "Engineer", "Hull")],
     ["Bjarne", "Skúlason", "Oona", "Pellinen"]),
    ([("ID", "Employee name", "Salary"), ("1", "Thandiwe Mokoena", "41,000"), ("2", "Xiadani Quispe", "39,500"), ("", "Total", "80,500")],
     ["Thandiwe Mokoena", "Xiadani Quispe"]),
])
def test_every_name_in_the_column_is_found(rows, names):
    assert found("Staff list\n" + cells(*rows) + "\nEnd of the list.") == names


@pytest.mark.parametrize("text, names", [
    ("성명\t부서\t내선\n남궁솔\t재무팀\t4417\n편소이\t영업팀\t4401", ["남궁솔", "편소이"]),
    ("| Name | Role | City |\n|---|---|---|\n| Bjarne Skúlason | Driver | York |\n| Oona Pellinen | Engineer | Hull |", ["Bjarne Skúlason", "Oona Pellinen"]),
    ("번호 성명 부서 내선\n1 남궁솔 재무팀 4417\n2 편소이 영업팀 4401\n이상 두 명이다.", ["남궁솔", "편소이"]),
    ("Name            Role          City\nBjarne Skúlason     Driver        York\nOona Pellinen       Engineer      Hull", ["Bjarne Skúlason", "Oona Pellinen"]),
])
def test_a_table_with_a_row_on_each_line(text, names):
    assert found(text) == names


@pytest.mark.parametrize("text", [
    cells(("Name", "Qty", "Price"), ("Blue Widget", "4", "12.50"), ("Red Bracket", "9", "3.10")),
    cells(("이름", "수량", "단가"), ("볼펜", "4", "1200"), ("공책", "9", "3100")),
    cells(("Name", "Type", "Default"), ("Timeout", "Number", "30"), ("Retries", "Number", "3")),
    "| Name | Description |\n|---|---|\n| Detect | Finds text |\n| Export | Saves a file |",
    "성명\n주소\n연락처\n위 사항을 확인합니다.\n서명란",
    "Name\nSignature\nDate\nThe parties have read this agreement.\nPage 2",
    "The name\nof the company\nis not given here.",
    "氏名\n住所\n電話番号\n以上の内容に同意します。",
])
def test_goods_settings_and_empty_forms_name_nobody(text):
    assert found(text) == []


@pytest.mark.parametrize("rows, names", [
    ([("Name", "Thandiwe Mokoena", "Date of birth", "14 March 1987"), ("Address", "8 Kelso Gardens, Leeds", "Next of kin", "Bjarne Skúlason (husband) 07700 900431"),
      ("Known as", "Thandi", "GP", "Dr Xiadani Quispe")], ["Thandiwe Mokoena", "Bjarne Skúlason", "Thandi", "Dr Xiadani Quispe"]),
    ([("성명", "뇌만근", "생년월일", "1987.03.14"), ("직업", "용접공", "비상연락처", "남궁솔 (배우자) 010-7721-0034")], ["뇌만근", "남궁솔"]),
    ([("氏名", "勅使河原 蒼", "生年月日", "1987年3月14日"), ("職業", "溶接工", "続柄", "本人")], ["勅使河原 蒼"]),
    ([("ФИО", "Цой Вилена Аркадьевна", "Дата рождения", "14.03.1987"), ("Профессия", "сварщик", "Контактное лицо", "Ким Радмила (сестра)")],
     ["Цой Вилена Аркадьевна", "Ким Радмила"]),
    ([("성 명", "(한자)", "주민등록번호", "주 소"), ("편소이", "(片素伊)", "870314-2******", "전주시 덕진구 백제대로 567")], ["편소이", "片素伊"]),
    ([("구분", "1조", "2조", "3조"), ("조장", "편소이", "제갈윤", "뇌만근"), ("조원", "남궁솔", "독고준", "선우결")],
     ["편소이", "제갈윤", "뇌만근", "남궁솔", "독고준", "선우결"]),
])
def test_names_beside_a_label_or_on_a_roster(rows, names):
    assert found(cells(*rows)) == names


@pytest.mark.parametrize("rows", [
    (("Name", "Blue Widget", "Type", "Bracket"), ("Size", "40 mm", "Stock", "12")),
    (("Contact", "Customer Services", "Phone", "0800 000 000"), ("Office", "Main Reception", "Hours", "9 to 5")),
    (("담당자", "인사팀", "연락처", "내선 100"), ("장소", "대회의실", "비고", "없음")),
    (("오전", "회의실", "강의실", "실습실"), ("오후", "보고서", "발표회", "간담회")),
    (("担当者", "総務部", "電話", "内線100"), ("日勤", "清掃", "点検", "受付")),
    (("Name", "Not applicable", "Address", "See above"), ("Signature", "Form", "Date", "Below")),
])
def test_forms_that_name_no_person(rows):
    assert found(cells(*rows)) == []


@pytest.mark.parametrize("text, names", [
    ("Name Thandiwe Mokoena Date of birth 14 March 1987\nNext of kin Bjarne Skúlason (husband)", ["Thandiwe Mokoena", "Bjarne Skúlason"]),
    ("Name\nThandiwe Mokoena\nDate of\nbirth\n14 March 1987\nAddress\n8 Kelso Gardens", ["Thandiwe Mokoena"]),
    ("성\n명\n뇌만근\n생년월일\n1987.03.14\n직업\n용접공", ["뇌만근"]),
    ("성명 뇌만근 생년월일 1987.03.14", ["뇌만근"]),
    ("氏名 勅使河原 蒼 生年月日 1987年3月14日", ["勅使河原 蒼"]),
    ("Контактное лицо Ким Радмила (сестра)", ["Ким Радмила"]),
    ("성 명 (한자)\n주민등록번호\n주 소\n편소이 (片素伊)\n870314-2******\n전주시 덕진구", ["편소이", "片素伊"]),
    ("| 성명 | 뇌만근 | 생년월일 | 1987.03.14 |\n|---|---|---|---|\n| 직업 | 용접공 | 비상연락처 | 남궁솔 (배우자) |", ["뇌만근", "남궁솔"]),
    ("氏名\t勅使河原 蒼\t生年月日\t1987年3月14日", ["勅使河原 蒼"]),
    ("| 구분 | 1조 | 2조 |\n|---|---|---|\n| 조장 | 편소이 | 제갈윤 |\n| 조원 | 남궁솔 | 독고준 |", ["편소이", "제갈윤", "남궁솔", "독고준"]),
    ("|  | Mon | Tue | Wed |\n|---|---|---|---|\n| Early | Thandiwe | Bjarne | Xiadani |", ["Thandiwe", "Bjarne", "Xiadani"]),
    ("구분 1조 2조 3조\n조장 편소이 제갈윤 뇌만근", ["편소이", "제갈윤", "뇌만근"]),
    ("Monday Tuesday Wednesday\nEarly Thandiwe Bjarne Xiadani\nLate Oona Thandiwe Bjarne", ["Thandiwe", "Bjarne", "Xiadani", "Oona", "Thandiwe", "Bjarne"]),
])
def test_pdf_text_with_broken_labels_or_whole_rows(text, names):
    assert found(text) == names


@pytest.mark.parametrize("text", [
    "성명 또는 주소 변경 시 알려 주십시오.",
    "환자 본인 주소 확인",
    "보호자 서명 날짜 기입",
    "담당자 확인 서명 (인)",
    "고객 만족 전화 1588-0000",
    "Name and Address of the tenant",
    "Contact Customer Services Phone 0800 000 000",
    "Patient Safety Team Date 4 May",
    "Member State Address (if any)",
    "Student Support Services (see page 4)",
    "Employee Handbook 2024",
    "Contact Details (optional)",
    "Passenger Terminal 2",
    "Doctor Who 2005",
    "Witness Statement (draft)",
    "Landlord Insurance 2024",
    "Partner Programme (Gold)",
    "Guardian Newspaper 12 May",
    "氏名 及び 住所 電話番号",
    "担当者 確認 印",
    "契約者 変更 連絡先",
    "患者 満足度 (調査)",
    "клиент Банка 2024",
    "Пациент Имя Дата рождения",
    "Tenant Improvement Allowance (2024)",
    "Beneficiary Designation Form 12",
    "Monday\nTuesday\nWednesday\n9:00\nMaths\nEnglish\nHistory\n10:00\nPilates\nZumba\nYoga\nLunch",
    "사번 10 Name 지그 14H",
    "Mon Tue Wed Thu Fri\nSoup Pasta Curry Fish Pizza\nOpen Open Closed Open Open",
])
def test_lines_that_start_like_a_form(text):
    assert found(text) == []


def test_a_long_sheet_is_read_quickly():
    rows = [("번호", "성명", "부서", "내선")] + [(str(i), "남궁솔", "" if i % 7 == 0 else "재무팀", str(4000 + i)) for i in range(1, 3001)]
    began = time.process_time()
    assert len(found(cells(*rows))) == 3000
    assert time.process_time() - began < 5
