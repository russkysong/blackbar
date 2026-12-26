"""Repair the known hearing noun split without classifying unknown names away."""
from types import SimpleNamespace

import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector
from redactor.models import Category, Source, TextSpan


@pytest.mark.parametrize('gap', [' ', '\t'])
def test_split_hearing_noun_with_related_phrase_is_not_a_person(gap):
    text = f'후보자 인사청{gap}문과 관련된 자료\n성명: 문지훈'
    assert [s.text for s in HybridDetector([KoreanDetector()]).detect(text)
            if s.category is Category.PERSON] == ['문지훈']


@pytest.mark.parametrize('surface', ['인사청 문지훈', '인사청 문과'])
def test_unknown_name_and_ambiguous_hearing_prefix_remain_reviewable(surface):
    text = '후보자 ' + surface
    a = text.index(surface)
    seed = TextSpan(start=a,end=len(text),text=surface,category=Category.PERSON,sources=[Source.NER])
    detector = SimpleNamespace(name='ner',detect=lambda _: [seed])
    assert any(s.text==surface and s.category is Category.PERSON
               for s in HybridDetector([detector]).detect(text))


@pytest.mark.parametrize('source', [Source.WATCHLIST, Source.SEARCH, Source.MANUAL])
def test_explicit_split_phrase_selection_is_preserved(source):
    surface = '인사청 문과 관련된'
    seed = TextSpan(start=0,end=len(surface),text=surface,category=Category.PERSON,sources=[source])
    detector = SimpleNamespace(name='explicit',detect=lambda _: [seed])
    assert any(s.text==surface and s.category is Category.PERSON
               for s in HybridDetector([detector]).detect(surface))


@pytest.mark.parametrize('surface,want', [
    ('김 은', '김 은'),
    ('김 민준은', '김 민준'),
    ('김 민준과', '김 민준'),
    ('김 은에게', '김 은'),
    ('김 준에게', '김 준'),
])
def test_particle_trimming_preserves_a_complete_spaced_given_name(surface,want):
    text = '성명: ' + surface
    seed = TextSpan(start=4,end=len(text),text=surface,category=Category.PERSON,sources=[Source.NER])
    detector = SimpleNamespace(name='ner',detect=lambda _: [seed])
    assert [s.text for s in HybridDetector([detector]).detect(text)
            if s.category is Category.PERSON] == [want]
