"""Accepted surfaces must be unextractable even inside a longer token."""

import fitz

from redactor.office.service import _residual_casefold_edits
from redactor.pdf.redact import _cluster_search_rects


def test_residual_burn_covers_casefolded_substring_not_rejected_span():
    text = "The EMA remains on file. Rejected EMA stays."
    first = text.index("EMA")
    embedded = text.casefold().index("ema", first + 3)
    rejected = text.index("EMA", first + 3)
    edits = [(first, first + 3, "[REDACTED]")]
    extra = _residual_casefold_edits(text, edits, ["EMA"], [(rejected, rejected + 3)])
    covered = {(start, end) for start, end, _ in extra}
    assert (embedded, embedded + 3) in covered
    assert text[embedded:embedded + 3].casefold() == "ema"
    assert (rejected, rejected + 3) not in covered


def test_search_fragments_count_as_one_hit_and_real_gaps_do_not():
    fragments = [
        fitz.Rect(10, 10, 17.4, 20),
        fitz.Rect(19.4, 10, 26.8, 20),
        fitz.Rect(28.8, 10, 36.2, 20),
    ]
    assert len(_cluster_search_rects(fragments)) == 1
    separate = [
        fitz.Rect(10, 10, 25, 20),
        fitz.Rect(30, 10, 45, 20),
    ]
    assert len(_cluster_search_rects(separate)) == 2
