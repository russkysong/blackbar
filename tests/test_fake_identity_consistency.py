from redactor import service
from redactor.config import get_settings
from redactor.models import Category,Proposal,ProposalStatus,Source,TextSpan
from redactor.session.store import DocumentState
import pytest


@pytest.mark.parametrize('aliases',[['김민준','John Smith'],['John Smith','김민준']])
def test_explicit_bilingual_person_identity_uses_one_fake(tmp_path,aliases):
    from redactor.pseudonyms import PseudonymVault
    vault=PseudonymVault(tmp_path/'vault.json')
    values=[vault.get_or_create(name,Category.PERSON,entity_key='person:explicit-pair') for name in aliases]
    assert values[0]==values[1]
    assert PseudonymVault(tmp_path/'vault.json').get_or_create(aliases[1],Category.PERSON,entity_key='person:explicit-pair')==values[0]


def test_bilingual_alias_does_not_break_later_english_surname_shape(tmp_path):
    from redactor.pseudonyms import PseudonymVault
    vault=PseudonymVault(tmp_path/'vault.json')
    full=vault.get_or_create('Margaret Ellison',Category.PERSON,entity_key='person:explicit-pair')
    assert vault.get_or_create('김민준',Category.PERSON,entity_key='person:explicit-pair')==full
    assert vault.get_or_create('Ellison',Category.PERSON,entity_key='person:explicit-pair')==full.split()[-1]


def test_korean_first_bilingual_alias_preserves_short_surname_reference(tmp_path):
    from redactor.pseudonyms import PseudonymVault
    vault=PseudonymVault(tmp_path/'vault.json')
    full=vault.get_or_create('김민준',Category.PERSON,entity_key='person:explicit-pair')
    assert vault.get_or_create('Margaret Ellison',Category.PERSON,entity_key='person:explicit-pair')==full
    assert vault.get_or_create('Ellison',Category.PERSON,entity_key='person:explicit-pair')==full[0]


def test_narrow_pdf_reference_uses_one_compact_alias_for_the_entire_entity():
    from redactor.models import DocumentMeta,RedactionBox
    state=DocumentState(meta=DocumentMeta(id='test',filename='fixture.pdf',page_count=1,page_sizes=[(600,800)],sha256='0'*64))
    for i,(text,width,height) in enumerate([('Lina Li',70,15),('Li',12,10)]):
        state.proposals.append(Proposal(id=str(i),span=TextSpan(start=i*30,end=i*30+len(text),text=text,category=Category.PERSON,entity_key='person:lina-li',sources=[Source.NER]),
            boxes=[RedactionBox(page=0,x0=20,y0=20+i*30,x1=20+width,y1=20+i*30+height)],status=ProposalStatus.ACCEPTED))
    assert service.build_alias_map(state)=={'Lina Li':'P1','Li':'P1'}


def test_collision_preflight_preserves_linked_company_fake_identity(tmp_path,monkeypatch):
    monkeypatch.setenv('REDACTOR_PSEUDONYMS_PATH',str(tmp_path/'vault.json'));get_settings.cache_clear()
    from redactor.models import DocumentMeta
    state=DocumentState(meta=DocumentMeta(id='test',filename='fixture.pdf',page_count=1,page_sizes=[(600,800)],sha256='0'*64))
    for i,text in enumerate(['Northwind Trading LLC','Northwind']):
        state.proposals.append(Proposal(id=str(i),span=TextSpan(start=i*30,end=i*30+len(text),text=text,category=Category.ORG,entity_key='company:1',subtype='company',sources=[Source.NER]),boxes=[],status=ProposalStatus.ACCEPTED))
    try:
        service._refuse_replacement_collisions(state)
        replacements=service.build_replacement_map(state,service.get_vault())
        assert replacements['0']==replacements['1']
        labels=service.build_alias_map(state);assert labels['Northwind Trading LLC']==labels['Northwind']
    finally:get_settings.cache_clear()
