import fitz
import pytest
from pdfminer.high_level import extract_text

from redactor.models import RedactionBox
from redactor.office.convert import write_native_proof_pdf
from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import locate
from redactor.pdf.redact import apply_redactions


@pytest.mark.parametrize('text,target',[('공개문구김민준공개조항','김민준'),('prefixQuentinsuffix','Quentin')])
def test_native_partial_word_redaction_preserves_public_neighbors(tmp_path,text,target):
    source=tmp_path/'source.pdf';out=tmp_path/'out.pdf';write_native_proof_pdf(text,source)
    with PdfDocument(source) as doc:
        start=doc.text.index(target);boxes=locate(doc,start,start+len(target));word=doc.words_in_range(start,start+len(target))[0]
        assert sum(b.x1-b.x0 for b in boxes)<(word.rect[2]-word.rect[0])*.7
    apply_redactions(source,boxes,out)
    with fitz.open(out) as doc:actual=''.join(p.get_text() for p in doc)
    expected=text.replace(target,'')
    assert ''.join(actual.split())==expected
    assert ''.join(extract_text(out).split())==expected


def test_ocr_partial_word_still_requires_complete_word_coverage(tmp_path,monkeypatch):
    source=tmp_path/'source.pdf';write_native_proof_pdf('prefixQuentinsuffix',source)
    with PdfDocument(source) as doc:
        doc.ocr_pages={0};start=doc.text.index('Quentin');box,=locate(doc,start,start+7)
        assert tuple((box.x0,box.y0,box.x1,box.y1))==doc.words[0].rect


def test_separate_redactions_do_not_swallow_a_public_gap(tmp_path):
    source=tmp_path/'source.pdf';out=tmp_path/'out.pdf'
    with fitz.open() as doc:
        p=doc.new_page();p.insert_text((20,60),'A',fontsize=7);p.insert_text((32,60),'&',fontsize=7);p.insert_text((40,60),'B',fontsize=7);doc.save(source)
    boxes=[RedactionBox(page=0,x0=19,y0=50,x1=29,y1=63),RedactionBox(page=0,x0=39,y0=50,x1=49,y1=63)]
    apply_redactions(source,boxes,out)
    with fitz.open(out) as doc:actual=doc[0].get_text()
    assert '&' in actual and 'A' not in actual and 'B' not in actual


def test_phrase_location_does_not_bridge_a_wide_public_graphic(tmp_path):
    source=tmp_path/'source.pdf';out=tmp_path/'out.pdf'
    with fitz.open() as doc:
        p=doc.new_page();p.insert_text((20,60),'Alpha                         Beta',fontsize=10)
        p.draw_rect(fitz.Rect(65,50,85,65),fill=(1,0,0),color=None);doc.save(source)
    with PdfDocument(source) as doc:start=doc.text.index('Alpha Beta');boxes=locate(doc,start,start+10)
    apply_redactions(source,boxes,out)
    with fitz.open(out) as doc:
        p=doc[0].get_pixmap(clip=fitz.Rect(68,53,82,62),alpha=False)
        assert all(p.samples[i:i+3]==bytes([255,0,0]) for i in range(0,len(p.samples),3))
