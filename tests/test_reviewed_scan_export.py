import io
import json

import fitz
from PIL import Image,ImageDraw
import pytest

from redactor import service
from redactor.config import get_settings
from redactor.models import Category,Proposal,ProposalStatus,RedactionBox,ScannedPage,Source,TextSpan
from redactor.ocr.engine import OcrError
from redactor.pdf.document import PdfDocument
from redactor.session.store import SessionStore


def test_canonical_coverage_does_not_introduce_float32_slivers():
    rect=(149.04,191.04,179.04,200.64)
    box=RedactionBox(page=0,x0=rect[0],y0=rect[1],x1=rect[2],y1=rect[3])
    assert service._boxes_cover_rect(rect,[box])
    box.x1-=0.0001
    assert not service._boxes_cover_rect(rect,[box])


def test_word_coverage_accepts_union_but_not_a_gap_between_boxes():
    rect=(149.04,191.04,179.04,200.64)
    left=RedactionBox(page=0,x0=149.04,y0=191.04,x1=160.04,y1=200.64)
    right=RedactionBox(page=0,x0=160.04,y0=191.04,x1=179.04,y1=200.64)
    assert service._boxes_cover_rect(rect,[left,right])
    right.x0+=0.0001
    assert not service._boxes_cover_rect(rect,[left,right])


@pytest.fixture
def reviewed_scan(tmp_path,monkeypatch):
    monkeypatch.setenv('REDACTOR_PSEUDONYMS_PATH',str(tmp_path/'vault.json'));get_settings.cache_clear()
    def words(doc):
        doc.ocr_pages={1,2}
        return [[(20,20,80,35,'Public',0,0,0,1.0)],
                [(47,70,61,92,'Jane',0,0,0,.99),(63,70,80,92,'Doe',0,0,1,.99)],
                [(20,20,80,35,'Public',0,0,0,.99)]]
    monkeypatch.setattr(PdfDocument,'_collect_page_word_lists',words)
    image=Image.new('RGB',(120,80),'white');draw=ImageDraw.Draw(image)
    draw.rectangle((20,20,45,35),fill='black');draw.rectangle((70,50,100,65),fill='black')
    buffer=io.BytesIO();image.save(buffer,format='PNG');source=tmp_path/'source.pdf'
    with fitz.open() as doc:
        doc.new_page(width=200,height=200).insert_text((20,30),'Public contract cover')
        doc.new_page(width=200,height=200).insert_image(fitz.Rect(20,40,180,160),stream=buffer.getvalue(),keep_proportion=False)
        doc.new_page(width=200,height=200);doc.save(source)
    store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(source.name,source.read_bytes())
    with PdfDocument(source,ocr=True) as doc:start=doc.text.index('Jane Doe')
    state=store.load(doc_id);state.meta.scanned_pages=[ScannedPage(page=i,extractable_chars=0,ocr_used=True) for i in [1,2]]
    state.proposals=[Proposal(id='chosen',span=TextSpan(start=start,end=start+8,text='Jane Doe',category=Category.PERSON,sources=[Source.OCR]),
                             boxes=[RedactionBox(page=1,x0=44,y0=67,x1=84,y1=96)],status=ProposalStatus.ACCEPTED)]
    store.save(doc_id,state)
    try:yield store,doc_id
    finally:get_settings.cache_clear()


def test_reviewed_scan_uses_pixel_proof_and_keeps_other_page_quality_checks(reviewed_scan,monkeypatch):
    store,doc_id=reviewed_scan;pages=[];images=[]
    def page_ocr(page):pages.append(page.number);return 'Jane Doe' if page.number==1 else 'Public'
    monkeypatch.setattr('redactor.ocr.engine.ocr_text',page_ocr)
    monkeypatch.setattr('redactor.ocr.engine.ocr_page',lambda page:images.append(
        (tuple(page.rect),tuple(page.get_image_rects(page.get_images()[0][0])[0]),len(page.get_drawings()))) or [])
    _,manifest,result=service.export_document(store,doc_id,require_all_reviewed=True)
    assert result.safe and len(images)==1 and pages==[2]
    assert images==[((0,0,200,200),(20,40,180,160),0)]  # Preserve displayed aspect, omit OCR-noisy bars.
    verification=json.loads(manifest.read_text())['verification']
    assert verification['raster_pages_checked']==[1]
    assert verification['embedded_image_ocr_pages_checked']==[1]
    assert verification['ocr_pages_checked']==[2]
    assert json.loads(store.receipt_json(doc_id).read_text())['verification']==verification


@pytest.mark.parametrize('change',['moved_box','partial_box','wrong_span','not_review_required','unattended','replace_mode'])
def test_ineligible_review_geometry_or_mode_retains_conservative_ocr(reviewed_scan,monkeypatch,change):
    store,doc_id=reviewed_scan;state=store.load(doc_id)
    if change=='moved_box':state.proposals[0].boxes=[RedactionBox(page=1,x0=110,y0=110,x1=160,y1=145)]
    elif change=='partial_box':state.proposals[0].boxes[0].x1=60
    elif change=='wrong_span':state.proposals[0].span.text='Jane'
    store.save(doc_id,state)
    def old_path(*args,**kwargs):raise OcrError('conservative page check ran')
    monkeypatch.setattr('redactor.pdf.redact.verify_ocr_pages',old_path)
    with pytest.raises(OcrError,match='conservative page check ran'):
        service.export_document(store,doc_id,require_all_reviewed=change!='not_review_required',
                                unattended_accept_all=change=='unattended',mode='replace' if change=='replace_mode' else 'box')
    assert not store.load(doc_id).exported and not store.redacted_pdf(doc_id).exists()


