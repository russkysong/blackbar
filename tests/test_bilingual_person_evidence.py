import pytest
from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector
from redactor.models import Category


@pytest.mark.parametrize('caption',['Enclosed originals','Attached copies','Public material',
    'Certified documents','Sealed attachments','Confidential enclosures',
    'Enclosed Originals','ENCLOSED ORIGINALS','Attached Copies','PUBLIC MATERIAL'])
def test_sentence_caption_is_not_a_latin_person_because_it_precedes_a_korean_name(caption):
    text=caption+' (진하림)'
    people={s.text for s in HybridDetector([KoreanDetector()]).detect(text) if s.category is Category.PERSON}
    assert caption not in people
    assert '진하림' in people


@pytest.mark.parametrize('hangul,latin',[
    ('이상인','lee sang in'),('박상인','park sang in'),('이영인','lee young in'),
    ('김민준','kim minjun'),('김민준','KIM MINJUN'),('김민준','KimMinjun'),
    ('김민준','Kim Min-jun'),('알렉산더 모건','Alexander Morgan'),
    ('김민준','Robin Wood'),('김민준','ROBIN WOOD'),
    ('심상인','shim sang in'),('신상인','shin sang in'),('성상인','sung sang in'),
    ('우상인','woo sang in'),('유상인','you sang in'),('선상인','sun sang in'),
    ('남궁민수','nam kung min su'),('남궁민수','min su nam kung'),
    ('선우민수','sun woo min su'),('남궁민수','nam-kung min-su'),
    ('이상인','lee'),('로빈 우드','robin wood'),('로빈우드','robin wood'),
    ('서머 하우스','summer house'),
    ('김민준','Summer Material'),('김민준','Julian Copy'),
])
@pytest.mark.parametrize('reverse',[False,True])
def test_real_bilingual_forms_keep_both_exact_surfaces(hangul,latin,reverse):
    text=f'{latin} ({hangul})' if reverse else f'{hangul} ({latin})'
    spans=HybridDetector([KoreanDetector()]).detect(text)
    people={s.text for s in spans if s.category is Category.PERSON}
    assert {hangul,latin} <= people
    assert all(text[s.start:s.end]==s.text for s in spans)


@pytest.mark.parametrize('alias',['summer house','summer copy','public material'])
@pytest.mark.parametrize('label',['성명','Name','Contact','Counsel'])
def test_lowercase_alias_after_explicit_name_label_keeps_its_evidence(alias,label):
    text=f'{label}: {alias} (김민준)'
    people={s.text for s in KoreanDetector().detect(text) if s.category is Category.PERSON}
    assert {alias,'김민준'} <= people
