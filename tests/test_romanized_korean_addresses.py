"""Romanized Korean postal blocks cover their locality; locality is not a name."""
from types import SimpleNamespace

import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.patterns import PatternDetector
from redactor.models import Category, Source, TextSpan


@pytest.mark.parametrize('address', [
    'HANEUL Tower\n27, Haetbit-ro 31beon-gil, Sujeong-gu\nSeongnam-si, Gyeonggi-do, Republic of Korea',
    '81, Solnae-ro, Gangnam-gu, Seoul, South Korea',
    '44 Sejong-daero 2-gil, Jung-gu, Seoul 04526, Republic of Korea',
    'NURI Building\r\n17, Garam-gil, Mapo-gu\r\nSeoul, Republic of Korea',
    '17-1, Garam-gil, Mapo-gu, Seoul, Republic of Korea',
    'NURI Building\n17-1, Garam-gil, Mapo-gu, Seoul, Republic of Korea',
])
def test_romanized_korean_postal_block_has_exact_address_bounds(address):
    text = 'Delivery address: ' + address + '\nContact: Helena Vossberg'
    spans = HybridDetector([PatternDetector()]).detect(text)
    assert [(s.text, s.category) for s in spans if s.category is Category.ADDRESS] == [
        (address, Category.ADDRESS)]
    assert any(s.text == 'Helena Vossberg' and s.category is Category.PERSON for s in spans)
    assert all(text[s.start:s.end] == s.text for s in spans)


def test_person_typed_locality_is_absorbed_only_by_a_complete_address():
    address = '81, Solnae-ro, Gangnam-gu, Seoul, South Korea'
    a = address.index('Gangnam-gu')
    wrong_type = TextSpan(start=a, end=a+10, text='Gangnam-gu', category=Category.PERSON, sources=[Source.NER])
    nlp = SimpleNamespace(name='synthetic', detect=lambda _: [wrong_type])
    spans = HybridDetector([PatternDetector(), nlp]).detect(address)
    assert [(s.text, s.category) for s in spans] == [(address, Category.ADDRESS)]


@pytest.mark.parametrize('text', [
    'Roads include Haetbit-ro and Garam-gil in Seoul, Republic of Korea.',
    '81, Solnae-ro, Gangnam-gu, Seoul\nContract terms follow.',
    '81, Solnae-ro, Gangnam-gu, Seoul\fSouth Korea',
    '81, Solnae-ro, Gangnam-gu, Seoul\n\nSouth Korea',
    '17-1-9, Garam-gil, Mapo-gu, Seoul, Republic of Korea',
])
def test_incomplete_or_cross_page_postal_context_is_not_an_address(text):
    assert not [s for s in PatternDetector().detect(text) if s.category is Category.ADDRESS]


def test_locality_shaped_person_without_postal_block_remains_reviewable():
    text = 'Contact: Han-gu. The meeting is in Seoul, Republic of Korea.'
    a = text.index('Han-gu')
    seed = TextSpan(start=a, end=a+6, text='Han-gu', category=Category.PERSON, sources=[Source.NER])
    nlp = SimpleNamespace(name='synthetic', detect=lambda _: [seed])
    assert any(s.text == 'Han-gu' and s.category is Category.PERSON
               for s in HybridDetector([PatternDetector(), nlp]).detect(text))
