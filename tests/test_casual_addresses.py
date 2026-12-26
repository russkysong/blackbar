"""Addresses as people type them, without the city, the comma or the word for "street"."""
import pytest

from redactor.detection.casual_addresses import CasualAddressDetector
from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")


@pytest.mark.parametrize("text, address", [
    ("I live at 14 Acacia Close, Leeds LS6 2AB.", "14 Acacia Close, Leeds LS6 2AB"),
    ("send it to 27b Harrow Rd, W9 3XZ", "27b Harrow Rd, W9 3XZ"),
    ("Our house is 1208 Maple Hollow Dr, Boise, ID 83702.", "1208 Maple Hollow Dr, Boise, ID 83702"),
    ("she moved to Apt 5C, 330 West 58th Street, New York, NY 10019", "Apt 5C, 330 West 58th Street, New York, NY 10019"),
    ("PO Box 4417, Station A, Toronto ON M5W 5J1", "PO Box 4417, Station A, Toronto ON M5W 5J1"),
    ("The Old Bakery, Church Lane, Little Wittenham OX14 4RA", "The Old Bakery, Church Lane, Little Wittenham OX14 4RA"),
    ("He's at 9/112 Beaumont Street, Hamilton NSW 2303", "9/112 Beaumont Street, Hamilton NSW 2303"),
    ("deliver to Flat 2, 81 Dunbar Terrace", "Flat 2, 81 Dunbar Terrace"),
    ("우리집은 마포구 연남로 23길 14 301호야", "마포구 연남로 23길 14 301호"),
    ("주소는 부산 해운대구 우동 1408번지 오션빌 702호", "부산 해운대구 우동 1408번지 오션빌 702호"),
    ("분당구 정자일로 95, 210동 1504호로 보내주세요", "분당구 정자일로 95, 210동 1504호"),
    ("성수동2가 277-17 3층으로 와", "성수동2가 277-17 3층"),
    ("래미안아파트 103동 1201호 앞에 두세요", "래미안아파트 103동 1201호"),
    ("경기도 화성시 봉담읍 와우리 32-5", "경기도 화성시 봉담읍 와우리 32-5"),
    ("전북 익산시 무왕로 895", "전북 익산시 무왕로 895"),
    ("世田谷区北沢2-14-7 メゾン北沢203に住んでいます", "世田谷区北沢2-14-7 メゾン北沢203"),
    ("住所は大阪市中央区難波5-1-60です", "大阪市中央区難波5-1-60"),
    ("京都市左京区下鴨泉川町59へ送って", "京都市左京区下鴨泉川町59"),
    ("〒980-0811 仙台市青葉区一番町3-7-1", "〒980-0811 仙台市青葉区一番町3-7-1"),
    ("港区芝公園4-2-8 1205号室", "港区芝公園4-2-8 1205号室"),
    ("Живу на Ленина 45, кв. 12", "Ленина 45, кв. 12"),
    ("Адрес: г. Казань, ул. Баумана, 17, кв. 3", "г. Казань, ул. Баумана, 17, кв. 3"),
    ("приезжайте на улицу Гагарина, дом 8, квартира 41", "улицу Гагарина, дом 8, квартира 41"),
    ("Москва, Тверская 12 стр. 2, офис 305", "Москва, Тверская 12 стр. 2, офис 305"),
    ("пр-т Мира, д. 101, корп. 2, подъезд 4", "пр-т Мира, д. 101, корп. 2, подъезд 4"),
    ("Невский пр., 88-14", "Невский пр., 88-14"),
])
def test_the_whole_address_is_marked(text, address):
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    at = text.index(address)
    assert "".join(c for i, c in enumerate(address) if c.isalnum() and at + i not in covered) == ""


@pytest.mark.parametrize("text", [
    "Приложение 3, стр. 5. Таблица 2, стр. 14. Договор 45, стр. 3. Глава 7 стр. 12. Площадь 45 кв. м. Москва 2024, стр. 5. Том 2, к. 3.",
    "이동 3-2 층. 활동 12-3. 화면 10-2번. 회의실 3층 302호. 2024년 1동. 관리 102호. 지하철 2호선. 타워 3호기. 아파트 3동 주민. 제3조 2호. 별지 제3호.",
    "港区の人口は26 です。中央区町内会10 年。新宿区通3 件。港区条例12-3 号。",
    "5a Main Point. 1/2 Cup Sugar Hill. the 5th Avenue shops. 3rd Place 2nd Row",
])
def test_pages_floors_and_figures_are_not_addresses(text):
    assert [s.text for s in CasualAddressDetector().detect(text)] == []
