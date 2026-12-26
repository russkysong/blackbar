"""Detection recall/precision gate over the labeled office corpus.

Runs the deterministic engine on each format's canonical text and checks the
GT entities are detected (recall) without flagging the negatives (precision).
No LibreOffice needed — detection is on the office text, not the proof.
"""

import json
from pathlib import Path

import pytest

from redactor.detection.engine import build_engine
from redactor.office.registry import get_format

CORPUS = Path(__file__).parent / "corpus" / "office"
CASES = [
    ("deal_deck", "pptx"),
    ("deal_summary", "xlsx"),
]


def _ner_available() -> bool:
    try:
        import spacy

        spacy.util.get_package_path("en_core_web_md")
        return True
    except Exception:
        return False


@pytest.mark.skipif(
    not (CORPUS / "deal_deck.gt.json").exists(),
    reason="office corpus missing",
)
@pytest.mark.skipif(not _ner_available(), reason="spaCy en_core_web_md not installed")
@pytest.mark.parametrize("stem,kind", CASES)
def test_office_corpus_recall_and_negatives(stem, kind):
    gt = json.loads((CORPUS / f"{stem}.gt.json").read_text())
    text = get_format(kind).read_text(CORPUS / f"{stem}.{kind}")
    spans = build_engine("deterministic").detect(text)
    found = [text[s.start : s.end] for s in spans]

    missed = [
        e["text"]
        for e in gt["expected"]
        if not any(e["text"] in f or f in e["text"] for f in found)
    ]
    assert not missed, f"{stem}: GT entities not detected: {missed}"

    # Negatives (column labels, boilerplate) must not be flagged on their own.
    wrongly = [neg for neg in gt["negatives"] if neg in found]
    assert not wrongly, f"{stem}: negatives wrongly detected: {wrongly}"


@pytest.mark.skipif(
    not (CORPUS / "deal_deck.gt.json").exists(),
    reason="office corpus missing",
)
def test_speaker_notes_and_second_sheet_are_indexed():
    """The recall hole the prior code had: notes (pptx) and extra sheets
    (xlsx) must be in the canonical text."""
    pptx_text = get_format("pptx").read_text(CORPUS / "deal_deck.pptx")
    assert "Matter No. GFC-2025-0091" in pptx_text  # speaker notes
    xlsx_text = get_format("xlsx").read_text(CORPUS / "deal_summary.xlsx")
    assert "Reviewing attorney" in xlsx_text  # second sheet
