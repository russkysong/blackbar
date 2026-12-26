"""Re-OCR stays strict on reviewed pages without redacting unrelated pages."""
import fitz
import pytest

from redactor.pdf.redact import verify_ocr_pages
from redactor.ocr.engine import OcrError


def pdf(tmp_path):
    path=tmp_path/'pages.pdf'
    with fitz.open() as doc:
        doc.new_page();doc.new_page();doc.save(path)
    return path


def test_ocr_scope_allows_unselected_matching_text_on_an_unrelated_page(tmp_path,monkeypatch):
    path=pdf(tmp_path);seen=[]
    def ocr(page):seen.append(page.number);return 'Public clause' if page.number==0 else 'Jane Doe'
    monkeypatch.setattr('redactor.ocr.engine.ocr_text',ocr)
    result=verify_ocr_pages(path,[0,1],['Jane Doe'],sensitive_by_page={0:['Jane Doe'],1:[]})
    assert result.safe and seen==[0,1]


def test_ocr_scope_still_refuses_a_survivor_on_its_reviewed_page(tmp_path,monkeypatch):
    path=pdf(tmp_path);monkeypatch.setattr('redactor.ocr.engine.ocr_text',lambda page:'Jane Doe')
    result=verify_ocr_pages(path,[0,1],['Jane Doe'],sensitive_by_page={0:['Jane Doe'],1:[]})
    assert not result.safe and len(result.leaks)==1 and 'page 0' in result.leaks[0]


@pytest.mark.parametrize('scope',[{0:['Jane Doe']},{0:[],1:[],2:[]},{0:['Unknown'],1:[]},{0:'Jane Doe',1:[]}])
def test_invalid_or_missing_page_scopes_fail_closed(tmp_path,monkeypatch,scope):
    path=pdf(tmp_path);monkeypatch.setattr('redactor.ocr.engine.ocr_text',lambda page:'Public clause')
    assert not verify_ocr_pages(path,[0,1],['Jane Doe'],sensitive_by_page=scope).safe


def test_unrelated_scoped_page_still_runs_the_same_ocr_quality_guard(tmp_path,monkeypatch):
    path=pdf(tmp_path)
    def ocr(page):
        if page.number==1:raise OcrError('OCR confidence below unchanged threshold')
        return 'Public clause'
    monkeypatch.setattr('redactor.ocr.engine.ocr_text',ocr)
    with pytest.raises(OcrError):verify_ocr_pages(path,[0,1],['Jane Doe'],sensitive_by_page={0:['Jane Doe'],1:[]})


@pytest.mark.parametrize('pages',[[],[-1],[2],[True]])
def test_invalid_page_selection_never_reports_a_completed_check(tmp_path,monkeypatch,pages):
    path=pdf(tmp_path);monkeypatch.setattr('redactor.ocr.engine.ocr_text',lambda page:'Public clause')
    assert not verify_ocr_pages(path,pages,['Jane Doe'],sensitive_by_page={p:[] for p in pages}).safe


def test_service_passes_actual_accepted_page_scope_and_records_all_ocr_checks(tmp_path,monkeypatch):
    import json
    from redactor import service
    from redactor.config import get_settings
    from redactor.models import Category,Proposal,ProposalStatus,ScannedPage,Source,TextSpan
    from redactor.pdf.document import PdfDocument
    from redactor.pdf.locate import locate
    from redactor.session.store import SessionStore

    monkeypatch.setenv('REDACTOR_PSEUDONYMS_PATH',str(tmp_path/'vault.json'));get_settings.cache_clear()
    source=tmp_path/'source.pdf'
    with fitz.open() as doc:
        for _ in range(2):doc.new_page().insert_text((50,70),'Contact: Jane Doe. Public agreement clause remains.')
        doc.save(source)
    store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(source.name,source.read_bytes())
    with PdfDocument(source,ocr=False) as doc:
        start=doc.text.index('Jane Doe');boxes=locate(doc,start,start+8)
    state=store.load(doc_id)
    state.meta.scanned_pages=[ScannedPage(page=i,extractable_chars=0,ocr_used=True) for i in [0,1]]
    state.proposals=[Proposal(id='chosen',span=TextSpan(start=start,end=start+8,text='Jane Doe',category=Category.PERSON,sources=[Source.OCR]),boxes=boxes,status=ProposalStatus.ACCEPTED)]
    # The same name on the other page stays only because the reviewer rejected it there.
    with PdfDocument(source,ocr=False) as doc:
        name=state.proposals[0].span.text;other=doc.text.index(name,start+1);other_boxes=locate(doc,other,other+8)
    state.proposals.append(Proposal(id='kept',span=TextSpan(start=other,end=other+8,text=name,category=Category.PERSON,sources=[Source.OCR]),boxes=other_boxes,status=ProposalStatus.REJECTED))
    store.save(doc_id,state)
    seen=[]
    def ocr(page):seen.append(page.number);return 'Public agreement clause' if page.number==0 else 'Jane Doe'
    monkeypatch.setattr('redactor.ocr.engine.ocr_text',ocr)
    try:
        _,manifest,result=service.export_document(store,doc_id,require_all_reviewed=True)
        assert result.safe and seen==[0,1]
        assert json.loads(manifest.read_text())['verification']['ocr_pages_checked']==[0,1]
    finally:get_settings.cache_clear()


def test_moving_a_box_cannot_hide_the_accepted_ocr_text_on_its_source_page(tmp_path,monkeypatch):
    from redactor import service
    from redactor.config import get_settings
    from redactor.models import Category,Proposal,ProposalStatus,RedactionBox,ScannedPage,Source,TextSpan
    from redactor.pdf.document import PdfDocument
    from redactor.session.store import SessionStore
    monkeypatch.setenv('REDACTOR_PSEUDONYMS_PATH',str(tmp_path/'vault.json'));get_settings.cache_clear()
    def indexed(doc):
        doc.ocr_pages={0,1}
        return [[(50,50,80,65,'Jane',0,0,0,.99),(85,50,110,65,'Doe',0,0,1,.99)],
                [(50,50,100,65,'Public',0,0,0,.99)]]
    monkeypatch.setattr(PdfDocument,'_collect_page_word_lists',indexed)
    source=pdf(tmp_path);store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(source.name,source.read_bytes())
    state=store.load(doc_id);state.meta.scanned_pages=[ScannedPage(page=i,extractable_chars=0,ocr_used=True) for i in [0,1]]
    state.proposals=[Proposal(id='moved',span=TextSpan(start=0,end=8,text='Jane Doe',category=Category.PERSON,sources=[Source.OCR]),
                             boxes=[RedactionBox(page=1,x0=45,y0=45,x1=120,y1=70)],status=ProposalStatus.ACCEPTED)]
    store.save(doc_id,state)
    monkeypatch.setattr('redactor.ocr.engine.ocr_text',lambda page:'Jane Doe' if page.number==0 else 'Public clause')
    try:
        with pytest.raises(service.ExportRefused) as error:service.export_document(store,doc_id,require_all_reviewed=True)
        assert error.value.code=='verification_failed' and not store.load(doc_id).exported
        assert not store.redacted_pdf(doc_id).exists()
    finally:get_settings.cache_clear()
