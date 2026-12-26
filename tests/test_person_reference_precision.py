from types import SimpleNamespace

import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector
from redactor.models import Category, Source, TextSpan


@pytest.mark.parametrize('text,people', [
    ('당사자 모두를 말한다. 당사자 또는 그 임직원을 말한다.', []),
    ('당사자 자체에서 발생한다. 전술한 주체의 기타 대표자와 협의한다.', []),
    ('그 조력자에게 교부한다.', []),
    ('한글본와 영문본 사이에 차이가 있다.', []),
    ('후보자 인사청문회 개요\n후보자 프로필', []),
    ('후보자\n인사청문 특별위원회 명단', []),
    ('후보자 인사청 문과 관련된 자료', []),
    ('증인 또는 참고인 으로부터 진술을 듣는다.', []),
])
def test_pure_generic_references_are_filtered_but_unknown_mixed_spans_remain_reviewable(text, people):
    assert [s.text for s in HybridDetector([KoreanDetector()]).detect(text)
            if s.category is Category.PERSON] == people


@pytest.mark.parametrize('surface', ['임원들', '고객이', '고객', '조항들'])
def test_typed_generic_person_reference_is_filtered_before_propagation(surface):
    text = f'{surface}을 명시한다. {surface}을 다시 명시한다.'
    seed = TextSpan(start=0, end=len(surface), text=surface,
                    category=Category.PERSON, sources=[Source.NER])
    detector = SimpleNamespace(name='ner', detect=lambda _: [seed])
    assert HybridDetector([detector]).detect(text) == []


@pytest.mark.parametrize('name', ['임원', '고객', '주체', '기타'])
def test_explicit_name_field_preserves_a_generic_word_homonym_and_its_repetition(name):
    text = f'성명: {name}. {name}에게 전달한다.'
    starts = [text.index(name), text.rindex(name)]
    seeds = [TextSpan(start=a, end=a+len(name), text=name,
                      category=Category.PERSON, sources=[Source.NER]) for a in starts]
    detector = SimpleNamespace(name='ner', detect=lambda _: seeds)
    people = [s.text for s in HybridDetector([KoreanDetector(), detector]).detect(text)
              if s.category is Category.PERSON]
    assert people == [name, name]


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('latin', ['Gita Gi', 'gita gi'])
def test_bilingual_person_homonym_keeps_name_and_romanization(reverse, latin):
    text = f'{latin} (기타)는 서명하였다.' if reverse else f'기타 ({latin})는 서명하였다.'
    people = {s.text for s in HybridDetector([KoreanDetector()]).detect(text)
              if s.category is Category.PERSON}
    assert {'기타', latin} <= people


@pytest.mark.parametrize('text', ['임원(林遠)이 서명하였다.', '임원(\r\n林遠)', '임원(林遠\r\n)'])
def test_hanja_person_homonym_remains_sensitive(text):
    a = text.index('林遠')
    seeds = [TextSpan(start=a, end=b, text=text[a:b], category=Category.PERSON,
                      sources=[Source.NER]) for a, b in [(0, 2), (a, a+2)]]
    detector = SimpleNamespace(name='ner', detect=lambda _: seeds)
    people = {s.text for s in HybridDetector([KoreanDetector(), detector]).detect(text)
              if s.category is Category.PERSON}
    assert {'임원', '林遠'} <= people


def test_numbered_name_column_preserves_a_personal_homonym():
    text = '성명\n1\n임원\n감사팀'
    a = text.index('임원')
    seed = TextSpan(start=a, end=a+2, text='임원', category=Category.PERSON, sources=[Source.NER])
    detector = SimpleNamespace(name='ner', detect=lambda _: [seed])
    assert any(s.text == '임원' for s in HybridDetector([detector]).detect(text))


@pytest.mark.parametrize('text', ['Name: 임원', 'Full Name: 임원', 'Contact: 임원', '임원 대표', '임원 이사'])
def test_existing_english_fields_and_korean_titles_preserve_personal_homonyms(text):
    a = text.index('임원')
    seed = TextSpan(start=a, end=a+2, text='임원', category=Category.PERSON, sources=[Source.NER])
    detector = SimpleNamespace(name='ner', detect=lambda _: [seed])
    assert any(s.text == '임원' and s.category is Category.PERSON
               for s in HybridDetector([detector]).detect(text))


@pytest.mark.parametrize('label', ['성명', 'Name'])
@pytest.mark.parametrize('gap', ['\r\n', '\n\n'])
def test_name_field_evidence_keeps_its_existing_non_page_break_whitespace(label, gap):
    text = f'{label}:{gap}임원'
    a = text.index('임원')
    seed = TextSpan(start=a, end=a+2, text='임원', category=Category.PERSON, sources=[Source.NER])
    detector = SimpleNamespace(name='ner', detect=lambda _: [seed])
    assert any(s.text == '임원' for s in HybridDetector([detector]).detect(text))


def test_name_field_on_another_page_does_not_promote_a_generic_reference():
    text = '성명:\f임원'
    a = text.index('임원')
    seed = TextSpan(start=a, end=a+2, text='임원', category=Category.PERSON, sources=[Source.NER])
    detector = SimpleNamespace(name='ner', detect=lambda _: [seed])
    assert HybridDetector([detector]).detect(text) == []


@pytest.mark.parametrize('text', [
    'Gita Gi (\r\n기타)', 'Gita Gi\r\n(기타)', '기타 (\r\nGita Gi)',
    '기타 (Gita\r\nGi)', 'Gita\r\nGi (기타)',
])
def test_bilingual_person_evidence_keeps_existing_line_wraps(text):
    people = {s.text for s in HybridDetector([KoreanDetector()]).detect(text)
              if s.category is Category.PERSON}
    assert '기타' in people
    assert any(''.join(p.split()) == 'GitaGi' for p in people)


@pytest.mark.parametrize('name', ['알렉산더', '엘리엇', '마리아', '존 스미스'])
def test_generic_role_inside_a_model_span_does_not_discard_a_possible_actual_name(name):
    surface = f'고객 {name}'
    text = f'{surface}와 협의한다.'
    seed = TextSpan(start=0, end=len(surface), text=surface,
                    category=Category.PERSON, sources=[Source.NER])
    detector = SimpleNamespace(name='ner', detect=lambda _: [seed])
    assert any(name in s.text and s.category is Category.PERSON
               for s in HybridDetector([KoreanDetector(), detector]).detect(text))


@pytest.mark.parametrize('source', [Source.WATCHLIST, Source.SEARCH, Source.MANUAL])
def test_user_selected_generic_word_is_never_discarded(source):
    text = '고객의 명단'
    seed = TextSpan(start=0, end=2, text='고객', category=Category.PERSON, sources=[source])
    detector = SimpleNamespace(name='explicit', detect=lambda _: [seed])
    assert any(s.start == 0 and s.end == 2 and s.category is Category.PERSON
               for s in HybridDetector([detector]).detect(text))
