"""Exported data that labels its own values, and files that only look like it."""
import pytest

from redactor.detection.engine import build_engine
from redactor.detection.exported_data import ExportedDataDetector

ENGINE = build_engine("deterministic")


@pytest.mark.parametrize("text, values", [
    ("Name\tRoom\tNOK\tPhone\nO. Marchbanks\t14\tPersephone\t07700 900461\nThandiwe Mokoena\t15\tSipho\t07700 900462",
     ["O. Marchbanks", "Persephone", "07700 900461", "Thandiwe Mokoena", "Sipho", "07700 900462"]),
    ("{\"name\": \"Siobhan Kearney\", \"dob\": \"1984-02-07\", \"phone\": \"07700900461\", \"addr\": {\"line1\": \"14 Fenwick Close\", \"postcode\": \"YO24 3BD\"}}",
     ["Siobhan Kearney", "1984-02-07", "07700900461", "14 Fenwick Close", "YO24 3BD"]),
    ("last,first,dob,email\nKearney,Siobhan,07/02/1984,s.k@example.org\nAchebe,Desmond,01/03/1979,d.a@example.org",
     ["Kearney,Siobhan", "07/02/1984", "s.k@example.org", "Achebe,Desmond", "01/03/1979", "d.a@example.org"]),
    ("<patient><surname>Orwell</surname><forename>Tamsin</forename><nhs>9434765919</nhs></patient>",
     ["Orwell", "Tamsin", "9434765919"]),
    ("2024-05-01 14:02:11 INFO user=tamsin.orwell ip=203.0.113.42 action=login uid=48820193",
     ["tamsin.orwell", "203.0.113.42", "48820193"]),
    ("INSERT INTO users VALUES (17,'Desmond Achebe','d.achebe@example.org','07700900461');",
     ["Desmond Achebe", "d.achebe@example.org", "07700900461"]),
    ("이름,연락처,주소\n편가온,010-9988-1234,서울 마포구 월드컵북로 21\n산창환,010-2233-4455,대구 수성구 동대구로 95",
     ["편가온", "010-9988-1234", "서울 마포구 월드컵북로 21", "산창환", "010-2233-4455", "대구 수성구 동대구로 95"]),
    ("{\"성명\":\"편가온\",\"생년월일\":\"870304\",\"연락처\":\"01099881234\",\"계좌\":\"110-234-567890\"}",
     ["편가온", "870304", "01099881234", "110-234-567890"]),
    ("성명 | 도하람\n연락처 | 010-9988-1234\n비상연락 | 산미령(모) 010-2233-4455",
     ["도하람", "010-9988-1234", "산미령", "010-2233-4455"]),
    ("氏名,フリガナ,電話\n東雲澄江,シノノメスミエ,090-1234-5678\n蛭子井凪,ヒルコイナギ,080-1234-5678",
     ["東雲澄江", "シノノメスミエ", "090-1234-5678", "蛭子井凪", "ヒルコイナギ", "080-1234-5678"]),
    ("{\"氏名\":\"東雲 澄江\",\"住所\":\"京都市左京区吉田本町36-1\",\"生年月日\":\"1990/11/03\"}",
     ["東雲 澄江", "京都市左京区吉田本町36-1", "1990/11/03"]),
    ("ФИО;Телефон;Адрес\nЖурба Лада Мироновна;89207441833;Тула, ул. Мира, 12-45\nТкач Мирон;89201112233;Тула, пр. Ленина, 7",
     ["Журба Лада Мироновна", "89207441833", "Тула, ул. Мира, 12-45", "Ткач Мирон", "89201112233", "Тула, пр. Ленина, 7"]),
    ("{\"fio\":\"Дзюба Глеб Романович\",\"birth\":\"04.03.1987\",\"snils\":\"112-233-445 95\"}",
     ["Дзюба Глеб Романович", "04.03.1987", "112-233-445 95"]),
    ("BEGIN:VCARD\nN:Tallis;Imogen;;Dr;\nFN:Dr Imogen Tallis\nTEL;TYPE=cell:+447700900461\nADR:;;22 Harcourt Road;Leeds;;LS6 2AB\nBDAY:19840207\nEND:VCARD",
     ["Tallis;Imogen", "Imogen Tallis", "+447700900461", "22 Harcourt Road", "LS6 2AB", "19840207"]),
])
def test_every_labelled_value_is_marked(text, values):
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    assert [v for v in values if any(c.isalnum() and text.index(v) + i not in covered for i, c in enumerate(v))] == []


def test_a_quoted_cell_keeps_its_commas():
    text = 'name,address,phone\n"Kearney, Siobhan","14 Fenwick Close, York",07700900461\n'
    assert [s.text for s in ExportedDataDetector().detect(text)] == ["Kearney, Siobhan", "14 Fenwick Close, York", "07700900461"]


@pytest.mark.parametrize("text", [
    '{"name": "react-dom", "version": "18.2.0", "private": true}', '{"name": "Visual Studio Code", "main": "index.js"}', "user=root password= host=localhost",
    '{"first": 10, "last": 20}', "name,type,default\nport,int,8080\nhost,str,localhost", "<name>My Project</name><url>/</url>", '{"phone": "string", "address": "string", "dob": "date"}',
    "| Option | Address |\n| port | none |", "GET /users?name=value&first=1", '{"type": "Person", "first": "yes"}', "이름,유형,기본값\n포트,정수,8080", "address=0x1234 user=postgres",
    "First, last, and always", "Phone, email, or visit us", '"name": "Hello World"', "uid=0(root) gid=0(root)", "<title>First Name</title>",
])
def test_files_that_name_no_one(text):
    assert [s.text for s in ExportedDataDetector().detect(text)] == []
