"""Everything Korean writes straight onto a name, and verbs that look like a name with an ending."""
import pytest

from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")
ENDINGS = ("은 이 을 의 에게 에게서 한테 한테서 한테도 이랑 하고 께 께서 께서는 님께 씨가 씨한테 과 도 만 까지 까지는 부터 보다 처럼 이라고 이라는 이라며 "
           "으로 에게는 에게도 이가 이는 이도 이한테 네 측 군 양이 및 외 등 마저 조차 이며 이고 입니다 이에요 이야 인데 이다 이었다 이라면 이든지").split()


@pytest.mark.parametrize("name", ["김민준", "황보민", "신유승", "표서준"])
def test_a_name_survives_every_ending(name):
    lost = [e for e in ENDINGS if not any(s.start <= 5 and s.end >= 8 for s in ENGINE.detect(f"그날 밤 {name}{e} 말했다고 한다."))]
    assert lost == []


@pytest.mark.parametrize("stem", ["이용하", "유지하", "정지하", "공지하", "주장하", "조정하", "전달하", "문의하", "양호하", "원하"])
def test_verbs_are_not_names(stem):
    text = ". ".join(f"회사는 자료를 {stem}{e} 있다" for e in "고 며 면 지만 는 도록 자 니 나 기로 여".split())
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == []


@pytest.mark.parametrize("noun", ["이유", "조건", "장소", "장비", "차량", "임차인", "연구원", "주차장", "이태리", "우주선", "이재민", "기준율", "도서관", "전세금", "선풍기"])
def test_nouns_are_not_names(noun):
    text = ". ".join(f"우리는 {noun}{e} 말했다" for e in ("은", "을", "까지", "하고", "도", "만", "보다", "이라면", "처럼", "에게", "한테", "이랑"))
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == []


@pytest.mark.parametrize("word", "비빔밥 오곡밥 도라지 오미자 구기자 노가리 황태국 한정식 김치전 표고 송이 은행잎 옥수수 백일홍 우거지 강낭콩 고구마 석류 한라봉".split())
def test_food_and_plants_are_not_people(word):
    topic, object_ = ("은", "을") if (ord(word[-1]) - 0xAC00) % 28 else ("는", "를")
    for text in (f"고기, {word}, 버섯을 넣는다.", f"{word}{topic} 맛이 좋다.", f"재료: {word}", f"{word}{object_} 준비한다.", f"{word}{topic} 한국의 대표적인 음식이다."):
        assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == []


@pytest.mark.parametrize("text, name", [
    ("[14:40] 목격자 강성운 확보. 강성운 진술에 따르면 도주함.", "강성운"), ("남궁민수 보호자분 방문 예정", "남궁민수"), ("황보석한테 전달", "황보석"), ("정윤수 (gom_3776) 방문.", "gom_3776"),
])
def test_witnesses_double_surnames_and_bracketed_accounts(text, name):
    assert [s.text for s in ENGINE.detect(text)].count(name) == text.count(name)
