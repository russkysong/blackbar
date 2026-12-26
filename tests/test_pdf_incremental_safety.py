"""Adversarial PDF rewrite: incremental leftovers and non-incremental saves."""

from __future__ import annotations

from pathlib import Path

import fitz

from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import find_all_occurrences, locate
from redactor.pdf.redact import apply_redactions, verify_absent

_SECRET = "LEAKSECRET99"
_SAFE = "Public clause remains."


def test_incremental_update_secret_purged_by_full_rewrite(tmp_path: Path):
    """Secrets in prior incremental revisions must die under garbage=4."""
    incremental = tmp_path / "incremental.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), f"{_SAFE} Contact {_SECRET} today.")
    doc.save(incremental)
    doc.close()

    doc = fitz.open(incremental)
    doc[0].insert_text((50, 120), "Amendment notice.")
    doc.save(incremental, incremental=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    doc.close()

    raw_in = incremental.read_bytes()
    assert b"/Prev" in raw_in or raw_in.count(b"startxref") >= 2
    # Secret must still be extractable before redaction (even if compressed).
    before = "".join(page.get_text() for page in fitz.open(incremental))
    assert _SECRET in before

    out = tmp_path / "rewritten.pdf"
    boxes = []
    with PdfDocument(incremental) as pdf:
        for start, end in find_all_occurrences(pdf.text, _SECRET):
            boxes.extend(locate(pdf, start, end))
    assert boxes
    apply_redactions(incremental, boxes, out)

    result = verify_absent(out, [_SECRET])
    assert result.safe, result.leaks
    out_bytes = out.read_bytes()
    assert _SECRET.encode("utf-8") not in out_bytes
    assert _SECRET.encode("utf-16-be") not in out_bytes
    assert out_bytes.count(b"startxref") == 1
    assert b"/Prev" not in out_bytes
    remaining = "".join(page.get_text() for page in fitz.open(out))
    assert "Public" in remaining
    assert _SECRET not in remaining


def test_apply_redactions_save_flags_are_full_rewrite():
    """Lock the production save path: garbage=4 + clean, never incremental."""
    import inspect

    from redactor.pdf import redact as redact_mod

    source = inspect.getsource(redact_mod.apply_redactions)
    assert "garbage=4" in source
    assert "clean=True" in source
    assert "incremental=True" not in source
