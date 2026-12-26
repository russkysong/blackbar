from pathlib import Path

import fitz
import pytest
from docx import Document
from pdfminer.high_level import extract_text

from redactor import service
from redactor.config import get_settings
from redactor.docx.document import DocxDocument
from redactor.models import Category, DocumentMeta, Proposal, ProposalStatus, RedactionBox, Source, TextSpan
from redactor.pdf.redact import apply_replacements
from redactor.session.store import DocumentState, SessionStore


def proposal(text, category, boxes, start=0):
    return Proposal(id=str(start), span=TextSpan(start=start,end=start+len(text),text=text,
        category=category,sources=[Source.MANUAL]),boxes=boxes,status=ProposalStatus.ACCEPTED)


def box(x0,y0,x1,y1):
    return RedactionBox(page=0,x0=x0,y0=y0,x1=x1,y1=y1)


def test_multibox_fake_uses_an_accepted_box_that_fits_without_expanding(tmp_path):
    source=tmp_path/'source.pdf';out=tmp_path/'out.pdf'
    with fitz.open() as pdf:
        page=pdf.new_page();page.insert_text((50,72),'A');page.insert_text((100,72),'Hidden name');page.insert_text((200,72),'Public');pdf.save(source)
    boxes=[box(49,60,54,65),box(99,59,175,76)]
    assert apply_replacements(source,[(boxes,'Jane Smith')],out)==['Jane Smith']
    with fitz.open(out) as pdf:
        assert 'Jane Smith' in pdf[0].get_text()
        assert 'Public' in pdf[0].get_text()
        assert 'Hidden name' not in pdf[0].get_text()
        assert pdf[0].search_for('Jane Smith')[0].x0>=99
    assert 'Jane Smith' in extract_text(out)


def test_labels_use_one_fitting_anchor_on_each_page_instead_of_tiny_fragments():
    boxes=[box(49,60,54,65),box(99,59,175,76)]
    state=DocumentState(meta=DocumentMeta(id='test',filename='source.pdf',page_count=1,
        page_sizes=[(612,792)],sha256='0'*64),proposals=[proposal('Example',Category.PERSON,boxes)])
    aliases=service.build_alias_map(state)
    labeled=service._labeled_boxes(state,aliases)
    assert aliases=={'Example':'Person 1'}
    assert sum(label is not None for _,label in labeled)==1
    assert next(b for b,label in labeled if label)==boxes[1]
    assert {tuple(b.model_dump().items()) for b,_ in labeled}=={tuple(b.model_dump().items()) for b in boxes}


def test_aliases_do_not_echo_any_accepted_surface_and_remain_unique():
    state=DocumentState(meta=DocumentMeta(id='test',kind='docx',filename='source.docx',page_count=1,
        page_sizes=[(612,792)],sha256='0'*64),proposals=[proposal('Address',Category.ADDRESS,[],0),proposal('on',Category.ORG,[],20)])
    aliases=service.build_alias_map(state)
    assert len(set(aliases.values()))==2
    assert all(s.casefold() not in value.casefold() for s in aliases for value in aliases.values())


@pytest.fixture
def native_settings(tmp_path,monkeypatch):
    monkeypatch.setenv('REDACTOR_PROOF_BACKENDS','native')
    monkeypatch.setenv('REDACTOR_PSEUDONYMS_PATH',str(tmp_path/'vault.json'))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def docx_case(tmp_path,text,target):
    source=tmp_path/'source.docx';doc=Document();doc.add_paragraph(text);doc.save(source)
    canonical=DocxDocument(source).text;start=canonical.index(target)
    store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(source.name,source.read_bytes())
    state=store.load(doc_id);state.proposals=[proposal(target,Category.ADDRESS,[],start)];store.save(doc_id,state)
    return store,doc_id


@pytest.mark.parametrize('mode',['label','replace'])
def test_native_docx_exact_offset_proof_handles_midword_selection(tmp_path,native_settings,mode):
    store,doc_id=docx_case(tmp_path,'Selected: firstNew York. Public: New York.','New York')
    _,_,result=service.export_document(store,doc_id,mode=mode,require_all_reviewed=True)
    assert result.safe
    text=DocxDocument(store.censored_docx(doc_id)).text
    assert 'firstNew York' not in text and 'Public: New York.' in text


