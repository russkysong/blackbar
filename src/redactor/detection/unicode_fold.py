"""Length-aware Unicode folding for detection (bypass hardening).

Folds fullwidth digits/letters, dash variants, and typographic apostrophes to
ASCII, strips zero-width and control invisibles, collapses OCR digit-spacing
holes inside identifier runs, and remaps span offsets back to the source.
Adapted from the MIT-licensed ``unicode_norm`` folding policy; kept
intentionally smaller — no Latin digit-homoglyph folding.
"""

from __future__ import annotations

import re
import unicodedata

from redactor.models import TextSpan

# Keep formfeeds: page-local evidence and span validation depend on them.
_INVISIBLE = re.compile(
    r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f"
    r"\u00AD\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]"
)

_DASH_CHARS = (
    "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\uFE58\uFE63\uFF0D"
)

# Typographic / modifier apostrophes → ASCII so O’Brien matches O'Brien.
# (NFKC does not fold U+2019 to U+0027.)
_APOSTROPHE_CHARS = (
    "\u2018\u2019\u201B\u2032\u02BC\u02B9"
)

# Digit runs with single spaces/dots between digits (PDF form cells / OCR holes).
# Only collapse when 10–16 digits and ≥4 single-spaced digit signatures so
# prose like "버전 1 5 2" is untouched.
_SPACED_NUM_REGION = re.compile(
    r"(?<![0-9A-Za-z])[0-9](?:[ .\-]{0,3}[0-9]){8,}(?![0-9A-Za-z])"
)
_SINGLE_SPACED_DIGIT = re.compile(r"(?<=[ ])[0-9](?=[ ])")


def _spaced_collapse_positions(text: str) -> set[int]:
    drop: set[int] = set()
    for match in _SPACED_NUM_REGION.finditer(text):
        region = match.group(0)
        digits = sum(ch.isdigit() for ch in region)
        if not (10 <= digits <= 16):
            continue
        padded = f" {region} "
        if len(_SINGLE_SPACED_DIGIT.findall(padded)) < 4:
            continue
        base = match.start()
        for i, ch in enumerate(region):
            if ch == " ":
                drop.add(base + i)
    return drop


def _fold_char(ch: str) -> str:
    if ch in _DASH_CHARS:
        return "-"
    if ch in _APOSTROPHE_CHARS:
        return "'"
    if "\uFF01" <= ch <= "\uFF5E":
        return chr(ord(ch) - 0xFEE0)
    folded = unicodedata.normalize("NFKC", ch)
    if len(folded) == 1:
        return folded
    return folded[0] if folded else ""


def needs_fold(text: str) -> bool:
    if _INVISIBLE.search(text) or _spaced_collapse_positions(text):
        return True
    for ch in set(text):
        if ch in _DASH_CHARS or ch in _APOSTROPHE_CHARS or "\uFF01" <= ch <= "\uFF5E":
            return True
        if not unicodedata.is_normalized("NFKC", ch):
            return True
    return False


def fold_for_detection(text: str) -> tuple[str, list[int]]:
    """Return ``(folded, offset_map)`` where ``offset_map[i]`` is the source
    index of ``folded[i]``. Empty ``offset_map`` means ``folded is text``."""
    if not needs_fold(text):
        return text, []

    drop_spaces = _spaced_collapse_positions(text)
    out: list[str] = []
    omap: list[int] = []
    for i, ch in enumerate(text):
        if _INVISIBLE.match(ch):
            continue
        if ch == " " and i in drop_spaces:
            continue
        # ㈜ is the company mark "(주)". Keeping only the first NFKC character
        # left a bare "(" and the trustee name was no longer a company.
        if ch == "㈜":
            for out_ch in "(주)":
                out.append(out_ch)
                omap.append(i)
            continue
        fc = _fold_char(ch)
        if not fc:
            continue
        out.append(fc)
        omap.append(i)
    return "".join(out), omap


def remap_spans(spans: list[TextSpan], offset_map: list[int], source: str) -> list[TextSpan]:
    """Map spans detected on a folded string back onto ``source``."""
    if not offset_map and "\f" not in source:
        return spans
    source_indices = offset_map or range(len(source))
    n = len(source_indices)
    remapped: list[TextSpan] = []
    for span in spans:
        start = source_indices[span.start] if span.start < n else span.start
        if span.end < n:
            end = source_indices[span.end]
        elif span.end == n:
            end = len(source)
        else:
            end = span.end
        if start >= end:
            continue
        piece = source[start:end]
        break_at = piece.find("\f")
        if break_at >= 0:
            # A page break inside the match glued two pages ("BLANK\\fFIN").
            # A trailing page break after an email is not part of the address.
            if piece[break_at + 1 :].strip("\f"):
                continue
            end = start + break_at
            if start >= end:
                continue
        remapped.append(
            span.model_copy(update={"start": start, "end": end, "text": source[start:end]})
        )
    return remapped