@pytest.mark.parametrize('failure',['pixels','quality'])
def test_alternative_proof_errors_revoke_outputs_and_never_fall_back(reviewed_scan,monkeypatch,failure):
    store,doc_id=reviewed_scan
    monkeypatch.setattr('redactor.ocr.engine.ocr_text',lambda page:'Public')
    from redactor.pdf import raster_verify
    def fail(*args):
        if failure=='pixels':raise raster_verify.RasterVerificationError('pixel comparison failed')
        raise OcrError('unchanged confidence guard failed')
    monkeypatch.setattr(raster_verify if failure=='pixels' else __import__('redactor.ocr.engine',fromlist=['ocr_page']),
                        'verify_scan_pages' if failure=='pixels' else 'ocr_page',fail)
    with pytest.raises(service.ExportRefused if failure=='pixels' else OcrError):
        service.export_document(store,doc_id,require_all_reviewed=True)
    assert not store.load(doc_id).exported and not store.redacted_pdf(doc_id).exists() and not store.receipt_json(doc_id).exists()


def test_oversized_ocr_probe_refuses_before_allocating_or_calling_ocr(reviewed_scan,monkeypatch):
    store,doc_id=reviewed_scan
    monkeypatch.setenv('REDACTOR_OCR_DPI','10000');get_settings.cache_clear()
    monkeypatch.setattr('redactor.ocr.engine.ocr_text',lambda page:'Public')
    def unexpected(*args):raise AssertionError('oversized OCR probe was allocated')
    monkeypatch.setattr('redactor.ocr.engine.ocr_page',unexpected)
    with pytest.raises(service.ExportRefused,match='probe'):
        service.export_document(store,doc_id,require_all_reviewed=True)
    assert not store.load(doc_id).exported and not store.redacted_pdf(doc_id).exists()


def test_reviewed_label_scan_uses_pixel_proof_and_unchanged_image_quality_guard(reviewed_scan,monkeypatch):
    store,doc_id=reviewed_scan;pages=[];probes=[]
    monkeypatch.setattr('redactor.ocr.engine.ocr_text',lambda page:pages.append(page.number) or 'Jane Doe')
    monkeypatch.setattr('redactor.ocr.engine.ocr_page',lambda page:probes.append(page.number) or [])
    # The unrelated OCR page must retain its conservative original checks.
    state=store.load(doc_id);state.meta.scanned_pages=state.meta.scanned_pages[:1];store.save(doc_id,state)
    _,manifest,result=service.export_document(store,doc_id,mode='label',require_all_reviewed=True)
    assert result.safe and probes==[0] and pages==[]
    verification=json.loads(manifest.read_text())['verification']
    assert verification['raster_pages_checked']==[1] and verification['embedded_image_ocr_pages_checked']==[1]
    assert verification['ocr_pages_checked']==[]
    assert json.loads(store.receipt_json(doc_id).read_text())['verification']==verification


@pytest.mark.parametrize('failure',['pixels','quality'])
def test_reviewed_label_verification_failure_revokes_downloads(reviewed_scan,monkeypatch,failure):
    store,doc_id=reviewed_scan
    from redactor.pdf import raster_verify
    def fail(*args,**kwargs):
        if failure=='pixels':raise raster_verify.RasterVerificationError('pixel comparison failed')
        raise OcrError('unchanged confidence guard failed')
    monkeypatch.setattr(raster_verify if failure=='pixels' else __import__('redactor.ocr.engine',fromlist=['ocr_page']),
        'verify_scan_pages' if failure=='pixels' else 'ocr_page',fail)
    with pytest.raises(service.ExportRefused if failure=='pixels' else OcrError):
        service.export_document(store,doc_id,mode='label',require_all_reviewed=True)
    assert not store.redacted_pdf(doc_id).exists() and not store.receipt_json(doc_id).exists()


def test_touching_manual_scan_labels_verify_in_the_actual_merged_region(reviewed_scan,monkeypatch):
    store,doc_id=reviewed_scan;state=store.load(doc_id)
    state.meta.scanned_pages=state.meta.scanned_pages[:1]
    original=state.proposals[0].boxes[0]
    state.proposals=[Proposal(id=str(i),boxes=[original.model_copy(update=changes)],status=ProposalStatus.ACCEPTED)
        for i,changes in enumerate([{'x1':64},{'x0':64}])]
    store.save(doc_id,state)
    monkeypatch.setattr('redactor.ocr.engine.ocr_page',lambda page:[])
    monkeypatch.setattr('redactor.ocr.engine.ocr_text',lambda page:'Public')
    assert service.export_document(store,doc_id,mode='label',require_all_reviewed=True)[2].safe
