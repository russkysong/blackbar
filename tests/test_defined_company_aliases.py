import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector
from redactor.detection.structure import StructureDetector
from redactor.models import Category


@pytest.mark.parametrize('quotes',[("'","'"),('"','"'),('“','”'),('‘','’')])
def test_korean_defined_latin_company_alias_is_typed_and_propagated(quotes):
    left,right=quotes
    text=f'VERIDIAN INC.(이하 {left}VRI{right})는 공급한다. VRI의 의무와 VRI의 권리.'
    spans=HybridDetector([KoreanDetector()]).detect(text)
    organizations=[s.text for s in spans if s.category is Category.ORG]
    assert organizations.count('VRI')==3
    assert 'VERIDIAN INC.' in organizations
    assert not any(s.category is Category.PERSON and 'VRI' in s.text for s in spans)


def test_company_word_in_an_explicit_party_name_can_supply_acronym_initial():
    text='This Agreement is between Summit Audio Company, Incorporated, a Delaware corporation ("SAC"), and Distributor. SAC pays SAC.'
    spans=HybridDetector([StructureDetector()]).detect(text)
    organizations=[s.text for s in spans if s.category is Category.ORG]
    assert 'Summit Audio Company' in organizations
    assert organizations.count('SAC')==3


@pytest.mark.parametrize('text',[
    'The Effective Date Company ("EDC") shall be a heading.',
    'The Rights and Obligations of the Company ("ROC") are stated below.',
    'The Agreement Company ("TAC") is a heading.',
])
def test_company_word_does_not_turn_boilerplate_into_a_party(text):
    assert not [s for s in StructureDetector().detect(text) if s.category in {Category.PERSON,Category.ORG}]


@pytest.mark.parametrize('head,alias',[
    ('당사자','당사자들'),('거래종결','종결'),('면책대상자','대리인들'),
    ('지분권','주권'),('위원회','위원장'),
])
def test_curly_quoted_legal_definitions_do_not_gain_person_aliases(head,alias):
    text=f'{head}(이하 “{alias}”)의 정의. {head} 및 {alias}.'
    assert not [s for s in HybridDetector([KoreanDetector()]).detect(text)
                if s.category is Category.PERSON]
