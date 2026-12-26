"""Legacy .doc support: converted to .docx on load, then the DOCX pipeline.

A .doc fixture is generated at test time from a .docx via LibreOffice
(skipped when soffice is unavailable)."""

import tempfile
from pathlib import Path

import pytest
from docx import Document

import redactor.service as service
from redactor.models import ProposalStatus
from redactor.office.convert import convert_to_pdf, soffice_available
from redactor.session.store import SessionStore

pytestmark = pytest.mark.skipif(
    not soffice_available(), reason="LibreOffice (soffice) not available"
)


def _make_doc(path: Path) -> None:
    """Build a .docx then convert it to legacy .doc via LibreOffice."""
    docx = path.with_suffix(".docx")
    d = Document()
    d.add_paragraph("This Agreement is between Globex Industries Inc. and the client.")
    d.add_paragraph("Contact: Beatrice Mwangi, b.mwangi@globex.example.")
    d.save(str(docx))
    # docx -> doc
    from redactor.office.convert import _convert

    _convert(docx, path, "doc:MS Word 97", "doc", None)


def test_doc_upload_converts_and_detects(tmp_path):
    doc = tmp_path / "agreement.doc"
    _make_doc(doc)
    assert doc.is_file() and doc.read_bytes().startswith(b"\xd0\xcf\x11\xe0")

    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("agreement.doc", doc.read_bytes())
    state = store.load(doc_id)
    # converted to docx internally; original .doc hash recorded
    assert state.meta.kind == "docx"
    assert state.meta.filename == "agreement.doc"
    assert store.source_proof_pdf(doc_id).is_file()

    service.run_detection(store, doc_id, mode="deterministic")
    surfaces = {p.span.text for p in store.load(doc_id).proposals if p.span}
    assert any("Globex" in s for s in surfaces)


def test_doc_exports_extraction_safe(tmp_path):
    import fitz

    doc = tmp_path / "agreement.doc"
    _make_doc(doc)
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("agreement.doc", doc.read_bytes())
    service.run_detection(store, doc_id, mode="deterministic")
    with store.lock(doc_id):
        s = store.load(doc_id)
        s.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED}) for p in s.proposals
        ]
        store.save(doc_id, s)
    out, _, result = service.export_document(store, doc_id, mode="box")
    assert result.safe
    # dual output: a censored .docx exists, proof has the original gone
    assert store.censored_office(doc_id, "docx").is_file()
    proof = " ".join(p.get_text() for p in fitz.open(out))
    assert "Globex Industries Inc" not in proof
