"""Korean hybrid PDF corpus: detection + extraction-safety (runtime font embed)."""

from __future__ import annotations

import json
from pathlib import Path

import fitz
import pytest

import redactor.service as service
from redactor.detection.engine import build_engine
from redactor.evaluation import evaluate_corpus, read_canonical_text
from redactor.models import ProposalStatus
from redactor.session.store import SessionStore

_HELD_OUT = Path(__file__).parent / "corpus" / "held_out"
_MD = _HELD_OUT / "ko_hybrid_services.md"
_GT = _HELD_OUT / "ko_hybrid_services.gt.json"

_MAC_KO_FONTS = (
    "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
)


def _korean_fontfile() -> str | None:
    for path in _MAC_KO_FONTS:
        if Path(path).is_file():
            return path
    return None


@pytest.fixture
def ko_hybrid_pdf(tmp_path: Path) -> Path:
    fontfile = _korean_fontfile()
    if fontfile is None:
        pytest.skip("no system Korean font available")
    path = tmp_path / "ko_hybrid_services.pdf"
    body = _MD.read_text()
    doc = fitz.open()
    page = doc.new_page()
    page.insert_font(fontname="ko", fontfile=fontfile)
    y = 60
    for line in body.splitlines():
        if not line.strip():
            y += 14
            continue
        page.insert_text((50, y), line, fontsize=10, fontname="ko")
        y += 14
        if y > 740:
            page = doc.new_page()
            page.insert_font(fontname="ko", fontfile=fontfile)
            y = 60
    doc.save(path, garbage=4, deflate=True)
    doc.close()
    return path


def test_ko_hybrid_pdf_meets_held_out_detection_floor(ko_hybrid_pdf: Path, tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "ko_hybrid_services.pdf").write_bytes(ko_hybrid_pdf.read_bytes())
    (corpus / "ko_hybrid_services.gt.json").write_text(_GT.read_text())
    result = evaluate_corpus(corpus, build_engine("deterministic"))
    assert result.recall >= 0.85, f"recall {result.recall:.3f}"
    assert result.precision >= 0.70, f"precision {result.precision:.3f}"


def test_ko_hybrid_pdf_export_is_extraction_safe(ko_hybrid_pdf: Path, tmp_path: Path):
    gt = json.loads(_GT.read_text())
    values = [s["text"] for s in gt["spans"]]
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(ko_hybrid_pdf.name, ko_hybrid_pdf.read_bytes())
    canonical = read_canonical_text(ko_hybrid_pdf)
    accepted = [v for v in values if v in canonical]
    assert accepted, "fixture text missing GT surfaces"
    for value in accepted:
        service.redact_text_everywhere(store, doc_id, value)
    with store.lock(doc_id):
        state = store.load(doc_id)
        state.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED}) for p in state.proposals
        ]
        store.save(doc_id, state)
    out, _, result = service.export_document(
        store, doc_id, mode="box", acknowledge_scanned=True
    )
    assert result.safe and not result.leaks, result.leaks
    extracted = " ".join(page.get_text() for page in fitz.open(out))
    norm = " ".join(extracted.split()).casefold()
    leaked = [v for v in accepted if " ".join(v.split()).casefold() in norm]
    assert not leaked, leaked
