"""Defined-term policy must survive propagation without losing real party names."""
from types import SimpleNamespace
import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.patterns import PatternDetector
from redactor.detection.structure import StructureDetector, collect_defined_term_labels
from redactor.models import Category, Source, TextSpan


def test_oversized_company_seed_does_not_spread_into_defined_product_occurrences():
    text = ('"Velnora" means Velnora Inc. '
            'Velnora Audio is named separately here. '
            '"Velnora Audio Store" means a storefront. '
            'Velnora Audio Store streams recordings.')
    start = text.index('Velnora Audio is')
    seed = TextSpan(start=start, end=start+13, text='Velnora Audio',
                    category=Category.ORG, sources=[Source.NER], confidence=.9)
    model = SimpleNamespace(name='ner', detect=lambda _: [seed])
    spans = HybridDetector([PatternDetector(), StructureDetector(), model]).detect(text)
    product = text.rindex('Velnora Audio Store')
    assert any(s.start == product and s.end == product+7 and s.category is Category.ORG for s in spans)
    assert not any(s.start == product and s.end > product+7 for s in spans)
    assert any(s.start == start and s.text == 'Velnora Audio' for s in spans)


def test_verified_company_alias_propagation_survives_defined_term_policy():
    text = '"Velnora" means Velnora Inc. Velnora pays. VELNORA confirms.'
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    assert [s.text for s in spans if s.text.casefold() == 'velnora'] == ['Velnora', 'Velnora', 'VELNORA']


def test_korean_quoted_legal_definitions_are_non_party_labels():
    text = '“정부기관”이라 함은 관할 기관을 의미한다. “면책 의무자”라 함은 책임 당사자를 말한다.'
    assert {'정부기관', '면책 의무자'} <= collect_defined_term_labels(text)


def test_defined_korean_role_is_not_a_person_at_its_other_occurrences():
    text = '정부기관에 신고한다. “정부기관”이라 함은 관할 기관을 의미한다. 정부기관에 납부한다.'
    start = text.index('정부기관')
    seed = TextSpan(start=start, end=start+4, text='정부기관',category=Category.PERSON,sources=[Source.NER],confidence=.9)
    model = SimpleNamespace(name='ner',detect=lambda _:[seed])
    assert HybridDetector([StructureDetector(), model]).detect(text) == []


def test_korean_definition_does_not_overrule_an_explicitly_named_person():
    from redactor.detection.korean import KoreanDetector

    text = '성명: 김도한. “김도한”이라 함은 작성자를 의미한다. 김도한에게 전달한다.'
    spans = HybridDetector([KoreanDetector(), StructureDetector()]).detect(text)
    assert [s.text for s in spans if s.category is Category.PERSON] == ['김도한'] * 3


def test_quoted_sensitive_identifier_is_not_an_ordinary_defined_term():
    text = '“person@example.com”이라 함은 연락 이메일을 의미한다.'
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    assert [(s.text, s.category) for s in spans if s.category is Category.EMAIL] == [
        ('person@example.com', Category.EMAIL)]


def test_quoted_korean_name_without_a_field_is_not_classified_as_a_generic_definition():
    text = '“김도한”이라 함은 작성자를 의미한다. 김도한이 서명한다.'
    labels = collect_defined_term_labels(text)
    assert '김도한' not in labels
    start = text.rindex('김도한')
    person = TextSpan(start=start, end=start+3, text='김도한', category=Category.PERSON,
                      sources=[Source.NER], confidence=.9)
    assert any(s.text == '김도한' for s in HybridDetector([
        StructureDetector(), SimpleNamespace(name='ner', detect=lambda _: [person])]).detect(text))


def test_spacing_variation_does_not_turn_a_defined_korean_role_into_a_person():
    text = '“면책의무자”라 함은 책임 당사자를 말한다. 면책 의무자에게 통지한다.'
    start = text.index('면책 의무자')
    person = TextSpan(start=start, end=start+6, text='면책 의무자', category=Category.PERSON,
                      sources=[Source.NER], confidence=.9)
    assert HybridDetector([StructureDetector(), SimpleNamespace(name='ner', detect=lambda _: [person])]).detect(text) == []


@pytest.mark.parametrize('name', ['한빛솔루션', '네오웍스', '한빛테크놀로지'])
def test_korean_company_definition_is_not_automatically_a_generic_concept(name):
    text = f'“{name}”이라 함은 본 계약의 공급자를 의미한다. {name}에 통지한다.'
    span = TextSpan(start=1, end=1+len(name), text=name, category=Category.ORG, sources=[Source.NER])
    spans = HybridDetector([StructureDetector(), SimpleNamespace(name='ner', detect=lambda _: [span])]).detect(text)
    assert [(s.text, s.category) for s in spans] == [(name, Category.ORG)] * 2


@pytest.mark.parametrize('person', ['Theodore Vance', 'Mr. Theodore Vance', 'the individual Theodore Vance'])
def test_surname_definition_identifying_a_confirmed_person_remains_sensitive(person):
    text = f'Attention: Theodore Vance. "Vance" means {person}. Vance signs this Agreement.'
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    people = [s.text for s in spans if s.category is Category.PERSON]
    assert people.count('Theodore Vance') == 2
    assert people.count('Vance') == 2


def test_concept_definition_is_not_exempted_just_because_it_matches_a_surname():
    text = 'Attention: Theodore Vance. "Vance" means a financial measure. Vance applies.'
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    assert [s.text for s in spans if s.category is Category.PERSON] == ['Theodore Vance']
