import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector
from redactor.detection.patterns import PatternDetector, _shrink_person
from redactor.models import Category


@pytest.mark.parametrize('field', ['Facsimile', 'Fax', 'Phone', 'Telephone', 'Email', 'E-Mail'])
def test_contact_field_is_not_part_of_a_wrapped_person_name(field):
    text = f'Attention: Julian Vossberg\n{field}: [*]'
    spans = HybridDetector([PatternDetector()]).detect(text)
    assert [(s.text, s.category) for s in spans if s.category is Category.PERSON] == [
        ('Julian Vossberg', Category.PERSON)]


def test_blank_attention_field_does_not_capture_the_next_contact_label():
    text = 'Attn:  \nFax:  \nE-Mail:  \nAttn: \nFax: \nE-Mail:'
    assert not [s for s in HybridDetector([PatternDetector()]).detect(text)
                if s.category is Category.PERSON]


def test_another_model_cannot_reintroduce_a_pure_contact_label_as_a_person():
    from types import SimpleNamespace
    from redactor.models import Source, TextSpan

    text = 'Attn:\nFax:'
    span = TextSpan(start=6, end=9, text='Fax', category=Category.PERSON, sources=[Source.NER])
    model = SimpleNamespace(name='ner', detect=lambda _: [span])
    assert HybridDetector([model]).detect(text) == []


def test_surname_that_resembles_a_contact_label_is_kept_without_a_field_delimiter():
    text = 'Julian\nFacsimile'
    start, end = _shrink_person(text, 0, len(text))
    assert text[start:end] == text


@pytest.mark.parametrize('hangul,latin', [
    ('규정', 'stipulation'), ('판정', 'award'), ('명령', 'injunction'), ('면허', 'permit'),
    ('현재 상태 보고', 'Current Report'), ('회사', "Company's Annual Report"),
    ('회사 분기 보고서', "Company's Quarterly Report"),
])
def test_bilingual_legal_glosses_are_not_people(hangul, latin):
    text = f'{hangul}({latin})을 적용한다. {hangul}을 따른다.'
    assert not [s for s in HybridDetector([KoreanDetector()]).detect(text)
                if s.category is Category.PERSON]


def test_legal_noun_homonym_with_a_different_personal_romanization_remains_a_person():
    text = '명령 (Myeong Ryeong)은 서명하였다.'
    people = {s.text for s in HybridDetector([KoreanDetector()]).detect(text)
              if s.category is Category.PERSON}
    assert {'명령', 'Myeong Ryeong'} <= people


def test_explicit_name_field_is_not_overruled_by_a_translation_pair():
    text = '성명: 명령 (Injunction)'
    people = {s.text for s in HybridDetector([KoreanDetector()]).detect(text)
              if s.category is Category.PERSON}
    assert {'명령', 'Injunction'} <= people
