import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector
from redactor.models import Category


@pytest.mark.parametrize('text',[
    '위 (i) 또는 (ii)에 따른다.',
    '위 (i) 내지 (iv)에 해당한다.',
    '각 조건 (VIII) 또는 (IX)의 기한.',
    '해당 사항 (XII)은 다음과 같다.',
    '해지여부 (iii)\n항목 (III)의 조건.',
])
def test_korean_prose_with_numbered_items_is_not_bilingual_people(text):
    assert not [s for s in HybridDetector([KoreanDetector()]).detect(text) if s.category is Category.PERSON]


@pytest.mark.parametrize('hangul,latin',[
    ('대상 회사들','Companies'),('정부기관','Governmental Entity'),
    ('면책의무자','Indemnifying Party'),('면책대상자','Indemnified Party'),
    ('인수권','warrant'),('지분권','Equity Interests'),('법령','Law'),
])
@pytest.mark.parametrize('reverse',[False,True])
def test_translated_contract_definitions_are_not_bilingual_people(hangul,latin,reverse):
    text=f'{latin} ({hangul})' if reverse else f'{hangul} ({latin})'
    assert not [s for s in HybridDetector([KoreanDetector()]).detect(text) if s.category is Category.PERSON]


@pytest.mark.parametrize('hangul,latin',[
    ('대상 회사들','Companies'), ('면책의무자','Indemnifying Party'),
    ('정부기관','Governmental Entity'),
])
@pytest.mark.parametrize('particle', ['의', '은', '에'])
def test_particle_marked_legal_translations_do_not_seed_person_propagation(hangul, latin, particle):
    text = f'{hangul}{particle} ({latin}) 의미를 정한다. {hangul}의 의무는 별도 조항에 따른다.'
    assert not [s for s in HybridDetector([KoreanDetector()]).detect(text)
                if s.category is Category.PERSON]


def test_particle_marked_bilingual_name_keeps_person_and_romanization():
    text = '김민준의 (Minjun Kim) 서명을 확인한다. 김민준에게 사본을 전달한다.'
    people = {s.text for s in HybridDetector([KoreanDetector()]).detect(text)
              if s.category is Category.PERSON}
    assert {'김민준', 'Minjun Kim'} <= people


@pytest.mark.parametrize('term', ['본건 대상 회사들', '면책의무자', '정부기관'])
def test_generic_legal_entity_before_representative_is_not_a_person(term):
    text = f'{term}의 대표이사는 확인서를 교부한다. {term}의 의무를 정한다.'
    assert not [s for s in HybridDetector([KoreanDetector()]).detect(text)
                if s.category is Category.PERSON]


def test_named_korean_director_still_seeds_a_person():
    text = '김하온 대표이사는 확인서를 교부한다. 김하온에게 전달한다.'
    people = [s.text for s in HybridDetector([KoreanDetector()]).detect(text)
              if s.category is Category.PERSON]
    assert people == ['김하온', '김하온']


@pytest.mark.parametrize('text', [
    '인수권 (Sugwon In)은 서명하였다.',
    'Sugwon In (인수권)은 서명하였다.',
    '인수권 대표이사는 서명하였다.',
])
def test_legal_noun_homonym_still_works_as_a_named_person(text):
    people = {s.text for s in HybridDetector([KoreanDetector()]).detect(text)
              if s.category is Category.PERSON}
    assert '인수권' in people


@pytest.mark.parametrize('hangul,latin',[
    ('김미','Mi'),('김미','MI'),('김민준','Li'),('알렉산더 모건','Alexander Morgan'),
])
@pytest.mark.parametrize('reverse',[False,True])
def test_genuine_bilingual_names_keep_both_surfaces(hangul,latin,reverse):
    text=f'{latin} ({hangul})' if reverse else f'{hangul} ({latin})'
    people={s.text for s in HybridDetector([KoreanDetector()]).detect(text) if s.category is Category.PERSON}
    assert {hangul,latin}<=people


@pytest.mark.parametrize('hangul,latin',[('릴리','LILLI'),('미미','MIMI')])
@pytest.mark.parametrize('reverse',[False,True])
def test_roman_letters_do_not_make_transliterated_names_numbered_items(hangul,latin,reverse):
    text=f'{latin} ({hangul})는 서명하였다.' if reverse else f'{hangul} ({latin})는 서명하였다.'
    people={s.text for s in HybridDetector([KoreanDetector()]).detect(text) if s.category is Category.PERSON}
    assert {hangul,latin}<=people
