import fitz
import pytest

from redactor import service
from redactor.models import Category,Proposal,ProposalStatus,Source,TextSpan
from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import locate
from redactor.session.store import SessionStore


@pytest.mark.parametrize('manual',[False,True])
def test_label_export_refuses_a_renderer_that_omits_the_intended_label(tmp_path,monkeypatch,manual):
    source=tmp_path/'source.pdf'
    with fitz.open() as pdf:pdf.new_page().insert_text((50,70),'Jane Doe. Public Person 1 and Redacted headings.');pdf.save(source)
    store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(source.name,source.read_bytes())
    with PdfDocument(source) as pdf:start=pdf.text.index('Jane Doe');boxes=locate(pdf,start,start+8)
    state=store.load(doc_id);state.proposals=[Proposal(id='chosen',span=TextSpan(start=start,end=start+8,text='Jane Doe',category=Category.PERSON,sources=[Source.MANUAL]),boxes=boxes,status=ProposalStatus.ACCEPTED)];store.save(doc_id,state)
    if manual:state.proposals[0].span=None;store.save(doc_id,state)
    real=service.apply_redactions
    def omit(src,items,out):return real(src,[item[0] if isinstance(item,tuple) else item for item in items],out)
    monkeypatch.setattr(service,'apply_redactions',omit)
    with pytest.raises(service.ExportRefused):service.export_document(store,doc_id,mode='label',require_all_reviewed=True)
    assert not store.load(doc_id).exported and not store.redacted_pdf(doc_id).exists()


def test_fit_failure_is_an_actionable_api_refusal_for_preview_and_export(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from redactor.api.app import create_app
    from redactor.config import get_settings
    from redactor.models import RedactionBox
    monkeypatch.setenv('REDACTOR_PSEUDONYMS_PATH',str(tmp_path/'vault.json'));get_settings.cache_clear()
    source=tmp_path/'source.pdf'
    with fitz.open() as doc:doc.new_page().insert_text((50,70),'Secret');doc.save(source)
    store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(source.name,source.read_bytes());state=store.load(doc_id)
    state.proposals=[Proposal(id='tiny',boxes=[RedactionBox(page=0,x0=49,y0=60,x1=53,y1=72)],replacement='A long full replacement that cannot fit',status=ProposalStatus.ACCEPTED)];store.save(doc_id,state)
    try:
        client=TestClient(create_app(sessions_dir=store.base_dir),raise_server_exceptions=False)
        for endpoint in ['preview','export']:
            response=client.post(f'/api/v1/documents/{doc_id}/'+endpoint,json={'mode':'replace','require_all_reviewed':True})
            assert response.status_code==409 and response.json()['detail']['code']=='replacement_does_not_fit'
        assert client.get(f'/api/v1/documents/{doc_id}/export/redacted.pdf').status_code==404
    finally:get_settings.cache_clear()


def test_positive_value_check_requires_the_second_extractor(tmp_path,monkeypatch):
    from redactor.pdf.redact import VerificationResult
    path=tmp_path/'proof.pdf'
    with fitz.open() as doc:doc.new_page().insert_text((50,70),'Person 1');doc.save(path)
    monkeypatch.setattr('pdfminer.high_level.extract_text',lambda *args,**kwargs:'')
    assert not service._verify_replacements_present(path,['Person 1'],VerificationResult(True)).safe