@pytest.mark.parametrize('leak',['metadata: synthetic survivor','embedded-file: retained original'])
def test_exact_native_proof_never_overrides_nonpage_failures(tmp_path,native_settings,monkeypatch,leak):
    from redactor.pdf.redact import VerificationResult
    store,doc_id=docx_case(tmp_path,'Selected: Jane Doe. Public text.','Jane Doe')
    monkeypatch.setattr('redactor.pdf.redact.verify_redaction',lambda *args,**kwargs:VerificationResult(False,[leak]))
    with pytest.raises(service.ExportRefused):service.export_document(store,doc_id,require_all_reviewed=True)
    assert not store.redacted_pdf(doc_id).exists() and not store.receipt_json(doc_id).exists()


def test_label_too_wide_for_its_box_falls_back_to_a_black_box(tmp_path):
    # A label cannot be retyped shorter, so a box too small for even the
    # compact label ("P1") is drawn black instead of refusing the export.
    from fastapi.testclient import TestClient
    from redactor.api.app import create_app
    from redactor.pdf.document import PdfDocument
    from redactor.pdf.locate import locate
    source=tmp_path/'tiny.pdf'
    with fitz.open() as pdf:pdf.new_page().insert_text((50,72),'Qorvane',fontsize=3);pdf.save(source)
    with PdfDocument(source) as pdf:start=pdf.text.index('Qorvane');boxes=locate(pdf,start,start+7)
    assert boxes and all(b.y1-b.y0<4.5 for b in boxes)
    store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(source.name,source.read_bytes())
    state=store.load(doc_id);state.proposals=[proposal('Qorvane',Category.PERSON,boxes,start)];store.save(doc_id,state)
    client=TestClient(create_app(sessions_dir=store.base_dir),raise_server_exceptions=False)
    response=client.post(f'/api/v1/documents/{doc_id}/export',json={'mode':'label','require_all_reviewed':True})
    assert response.status_code==200,response.text
    with fitz.open(stream=client.get(f'/api/v1/documents/{doc_id}/export/redacted.pdf').content,filetype='pdf') as out:
        text=out[0].get_text()
    assert 'Qorvane' not in text and 'P1' not in text and 'Person' not in text


def test_native_exact_proof_refuses_a_stale_compatibility_equivalent_original(tmp_path,native_settings,monkeypatch):
    import shutil
    store,doc_id=docx_case(tmp_path,'Selected: Ａ. Public text.','Ａ')
    state=store.load(doc_id);state.proposals[0].replacement='A';store.save(doc_id,state)
    def stale(src,out):
        shutil.copyfile(store.source_proof_pdf(doc_id),out)
        return out
    monkeypatch.setattr('redactor.office.service.convert_to_pdf',stale)
    with pytest.raises(service.ExportRefused):service.export_document(store,doc_id,mode='replace',require_all_reviewed=True)
    assert not store.redacted_pdf(doc_id).exists() and not store.receipt_json(doc_id).exists()


def test_rotated_replacement_anchor_plans_in_insertion_coordinates(tmp_path):
    source=tmp_path/'rotated.pdf';output=tmp_path/'output.pdf'
    with fitz.open() as pdf:
        page=pdf.new_page(width=300,height=300);page.set_rotation(90);pdf.save(source)
    value='Jonathan Christopher Smith'
    assert apply_replacements(source,[([box(50,50,66,70)],value)],output)==[value]
    with fitz.open(output) as pdf:assert ''.join(value.split()) in ''.join(pdf[0].get_text().split())


def test_alias_suffix_advances_when_its_first_number_is_selected():
    state=DocumentState(meta=DocumentMeta(id='test',kind='docx',filename='source.docx',page_count=1,
        page_sizes=[(612,792)],sha256='0'*64),proposals=[proposal('1',Category.AMOUNT,[])])
    value=service.build_alias_map(state)['1']
    assert value and '1' not in value
