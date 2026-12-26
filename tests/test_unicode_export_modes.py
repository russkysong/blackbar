import fitz
from pdfminer.high_level import extract_text
import pytest

from redactor.models import RedactionBox
from redactor.pdf.redact import apply_redactions,apply_replacements


@pytest.mark.parametrize('mode,value',[('label','인물 1'),('label','회사 1'),('replace','김민준'),('replace','가람솔루션'),('replace','John Smith')])
def test_intended_label_or_fake_is_fully_extractable(tmp_path,mode,value):
    source=tmp_path/'source.pdf';out=tmp_path/'out.pdf'
    with fitz.open() as doc:
        page=doc.new_page();page.insert_text((50,70),'Sensitive Name. Public clause.')
        rect=page.search_for('Sensitive Name')[0];doc.save(source)
    box=RedactionBox(page=0,x0=rect.x0,y0=rect.y0,x1=rect.x1,y1=rect.y1)
    if mode=='label':apply_redactions(source,[(box,value)],out)
    else:assert apply_replacements(source,[([box],value)],out)==[value]
    with fitz.open(out) as doc:actual=''.join(p.get_text() for p in doc)
    compact=lambda s:''.join(s.split())
    assert compact(value) in compact(actual) and compact(value) in compact(extract_text(out))
    assert 'Sensitive Name' not in actual and 'Public clause.' in actual


def test_unfittable_fake_refuses_instead_of_silently_omitting_or_truncating(tmp_path):
    source=tmp_path/'source.pdf';out=tmp_path/'out.pdf'
    with fitz.open() as doc:doc.new_page().insert_text((50,70),'Secret');doc.save(source)
    tiny=RedactionBox(page=0,x0=49,y0=60,x1=53,y1=72)
    with pytest.raises(ValueError,match='fit'):
        apply_replacements(source,[([tiny],'A complete replacement that cannot fit here')],out)
    assert not out.exists()


def test_rotated_replacement_uses_the_same_region_as_content_removal(tmp_path):
    source=tmp_path/'rotated.pdf';out=tmp_path/'out.pdf'
    with fitz.open() as doc:
        p=doc.new_page(width=300,height=400);p.insert_text((60,100),'Secret Name. Public.');rect=p.search_for('Secret Name')[0]
        p.set_rotation(90);upright=rect*p.rotation_matrix;doc.save(source)
    box=RedactionBox(page=0,x0=upright.x0,y0=upright.y0,x1=upright.x1,y1=upright.y1)
    apply_replacements(source,[([box],'김민준')],out)
    with fitz.open(out) as doc:
        hits=doc[0].search_for('김민준');assert hits
        assert all(rect.contains(hit) for hit in hits)
        assert 'Secret Name' not in doc[0].get_text() and 'Public.' in doc[0].get_text()
