"""End-to-end PPTX/XLSX export: dual output, proof + native re-read
verification, cross-format pseudonym stability. Native/dxpdf proofs are enough."""

import json
from pathlib import Path

import fitz
import pytest
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches

import redactor.service as service
from redactor.models import ProposalStatus
from redactor.office.convert import proof_available_for
from redactor.office.pptx import PptxDocument
from redactor.office.xlsx import XlsxDocument
from redactor.pseudonyms import PseudonymVault
from redactor.session.store import SessionStore

pytestmark = pytest.mark.skipif(
    not proof_available_for(".pptx"),
    reason="no PDF proof backend for Office files",
)

SENSITIVE = ["Globex Industries", "Helena Vossberg", "helena.vossberg@globex.io"]


@pytest.fixture(autouse=True)
def isolated_vault(tmp_path, monkeypatch):
    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)
    return vault


def _make_pptx(path: Path) -> None:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2))
    box.text_frame.text = "Deal with Globex Industries"
    slide.notes_slide.notes_text_frame.text = (
        "Lead: Helena Vossberg (helena.vossberg@globex.io)"
    )
    prs.save(str(path))


def _make_xlsx(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "Counterparty"
    ws["B1"] = "Globex Industries"
    ws["A2"] = "Contact"
    ws["B2"] = "Helena Vossberg"
    ws["A3"] = "Email"
    ws["B3"] = "helena.vossberg@globex.io"
    wb.save(str(path))


def _setup(tmp_path, name, maker):
    store = SessionStore(tmp_path / "sessions")
    src = tmp_path / name
    maker(src)
    doc_id = store.create_document(name, src.read_bytes())
    return store, doc_id


def _accept_all(store, doc_id):
    with store.lock(doc_id):
        state = store.load(doc_id)
        state.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED})
            for p in state.proposals
        ]
        store.save(doc_id, state)


def _proof_text(path: Path) -> str:
    doc = fitz.open(path)
    try:
        return " ".join(p.get_text() for p in doc)
    finally:
        doc.close()


@pytest.mark.parametrize(
    "name,maker,kind,reread",
    [
        ("deck.pptx", _make_pptx, "pptx", lambda p: PptxDocument(p).text),
        ("book.xlsx", _make_xlsx, "xlsx", lambda p: XlsxDocument(p).text),
    ],
)
def test_office_export_box_mode(tmp_path, name, maker, kind, reread):
    store, doc_id = _setup(tmp_path, name, maker)
    assert store.load(doc_id).meta.kind == kind
    service.run_detection(store, doc_id, mode="deterministic")
    surfaces = {p.span.text for p in store.load(doc_id).proposals if p.span}
    assert any("Globex" in s for s in surfaces)
    assert any("Vossberg" in s for s in surfaces)  # notes (pptx) / cell (xlsx)

    _accept_all(store, doc_id)
    out, manifest_path, result = service.export_document(store, doc_id, mode="box")
    assert result.safe

    proof = _proof_text(out)
    censored = reread(store.censored_office(doc_id, kind))
    for s in SENSITIVE:
        assert s not in proof, f"{s!r} leaked into the {kind} proof"
        assert s not in censored, f"{s!r} leaked into the censored {kind}"
    manifest = json.loads(manifest_path.read_text())
    assert manifest["outputs"] == [f"censored.{kind}", "redacted.pdf"]


def test_native_reread_catches_originals(tmp_path):
    """The native re-read is the backstop when a proof rendering might hide an
    original: re-opening the censored file with its own library must find it."""
    from redactor.office.service import _native_reread_leaks

    src = tmp_path / "book.xlsx"
    _make_xlsx(src)  # unredacted — stands in for a censored file with a leak
    leaks = _native_reread_leaks("xlsx", src, ["Globex Industries"])
    assert leaks and any("native re-read" in leak for leak in leaks)
    # a value genuinely absent does not trip it
    assert not _native_reread_leaks("xlsx", src, ["Nonexistent Corp"])


def test_same_fake_across_pptx_and_xlsx(tmp_path, isolated_vault):
    """The vault is format-agnostic: the same email surface gets one fake used
    by PPTX and XLSX exports alike (and any PDF/DOCX)."""
    email = "helena.vossberg@globex.io"
    fakes = []
    for name, maker, kind in [
        ("deck.pptx", _make_pptx, "pptx"),
        ("book.xlsx", _make_xlsx, "xlsx"),
    ]:
        store, doc_id = _setup(tmp_path / kind, name, maker)
        service.run_detection(store, doc_id, mode="deterministic")
        _accept_all(store, doc_id)
        service.export_document(store, doc_id, mode="replace")
        legend = json.loads(store.legend_json(doc_id).read_text())
        row = next(r for r in legend if r["original"] == email)
        fakes.append(row["replacement"])
    assert fakes[0] == fakes[1]
