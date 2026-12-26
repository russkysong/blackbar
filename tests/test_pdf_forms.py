"""PDF AcroForm / XFA export refusal."""

from pathlib import Path

import fitz
import pytest

import redactor.service as service
from redactor.models import ProposalStatus
from redactor.pdf.forms import pdf_has_xfa, scan_form_field_leaks
from redactor.service import ExportRefused
from redactor.session.store import SessionStore


def _form_pdf(path: Path, field_value: str) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), "Public body text remains visible.")
    widget = fitz.Widget()
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.field_name = "party_name"
    widget.field_value = field_value
    widget.rect = fitz.Rect(50, 100, 300, 120)
    page.add_widget(widget)
    doc.save(path)
    doc.close()


def test_scan_form_field_leaks_finds_accepted_value(tmp_path: Path):
    path = tmp_path / "form.pdf"
    _form_pdf(path, "Margaret Ellison")
    leaks = scan_form_field_leaks(path, ["Margaret Ellison"])
    assert leaks
    assert any("form field" in leak for leak in leaks)


def test_export_refuses_acroform_with_accepted_literal(tmp_path: Path):
    path = tmp_path / "form.pdf"
    _form_pdf(path, "Margaret Ellison")
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(path.name, path.read_bytes())
    service.redact_text_everywhere(store, doc_id, "Margaret Ellison")
    with store.lock(doc_id):
        state = store.load(doc_id)
        state.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED})
            for p in state.proposals
        ]
        store.save(doc_id, state)

    with pytest.raises(ExportRefused) as exc:
        service.export_document(store, doc_id, mode="box")
    assert exc.value.code == "pdf_form_fields"
    assert exc.value.leaks


def test_export_allows_unrelated_form_fields(tmp_path: Path):
    path = tmp_path / "form.pdf"
    _form_pdf(path, "unrelated placeholder")
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(path.name, path.read_bytes())
    service.redact_text_everywhere(store, doc_id, "Public body")
    with store.lock(doc_id):
        state = store.load(doc_id)
        state.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED})
            for p in state.proposals
        ]
        store.save(doc_id, state)

    out, _, result = service.export_document(store, doc_id, mode="box")
    assert result.safe
    assert out.is_file()
    assert not pdf_has_xfa(path)
