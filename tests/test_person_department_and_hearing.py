"""Department recipients and hearing headings must not become person seeds."""
from types import SimpleNamespace

import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector
from redactor.detection.patterns import PatternDetector
from redactor.models import Category, Source, TextSpan


@pytest.mark.parametrize('cue', ['Attn: ', 'Attention: ', 'Attn '])
@pytest.mark.parametrize('department', ['Legal Department', 'Finance Department', 'Human Resources Department'])
def test_department_recipient_is_not_a_person(cue, department):
    spans = HybridDetector([PatternDetector()]).detect(cue + department + '\nFax: [*]')
    assert not [s for s in spans if s.category is Category.PERSON]


@pytest.mark.parametrize('text', [
    'Attn: Legal Department\nContact: Helena Vossberg',
    'Attn: Legal Department Helena Vossberg',
    'Name: Julian Department',
])
def test_department_label_does_not_hide_an_actual_person(text):
    spans = HybridDetector([PatternDetector()]).detect(text)
    name = 'Julian Department' if 'Julian Department' in text else 'Helena Vossberg'
    assert any(name in s.text for s in spans if s.category is Category.PERSON)


def test_department_word_in_a_company_name_stays_an_organization():
    text = 'Legal Department LLC entered into this agreement.'
    spans = HybridDetector([PatternDetector()]).detect(text)
    assert any(s.text == 'Legal Department LLC' and s.category is Category.ORG for s in spans)


@pytest.mark.parametrize('heading', ['인사청문회 개요', '인사청문 특별위원회 명단'])
def test_hearing_heading_after_candidate_is_not_a_person(heading):
    text = '후보자 ' + heading + '\n성명: 김민준'
    spans = HybridDetector([KoreanDetector()]).detect(text)
    assert [s.text for s in spans if s.category is Category.PERSON] == ['김민준']


@pytest.mark.parametrize('surface', ['인사청문회 김도한', '인사청문 특별위원회 마리아'])
def test_hearing_words_with_an_unknown_person_remain_reviewable(surface):
    text = '후보자 ' + surface
    a = text.index(surface)
    seed = TextSpan(start=a, end=len(text), text=surface, category=Category.PERSON, sources=[Source.NER])
    detector = SimpleNamespace(name='ner', detect=lambda _: [seed])
    assert any(s.text == surface and s.category is Category.PERSON
               for s in HybridDetector([detector]).detect(text))


@pytest.mark.parametrize('surface', ['인사청문', '특별위원회'])
def test_explicit_name_field_preserves_hearing_word_homonym(surface):
    text = '성명: ' + surface
    seed = TextSpan(start=4, end=len(text), text=surface, category=Category.PERSON, sources=[Source.NER])
    detector = SimpleNamespace(name='ner', detect=lambda _: [seed])
    assert any(s.text == surface and s.category is Category.PERSON
               for s in HybridDetector([detector]).detect(text))


@pytest.mark.parametrize('source', [Source.WATCHLIST, Source.SEARCH, Source.MANUAL])
@pytest.mark.parametrize('surface', ['Legal Department', '인사청문회 개요'])
def test_explicit_department_and_hearing_selection_is_preserved(source, surface):
    seed = TextSpan(start=0, end=len(surface), text=surface, category=Category.PERSON, sources=[source])
    detector = SimpleNamespace(name='explicit', detect=lambda _: [seed])
    assert any(s.start == 0 and s.end == len(surface) and s.category is Category.PERSON
               for s in HybridDetector([detector]).detect(surface))
