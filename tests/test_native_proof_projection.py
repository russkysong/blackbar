from pathlib import Path
import shutil

import fitz
from docx import Document
from pdfminer.high_level import extract_text
import pytest

from redactor.office import convert


def compact(text):
    return ''.join(text.split())


def test_native_proof_displays_missing_glyph_codes_and_keeps_ordinary_text(tmp_path):
    out=tmp_path/'proof.pdf'
    convert.write_native_proof_pdf('공개 계약 Public \uf000 end.',out)
    with fitz.open(out) as pdf:actual=''.join(p.get_text() for p in pdf)
    assert compact(actual)==compact('공개 계약 Public [U+F000] end.')
    assert compact(extract_text(out))==compact('공개 계약 Public [U+F000] end.')


def test_native_proof_keeps_characters_available_in_renderer_fallback_fonts(tmp_path):
    import unicodedata
    out=tmp_path/'fallback.pdf';convert.write_native_proof_pdf('Public \u2024 \u274d end.',out)
    with fitz.open(out) as doc:actual=''.join(p.get_text() for p in doc)
    assert compact(unicodedata.normalize('NFKC',actual))==compact('Public . \u274d end.')
    assert compact(unicodedata.normalize('NFKC',extract_text(out)))==compact('Public . \u274d end.')


def test_reviewed_docx_preserves_native_missing_glyph_and_discloses_count(tmp_path,monkeypatch):
    from redactor import service
    from redactor.config import get_settings
    from redactor.models import Category,Proposal,ProposalStatus,Source,TextSpan
    from redactor.docx.document import DocxDocument
    from redactor.session.store import SessionStore
    import json
    monkeypatch.setenv('REDACTOR_PROOF_BACKENDS','native');get_settings.cache_clear()
    try:
        path=tmp_path/'source.docx';doc=Document();doc.add_paragraph('Secret: Jane Doe. Public \uf000 clause.');doc.save(path)
        store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(path.name,path.read_bytes())
        assert any('Unicode' in note for note in store.load(doc_id).detection.warnings)
        text=DocxDocument(path).text;start=text.index('Jane Doe');state=store.load(doc_id)
        state.proposals=[Proposal(id='chosen',span=TextSpan(start=start,end=start+8,text='Jane Doe',category=Category.PERSON,sources=[Source.MANUAL]),boxes=[],status=ProposalStatus.ACCEPTED)];store.save(doc_id,state)
        _,manifest,result=service.export_document(store,doc_id,require_all_reviewed=True)
        assert result.safe and '\uf000' in DocxDocument(store.censored_office(doc_id,'docx')).text
        notes=json.loads(manifest.read_text())['notes']
        assert any('1' in note and 'Unicode' in note for note in notes)
        assert any('1' in note and 'Unicode' in note for note in store.load(doc_id).detection.warnings)
        receipt=store.receipt_json(doc_id).read_text();assert 'Jane Doe' not in receipt and '\\uf000' not in receipt
    finally:get_settings.cache_clear()


def test_stale_native_proof_cannot_hide_an_accepted_private_use_character(tmp_path,monkeypatch):
    from redactor import service
    from redactor.config import get_settings
    from redactor.docx.document import DocxDocument
    from redactor.models import Category,Proposal,ProposalStatus,Source,TextSpan
    from redactor.office import service as office
    from redactor.session.store import SessionStore
    monkeypatch.setenv('REDACTOR_PROOF_BACKENDS','native');get_settings.cache_clear()
    try:
        path=tmp_path/'source.docx';doc=Document();doc.add_paragraph('Selected \uf000. Public clause.');doc.save(path)
        store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(path.name,path.read_bytes());text=DocxDocument(path).text;start=text.index('\uf000')
        state=store.load(doc_id);state.proposals=[Proposal(id='chosen',span=TextSpan(start=start,end=start+1,text='\uf000',category=Category.OTHER,sources=[Source.MANUAL]),boxes=[],status=ProposalStatus.ACCEPTED)];store.save(doc_id,state)
        def stale(src,out):shutil.copyfile(store.source_proof_pdf(doc_id),out);return out
        monkeypatch.setattr(office,'convert_to_pdf',stale)
        with pytest.raises(service.ExportRefused):service.export_document(store,doc_id,require_all_reviewed=True)
        assert not store.load(doc_id).exported and not store.redacted_pdf(doc_id).exists()
    finally:get_settings.cache_clear()


def test_removed_missing_glyph_does_not_leave_a_false_output_substitution_warning(tmp_path,monkeypatch):
    import json
    from redactor import service
    from redactor.config import get_settings
    from redactor.docx.document import DocxDocument
    from redactor.models import Category,Proposal,ProposalStatus,Source,TextSpan
    from redactor.session.store import SessionStore
    monkeypatch.setenv('REDACTOR_PROOF_BACKENDS','native');get_settings.cache_clear()
    try:
        path=tmp_path/'source.docx';doc=Document();doc.add_paragraph('Selected \uf000. Public clause.');doc.save(path)
        store=SessionStore(tmp_path/'sessions');doc_id=store.create_document(path.name,path.read_bytes());text=DocxDocument(path).text;start=text.index('\uf000')
        state=store.load(doc_id);state.proposals=[Proposal(id='chosen',span=TextSpan(start=start,end=start+1,text='\uf000',category=Category.OTHER,sources=[Source.MANUAL]),boxes=[],status=ProposalStatus.ACCEPTED)];store.save(doc_id,state)
        _,manifest,result=service.export_document(store,doc_id,require_all_reviewed=True)
        assert result.safe
        assert not any('Unicode codes' in note for note in json.loads(manifest.read_text())['notes'])
        assert not any('Unicode codes' in note for note in store.load(doc_id).detection.warnings)
    finally:get_settings.cache_clear()
