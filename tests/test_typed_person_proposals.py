"""Explicit entity profile trusts typed name shapes without requiring a phrase whitelist."""
from types import SimpleNamespace
import pytest
from redactor.detection.gliner import GlinerDetector
from redactor.models import Category


def detected(text,surface,profile='entities'):
 start=text.index(surface)
 detector=GlinerDetector.__new__(GlinerDetector);detector.profile=profile;detector.threshold=.5
 detector.model=SimpleNamespace(predict_entities=lambda *a,**kw:[dict(start=start,end=start+len(surface),label='person',score=.9)])
 return detector.detect(text)


def test_typed_dictionary_name_survives_neutral_register_layout():
 assert [s.text for s in detected('Register entry: Julian Banks','Julian Banks')]==['Julian Banks']
 assert detected('Register entry: Julian Banks','Julian Banks',profile='general')==[]


@pytest.mark.parametrize('surface',['Work Product','Business Day','Purchase Price','Authorized Signatory','SUMMER HOUSE'])
def test_typed_shape_does_not_remove_role_term_and_heading_guards(surface):
 assert detected('Register entry: '+surface,surface)==[]


@pytest.mark.parametrize('surface,want',[
 ('Julian Banks / Martin Brook',['Julian Banks','Martin Brook']),
 ('김하온; 유재나',['김하온','유재나']),
 ('김하온 | Julian Banks',['김하온','Julian Banks']),
 ('Julian Banks + Martin Brook',['Julian Banks','Martin Brook']),
])
def test_combined_person_list_splits_only_into_complete_valid_names(surface,want):
 text='Register entry: '+surface
 spans=detected(text,surface)
 assert [s.text for s in spans]==want
 assert all(text[s.start:s.end]==s.text and s.category is Category.PERSON for s in spans)


def test_slash_inside_non_list_person_name_is_not_split_into_partial_name():
 surface='Jean/Martin Vossberg'
 assert [s.text for s in detected('Contact: '+surface,surface)]==[surface]


@pytest.mark.parametrize('surface,want',[
 ('[안태린]','안태린'),('([Julian Banks])','Julian Banks'),('(Julian Banks)','Julian Banks')])
def test_person_wrappers_are_formatting_and_leave_exact_source_name_bounds(surface,want):
 text='Private appendix '+surface
 spans=detected(text,surface)
 assert [s.text for s in spans]==[want]
 assert text[spans[0].start:spans[0].end]==want


def test_person_does_not_include_the_next_organisation_field():
 text='Martin Brook\nOrganisation: Selvario Holdings LLC'
 assert [s.text for s in detected(text,'Martin Brook\nOrganisation')]==['Martin Brook']


def test_org_label_fragment_cannot_swallow_an_independently_typed_person():
 from redactor.detection.engine import HybridDetector
 from redactor.models import TextSpan,Source
 text='Julian Banks\nOrganisation: Selvario Holdings LLC'
 person=TextSpan(start=0,end=12,text='Julian Banks',category=Category.PERSON,confidence=.9,sources=[Source.NER])
 blob=TextSpan(start=0,end=text.index(':'),text=text[:text.index(':')],category=Category.ORG,confidence=.9,sources=[Source.NER])
 spans=HybridDetector([SimpleNamespace(name='synthetic',detect=lambda _:[person,blob])]).detect(text)
 assert [(s.text,s.category) for s in spans]==[('Julian Banks',Category.PERSON)]


def test_document_noun_with_particle_is_not_a_three_syllable_person():
 assert detected('서류에는 별도 조건이 있다.','서류에')==[]


def test_accepted_typed_full_name_propagates_without_guessing_common_surname_alone():
 from redactor.detection.engine import HybridDetector
 text='Register entry: Julian Banks. Another copy goes to Julian Banks. Banks is a public word here.'
 start=text.index('Julian Banks')
 detector=GlinerDetector.__new__(GlinerDetector);detector.profile='entities';detector.threshold=.5
 detector.model=SimpleNamespace(predict_entities=lambda *a,**kw:[dict(start=start,end=start+12,label='person',score=.9)])
 spans=HybridDetector([detector]).detect(text)
 assert [s.text for s in spans]==['Julian Banks','Julian Banks']


def test_unmarked_common_word_ner_seed_does_not_gain_global_propagation():
 from redactor.detection.engine import propagate
 from redactor.models import TextSpan,Source
 surface='Confidentiality Obligations'
 text=surface+' remain public. '+surface+' apply.'
 seed=TextSpan(start=0,end=len(surface),text=surface,category=Category.PERSON,confidence=.9,sources=[Source.NER])
 assert propagate(text,[seed])==[]
