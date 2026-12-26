"""Firms, clinics and schools without a legal form, and the ordinary words that end the same way."""
import pytest

from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")


@pytest.mark.parametrize("text, name", [
    ("She works at Harlow & Finch Solicitors in Leeds.", "Harlow & Finch Solicitors"),
    ("I was referred by Brackenridge Dental Practice.", "Brackenridge Dental Practice"),
    ("He joined Quillfeather Studios last May.", "Quillfeather Studios"),
    ("invoice from Tamsin's Bakery", "Tamsin's Bakery"),
    ("My son attends St Oswin's Primary School.", "St Oswin's Primary School"),
    ("the merger with Veldmark Holdings plc", "Veldmark Holdings plc"),
    ("We hired Ostrander Plumbing to fix it.", "Ostrander Plumbing"),
    ("treated at Wexcombe General Hospital", "Wexcombe General Hospital"),
    ("저는 (주)도담소프트에서 일해요", "(주)도담소프트"),
    ("㈜한빛나래와 계약했다", "㈜한빛나래"),
    ("늘푸른치과에서 치료받았다", "늘푸른치과"),
    ("다솜어린이집에 다녀요", "다솜어린이집"),
    ("해오름초등학교 3학년", "해오름초등학교"),
    ("법무법인 가람누리가 맡았다", "법무법인 가람누리"),
    ("새솔유통 사장이 전화했다", "새솔유통"),
    ("미르테크놀로지에 입사했다", "미르테크놀로지"),
    ("온누리교회 앞에서 만나자", "온누리교회"),
    ("한결세무회계사무소에 맡겼어", "한결세무회계사무소"),
    ("若葉こども園に通っています", "若葉こども園"),
    ("ひまわり歯科で治療した", "ひまわり歯科"),
    ("(株)みなと電機に勤めている", "(株)みなと電機"),
    ("㈱東雲製作所の社員", "㈱東雲製作所"),
    ("桜台小学校の児童", "桜台小学校"),
    ("青葉法律事務所に相談した", "青葉法律事務所"),
    ("カワセミ運輸の運転手", "カワセミ運輸"),
    ("聖和病院に入院した", "聖和病院"),
    ("работаю в ООО «Ромашка Плюс»", "Ромашка Плюс"),
    ("договор с ИП Кравцов А. В.", "Кравцов А. В."),
    ("лечился в клинике «Здоровый Мир»", "Здоровый Мир"),
    ("учится в школе № 1287", "школе № 1287"),
    ("агентство «Северный Ветер» прислало счёт", "Северный Ветер"),
    ("устроился в ЗАО Техносфера", "ЗАО Техносфера"),
    ("звонили из автосервиса «Гараж 77»", "Гараж 77"),
])
def test_found(text, name):
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    at = text.index(name)
    assert "".join(c for i, c in enumerate(name) if c.isalnum() and at + i not in covered) == ""


@pytest.mark.parametrize("text", [
    "근처 치과에 갔다. 종합병원과 대학병원. 동네 약국에서 샀다. 자동차산업과 반도체산업. 국내건설 경기. 우리병원 말고 다른병원. 영어학원에 다닌다. 고등학교 졸업. 여자중학교. 한식당. 신재생에너지 정책. 인공지능솔루션. 스마트팜기술개발. 수도권부동산 시장.",
    "온라인유통 채널. 신약개발 계획. 웹디자인 업무. 자연식품 매장. 전통식품. 건강식품을 샀다. 가전제품. 대기업건설. 친환경에너지. 모바일디자인. 재개발 구역. 연구개발 비용. 사업기획. 도시계획시스템. 폐기물처리시스템을 갖춘다. 결제시스템. 청소년상담",
    "近所の病院に行った。総合病院。市立小学校。番組を見る。仕組みを作る。取組状況。二人組。3年2組。公立高校。農産物直売所。労働組合。水産加工。地元商店街。大学病院で検査。伝統食堂",
    "в нашей школе. в центре города. магазин открыт. сеть «Интернет». нажмите «Далее». программа «Время». дом № 7",
    "Our General Hospital rules. Continuous Construction. In Church we sing. Modern Logistics needs. ",
])
def test_left_alone(text):
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "org"] == []
