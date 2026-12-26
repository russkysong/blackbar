"""End-to-end DOCX export: dual output, proof verification, vault reuse.

Everything here needs a PDF proof backend (dxpdf or native is enough).
Skipped only when no backend can convert DOCX.
"""

import json
from pathlib import Path

import fitz
import pytest

import redactor.service as service
from redactor.docx.document import DocxDocument
from redactor.models import ProposalStatus
from redactor.office.convert import proof_available_for
from redactor.pseudonyms import PseudonymVault
from redactor.session.store import SessionStore

pytestmark = pytest.mark.skipif(
    not proof_available_for(".docx"),
    reason="no PDF proof backend for DOCX",
)

CORPUS_DOCX = Path(__file__).parent / "corpus" / "docx"
CORPUS_PDF = Path(__file__).parent / "corpus" / "pdf"


@pytest.fixture(autouse=True)
def isolated_vault(tmp_path, monkeypatch):
    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)
    return vault


def _setup_doc(tmp_path) -> tuple[SessionStore, str]:
    store = SessionStore(tmp_path / "sessions")
    content = (CORPUS_DOCX / "nda_contract.docx").read_bytes()
    doc_id = store.create_document("nda_contract.docx", content)
    return store, doc_id


def _accept_all(store, doc_id):
    with store.lock(doc_id):
        state = store.load(doc_id)
        state.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED})
            for p in state.proposals
        ]
        store.save(doc_id, state)
        return state


def _proof_text(path: Path) -> str:
    doc = fitz.open(path)
    try:
        return " ".join(page.get_text() for page in doc)
    finally:
        doc.close()


def test_docx_upload_builds_proof_and_meta(tmp_path):
    store, doc_id = _setup_doc(tmp_path)
    state = store.load(doc_id)
    assert state.meta.kind == "docx"
    assert state.meta.page_count >= 1
    assert store.source_proof_pdf(doc_id).is_file()
    assert "Globex Industries Inc" in _proof_text(store.source_proof_pdf(doc_id))


def test_docx_detection_finds_gt_values(tmp_path):
    store, doc_id = _setup_doc(tmp_path)
    service.run_detection(store, doc_id, mode="deterministic")
    state = store.load(doc_id)
    assert state.detection.error is None
    surfaces = {p.span.text for p in state.proposals if p.span}
    gt = json.loads((CORPUS_DOCX / "nda_contract.gt.json").read_text())
    missed = [
        v
        for v in gt["expected_redacted_values"]
        if not any(v in s or s in v for s in surfaces)
    ]
    assert not missed, f"GT values not detected: {missed}"
    # display boxes on the proof are best-effort but mostly there
    with_boxes = [p for p in state.proposals if p.boxes]
    assert len(with_boxes) >= len(state.proposals) // 2


def test_docx_export_box_mode_dual_output_verified(tmp_path):
    store, doc_id = _setup_doc(tmp_path)
    service.run_detection(store, doc_id, mode="deterministic")
    _accept_all(store, doc_id)
    out, manifest_path, result = service.export_document(store, doc_id, mode="box")
    assert result.safe

    gt = json.loads((CORPUS_DOCX / "nda_contract.gt.json").read_text())
    proof = _proof_text(out)
    censored = DocxDocument(store.censored_docx(doc_id)).text
    for value in gt["expected_redacted_values"]:
        assert value not in proof, f"{value!r} leaked into the proof"
        assert value not in censored, f"{value!r} leaked into the censored docx"
    assert "[REDACTED]" in censored

    manifest = json.loads(manifest_path.read_text())
    assert manifest["outputs"] == ["censored.docx", "redacted.pdf"]
    assert manifest["extraction_safe"] is True


def test_docx_export_replace_mode_vault_shared_with_pdf(tmp_path, isolated_vault):
    """Cross-format stability: the same surface in a DOCX and a PDF gets the
    same fake (the vault is format-agnostic)."""
    store, doc_id = _setup_doc(tmp_path)
    service.run_detection(store, doc_id, mode="deterministic")
    _accept_all(store, doc_id)
    out, _, result = service.export_document(store, doc_id, mode="replace")
    assert result.safe

    legend = json.loads(store.legend_json(doc_id).read_text())
    by_original = {r["original"]: r["replacement"] for r in legend}
    target = next(o for o in by_original if "Globex" in o)
    # the vault must hand the SAME fake to any other consumer
    again = isolated_vault.get_or_create(target, "org")
    assert again == by_original[target]
    # whitespace-normalized: the fake may line-wrap in the LO proof
    proof_norm = " ".join(_proof_text(out).split())
    assert " ".join(by_original[target].split()) in proof_norm


def test_docx_header_surface_fully_gone_when_all_accepted(tmp_path):
    """A surface accepted at every docx occurrence must be globally absent
    from the proof, even though proofs multiply header text across pages."""
    store, doc_id = _setup_doc(tmp_path)
    service.run_detection(store, doc_id, mode="deterministic")
    state = _accept_all(store, doc_id)
    surfaces = {p.span.text for p in state.proposals if p.span}
    out, _, result = service.export_document(store, doc_id, mode="box")
    assert result.safe
    proof = _proof_text(out)
    for s in surfaces:
        assert s not in proof
