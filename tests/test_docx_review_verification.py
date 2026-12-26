"""Selected native DOCX edits must be exact without erasing unselected matches."""
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
import pytest

from redactor import service
from redactor.docx.document import DocxDocument
from redactor.models import Category,Proposal,ProposalStatus,Source,TextSpan
from redactor.office.service import _native_reread_leaks
from redactor.session.store import SessionStore


def write(path,text):
    document=Document();document.add_paragraph(text);document.save(path)


def test_expected_visible_text_allows_an_unselected_matching_occurrence(tmp_path):
    path=tmp_path/'censored.docx';write(path,'Selected: [REDACTED]. Public: Jane Doe.')
    assert not _native_reread_leaks('docx',path,['Jane Doe'],expected_text='Selected: [REDACTED]. Public: Jane Doe.')


def test_expected_visible_text_refuses_the_wrong_occurrence_even_with_correct_counts(tmp_path):
    path=tmp_path/'wrong.docx';write(path,'Selected: Jane Doe. Public: [REDACTED].')
    assert _native_reread_leaks('docx',path,['Jane Doe'],expected_text='Selected: [REDACTED]. Public: Jane Doe.')


def test_expected_visible_text_keeps_hidden_carrier_checks_strict(tmp_path):
    path=tmp_path/'carrier.docx';doc=Document();p=doc.add_paragraph('Selected: [REDACTED]. Public: Jane Doe.')
    instruction=OxmlElement('w:instrText');instruction.text='Jane Doe';p._p.append(instruction);doc.save(path)
    leaks=_native_reread_leaks('docx',path,['Jane Doe'],expected_text=DocxDocument(path).text)
    assert any('carrier survivor' in leak for leak in leaks)


@pytest.mark.parametrize('text', ['Selected: Jane Doe. Public: Jane Doe.',
                                'Selected: Jane Doe. Public: jane doe.',
                                'Selected: Jane Doe. Public: firstJane Doe.',
                                '선택: 서다은. 공개: 서다은.',
                                '선택: 서다은. 공개: 먼서다은.'])
def test_reviewed_docx_export_preserves_the_unselected_occurrence(tmp_path,monkeypatch,text):
    from redactor.config import get_settings
    monkeypatch.setenv('REDACTOR_PROOF_BACKENDS','native');monkeypatch.setenv('REDACTOR_PSEUDONYMS_PATH',str(tmp_path/'vault.json'))
    get_settings.cache_clear()
    try:
        source=tmp_path/'source.docx';write(source,text);store=SessionStore(tmp_path/'sessions')
        doc_id=store.create_document(source.name,source.read_bytes());canonical=DocxDocument(source).text
        target='Jane Doe' if 'Jane' in text else '서다은';start=canonical.index(target)
        state=store.load(doc_id);state.proposals=[Proposal(id='chosen',span=TextSpan(start=start,end=start+len(target),text=target,category=Category.PERSON,sources=[Source.MANUAL]),boxes=[],status=ProposalStatus.ACCEPTED)]
        store.save(doc_id,state)
        _,_,verification=service.export_document(store,doc_id,mode='box',require_all_reviewed=True)
        assert verification.safe
        actual=DocxDocument(store.censored_office(doc_id,'docx')).text
        expected=canonical[:start]+'[REDACTED]'+canonical[start+len(target):]
        assert ''.join(actual.split())==''.join(expected.split())
    finally:get_settings.cache_clear()


def test_expected_docx_text_handles_overlapping_selections_without_losing_context():
    from redactor.office.service import _expected_docx_text
    assert _expected_docx_text('ABCDE public',[(0,4,'[REDACTED]'),(2,5,'[REDACTED]')])=='[REDACTED][REDACTED] public'


def test_expected_docx_text_refuses_out_of_range_edits():
    from redactor.office.service import _expected_docx_text
    with pytest.raises(ValueError):_expected_docx_text('public',[(0,99,'[REDACTED]')])


def test_export_refuses_wrong_occurrence_and_destroys_partial_outputs(tmp_path,monkeypatch):
    from redactor.config import get_settings
    from redactor.docx import redact
    monkeypatch.setenv('REDACTOR_PROOF_BACKENDS','native');monkeypatch.setenv('REDACTOR_PSEUDONYMS_PATH',str(tmp_path/'vault.json'));get_settings.cache_clear()
    real_apply=redact.apply_docx_replacements
    def wrong_occurrence(src,edits,out):
        text=DocxDocument(src).text;start=text.rindex('Jane Doe')
        return real_apply(src,[(start,start+8,'[REDACTED]')],out)
    try:
        source=tmp_path/'source.docx';write(source,'Selected: Jane Doe. Public: Jane Doe.')
        store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(source.name,source.read_bytes());text=DocxDocument(source).text;start=text.index('Jane Doe')
        state=store.load(doc_id);state.proposals=[Proposal(id='chosen',span=TextSpan(start=start,end=start+8,text='Jane Doe',category=Category.PERSON,sources=[Source.MANUAL]),boxes=[],status=ProposalStatus.ACCEPTED)];store.save(doc_id,state)
        monkeypatch.setattr(redact,'apply_docx_replacements',wrong_occurrence)
        with pytest.raises(service.ExportRefused) as error:service.export_document(store,doc_id,require_all_reviewed=True)
        assert error.value.code=='verification_failed' and not store.load(doc_id).exported
        assert not store.redacted_pdf(doc_id).exists() and not store.censored_office(doc_id,'docx').exists()
        assert not store.receipt_json(doc_id).exists()
    finally:get_settings.cache_clear()


@pytest.mark.parametrize('public', ['jane doe', 'firstJane Doe'])
def test_case_variant_partial_acceptance_still_refuses_a_stale_original_proof(tmp_path,monkeypatch,public):
    import shutil
    from redactor.config import get_settings
    from redactor.office import service as office_service
    monkeypatch.setenv('REDACTOR_PROOF_BACKENDS','native');monkeypatch.setenv('REDACTOR_PSEUDONYMS_PATH',str(tmp_path/'vault.json'));get_settings.cache_clear()
    try:
        source=tmp_path/'source.docx';write(source,f'Selected: Jane Doe. Public: {public}.')
        store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(source.name,source.read_bytes());text=DocxDocument(source).text;start=text.index('Jane Doe')
        state=store.load(doc_id);state.proposals=[Proposal(id='chosen',span=TextSpan(start=start,end=start+8,text='Jane Doe',category=Category.PERSON,sources=[Source.MANUAL]),boxes=[],status=ProposalStatus.ACCEPTED)];store.save(doc_id,state)
        def stale_proof(src,out):shutil.copyfile(store.source_proof_pdf(doc_id),out);return out
        monkeypatch.setattr(office_service,'convert_to_pdf',stale_proof)
        with pytest.raises(service.ExportRefused) as error:service.export_document(store,doc_id,require_all_reviewed=True)
        assert error.value.code=='verification_failed' and not store.load(doc_id).exported
        assert not store.redacted_pdf(doc_id).exists()
    finally:get_settings.cache_clear()
