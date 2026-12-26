"""Contract regression set: headless redact must export a clean PDF proof.

Runs the same path as ``redactor redact <docx> -o <pdf>`` (detect, accept all,
black-box export, verification on, no --replace) on two bilingual contract
tables (public SEC Exhibit 10.51, see tests/corpus/regression/README.md).

Accepted text can survive as a case-folded substring of longer tokens, which
makes export refuse the file. The test asserts the export succeeds with zero verifier leaks, and independently re-reads the PDF
proof and the censored DOCX.

Slow (about 1.5 min per document) and needs the spaCy models plus LibreOffice
for the proof, so it carries the ``regression`` marker. It is NOT deselected by
default; ``pytest -m regression`` runs only this set.
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from pathlib import Path

import fitz
import pytest
from lxml import etree

from redactor import cli
from redactor.models import Source
from redactor.session.store import SessionStore
import redactor.service as service

pytestmark = pytest.mark.regression

FIXTURES = Path(__file__).parent / "corpus" / "regression"
CASES = ["contract_en_ko", "contract_ko_en"]

# Surfaces that still extracted from these exports before 66056da.
PRE_FIX_LEAKS = [
    "상업적",
    "EMA",
    "PHI",
    "third party vendor",
    "WORK ORDER",
    "CLIENT",
]
# Every pre-fix surface except EMA (which detection proposes) is a contract
# term, selected through the watchlist so the export must still destroy it.
WATCHLIST_SURFACES = ["PHI", "상업적", "third party vendor", "WORK ORDER", "CLIENT"]
# "마케팅법" is the statute name in '약물 마케팅법 ("PDMA")'. It was accepted
# only as a false person proposal, which detection no longer makes, so it is
# checked when an accepted proposal covers it: then it must still be destroyed.
IF_ACCEPTED_LEAKS = ["마케팅법"]

_WS = re.compile(r"\s+")
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _norm(text: str) -> str:
    # Same normalization as redactor.pdf.redact._normalize (the verifier).
    return _WS.sub(" ", text).casefold().strip()


def _fitz_hits(path: Path, needle: str) -> tuple[int, int]:
    """(get_text count, search_for hit count) for needle in a fitz-readable file."""
    doc = fitz.open(path)
    try:
        text = _norm("\n".join(page.get_text() for page in doc))
        searched = sum(len(page.search_for(needle)) for page in doc)
    finally:
        doc.close()
    return text.count(_norm(needle)), searched


def _ooxml_text(path: Path) -> str:
    """Paragraph text from every XML part of a DOCX (runs joined per w:p)."""
    chunks: list[str] = []
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            if not name.endswith(".xml"):
                continue
            root = etree.fromstring(zf.read(name))
            paras = list(root.iter(f"{_W}p"))
            if paras:
                for para in paras:
                    chunks.append("".join(t.text or "" for t in para.iter(f"{_W}t")))
            else:
                chunks.append(" ".join(root.itertext()))
    return _norm("\n".join(chunks))


@pytest.mark.parametrize("stem", CASES)
def test_contract_headless_redact_exports_without_leaks(stem, tmp_path, monkeypatch, capsys):
    src = FIXTURES / f"{stem}.docx"
    assert src.is_file(), f"missing fixture {src}"
    work = tmp_path / src.name
    shutil.copyfile(src, work)
    out_pdf = tmp_path / f"{stem}_redacted.pdf"
    censored = out_pdf.with_suffix(".censored.docx")
    receipt = out_pdf.with_suffix(".receipt.json")

    # The surfaces this regression checks are contract terms, not names, so
    # detection does not propose them. They are selected deliberately through
    # the watchlist, which keeps the destruction check below unconditional.
    monkeypatch.setattr(SessionStore, "load_watchlist", lambda self: list(WATCHLIST_SURFACES))

    # Observe (do not alter) the export the CLI performs.
    seen: dict[str, object] = {}
    real_export = service.export_document

    def spy_export(*args, **kwargs):
        selected = args[0].load(args[1]).proposals
        assert any(p.span and p.span.text.casefold() == "phi"
                   and Source.WATCHLIST in p.span.sources
                   and p.status.value == "accepted" for p in selected)
        seen["mode"] = kwargs.get("mode")
        seen["accepted"] = [_norm(p.span.text) for p in selected
                            if p.span and p.status.value == "accepted"]
        try:
            result = real_export(*args, **kwargs)
        except service.ExportRefused as exc:
            seen["refused"] = exc
            raise
        seen["result"] = result[2]
        return result

    monkeypatch.setattr(service, "export_document", spy_export)

    rc = cli.main(["redact", str(work), "-o", str(out_pdf)])
    captured = capsys.readouterr()

    accepted = re.search(r"proposals accepted: (\d+)", captured.out)
    refused = seen.get("refused")
    result = seen.get("result")
    leaks = list(refused.leaks) if refused is not None else list(getattr(result, "leaks", []))
    with capsys.disabled():
        print(
            f"\n[regress] {stem}: rc={rc} "
            f"proposals_accepted={accepted.group(1) if accepted else '?'} "
            f"export={'refused:' + refused.code if refused is not None else 'ok'} "
            f"extraction_safe={getattr(result, 'safe', None)} leaks={len(leaks)}"
        )
        for leak in leaks[:25]:
            print(f"[regress] {stem}: LEAK {leak}")
        if len(leaks) > 25:
            print(f"[regress] {stem}: ... {len(leaks) - 25} more leak line(s)")

    assert seen.get("mode") == "box", "headless redact must use black-box export"
    assert refused is None, (
        f"export refused [{refused.code}] with {len(leaks)} leak(s): {leaks[:10]}"
        if refused is not None
        else ""
    )
    assert rc == 0, captured.err[-2000:]
    assert result is not None and result.safe is True
    assert leaks == []
    assert "extraction-safe: True" in captured.out
    assert out_pdf.is_file() and out_pdf.stat().st_size > 0
    assert censored.is_file() and censored.stat().st_size > 0
    assert json.loads(receipt.read_text())["extraction_safe"] is True

    # Independent re-read, outside the verifier.
    source_text = _ooxml_text(src)
    censored_text = _ooxml_text(censored)
    survivors: list[str] = []
    accepted_surfaces = seen.get("accepted", [])
    checked = PRE_FIX_LEAKS + [n for n in IF_ACCEPTED_LEAKS
                               if any(_norm(n) in surface for surface in accepted_surfaces)]
    for needle in checked:
        # The check means nothing unless the input really contains the surface.
        assert _norm(needle) in source_text, f"fixture lacks {needle!r}"
        for path in (out_pdf, censored):
            text_hits, search_hits = _fitz_hits(path, needle)
            if text_hits:
                survivors.append(f"{path.name} get_text: {needle!r} x{text_hits}")
            if search_hits:
                survivors.append(f"{path.name} search_for: {needle!r} x{search_hits}")
        if _norm(needle) in censored_text:
            survivors.append(f"{censored.name} OOXML text: {needle!r}")
    assert survivors == [], survivors
