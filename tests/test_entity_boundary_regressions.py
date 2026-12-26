"""Entity cleanup must preserve names and exclude neighboring field labels."""
from types import SimpleNamespace

import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector, trim_korean_entity
from redactor.detection.patterns import _shrink_org
from redactor.models import Category, Source, TextSpan


@pytest.mark.parametrize("name", ["서다은", "최가을", "권주의", "김다이"])
@pytest.mark.parametrize("particle", ["", "은", "의", "에게"])
def test_particle_cleanup_preserves_complete_three_syllable_names(name, particle):
    text = f"담당자: {name}{particle}\n서명란"
    start = text.index(name)
    end = start + len(name + particle)
    for _ in range(3):
        start, end = trim_korean_entity(text, start, end, Category.PERSON)
        assert text[start:end] == name


def test_two_syllable_bare_name_is_preserved():
    text = "성명: 고은"
    start, end = trim_korean_entity(text, 4, len(text), Category.PERSON)
    assert text[start:end] == "고은"


def test_engine_does_not_trim_a_confirmed_name_again():
    text = "서다은은 서명했다. 담당자: 서다은"

    class Detector:
        name = "synthetic-confirmed-name"

        def detect(self, source):
            return [TextSpan(start=0, end=3, text=source[:3], category=Category.PERSON,
                             confidence=.9, sources=[Source.NER])]

    spans = HybridDetector([Detector()]).detect(text)
    assert spans and all(s.text == "서다은" for s in spans)
    assert len(spans) == 2


@pytest.mark.parametrize("surface", ["신탁금", "정부가", "김", "Bob"])
def test_short_non_name_seeds_do_not_gain_propagation(surface):
    from redactor.detection.engine import propagate

    text = f"{surface} 이후 {surface}"
    seed = TextSpan(start=0, end=len(surface), text=surface, category=Category.PERSON,
                    confidence=.9, sources=[Source.NER])
    assert propagate(text, [seed]) == []


@pytest.mark.parametrize("label", ["배송지", "수령지", "발송지", "보관소"])
def test_address_field_label_is_not_a_chat_speaker(label):
    text = f"{label}: 서울특별시 강남구 테헤란로 85\n성명: 배송지"
    people = [s for s in KoreanDetector().detect(text) if s.category is Category.PERSON]
    assert not any(s.start == 0 for s in people)
    # A label-shaped personal name after an explicit name field is still content.
    assert any(s.text == "배송지" and s.start == text.rindex("배송지") for s in people)


@pytest.mark.parametrize("label", ["Notice address", "Delivery address", "Records address", "주소"])
def test_org_span_drops_next_address_field_even_if_model_stopped_mid_label(label):
    text = f"Zelmora Trading LLC\n{label}: a separate address"
    start, end = _shrink_org(text, 0, text.index(":") - len("address") if "address" in label else text.index(":"))
    assert text[start:end] == "Zelmora Trading LLC"


def test_wrapped_org_name_without_field_label_stays_intact():
    text = "Maritime Logistics Corporation\nHoldings"
    start, end = _shrink_org(text, 0, len(text))
    assert text[start:end] == text


@pytest.mark.parametrize("kind", ["english", "korean"])
@pytest.mark.parametrize("particle", ["", "는"])
def test_ner_uses_org_trimming_for_mixed_script_company(kind, particle):
    from redactor.detection.ner import NerDetector
    from redactor.detection.korean_ner import KoreanNerDetector

    text = "LG전자" + particle

    class Entity:
        start_char = 0
        end_char = len(text)
        label_ = "ORG"

        def __iter__(self):
            return iter([SimpleNamespace(pos_="PROPN", tag_="NNP")])

    detector_type = NerDetector if kind == "english" else KoreanNerDetector
    detector = detector_type.__new__(detector_type)
    detector.nlp = lambda source: SimpleNamespace(ents=[Entity()])
    spans = detector.detect(text)
    assert len(spans) == 1
    assert spans[0].category is Category.ORG
    assert spans[0].text == "LG전자"


@pytest.mark.parametrize("surface, expected", [
    ("Northwind Institute의 졸업생", "Northwind Institute"),
    ("LG이노텍에서 근무한다", "LG이노텍"),
    ("LG아이가 주식회사", "LG아이가 주식회사"),
    ("Northwind Institute의 졸업생협회", "Northwind Institute의 졸업생협회"),
])
def test_mixed_org_cleanup_requires_prose_evidence_before_cutting_body(surface, expected):
    start, end = trim_korean_entity(surface, 0, len(surface), Category.ORG)
    assert surface[start:end] == expected
