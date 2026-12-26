"""Robust matching for machine-wide watchlist and search-and-redact terms.

Watchlist and search-and-redact hits must be reliable across formats: PDF text
layers, Office XML, HTML/Markdown canonical text, and OCR'd image text all
feed the same matcher.

Compared to plain ``find_all_occurrences`` (used for offset evaluation of
exact detected surfaces):
- case-insensitive
- Unicode folded (fullwidth, dash/apostrophe variants, zero-width / soft hyphens)
- flexible whitespace *and* dashes between phrase/identifier tokens (line
  wraps, tabs, ``Holdings-LLC``, OCR turning ``ACM-2025-0042`` into
  ``ACM 2025 0042``)
- whole-term boundaries so short seeds like ``Ann`` do not hit ``Anniversary``,
  while Korean particles after a Hangul term still match

Identifier-shaped queries keep intentional structure: hyphen/digit segments
must appear in order with only separator gaps — not arbitrary fuzzy digit
edits (those stay on the OCR checksum recovery path).
"""

from __future__ import annotations

import re

from redactor.detection.unicode_fold import fold_for_detection, remap_spans
from redactor.models import Category, Source, TextSpan

# Trailing Korean case / adverbial particles. Longer forms first so
# alternation prefers 으로부터 over 으로, 부터/까지 for date ranges, etc.
# Keep in sync with engine surname propagation where overlap exists.
_KO_PARTICLES = (
    "에게서|으로부터|으로서|부터|까지|으로|에게|에서|이나|이며|이고|이는|"
    "한테|께서|처럼|같이|보다|마다|은|는|이|가|을|를|의|과|와|로|에|도|만|께"
)
# After a matched particle, allow EOS / non-word OR a short predicative ending
# so "2026년 12월 31일까지다" still matches the date term (까지 + 다).
_AFTER_PARTICLE = r"(?=$|[^\w]|(?:다|요|며|고|서|니|면|지)(?=$|[^\w]))"

# Separators allowed between tokens of a multi-word / hyphenated term.
# Includes dashes so wraps and OCR that replace ``-`` with space still match.
_TOKEN_GAP = r"[\s\f\-]+"

# Split needles on whitespace *or* hyphens so identifier segments participate
# in the same gap-tolerant phrase matching as multi-word counsel terms.
_TERM_SPLIT = re.compile(r"[\s\-]+")


# Latin and Cyrillic letters that look the same. Bilingual drafts mix them
# inside one word ("CОК" with a Latin C), so a term matches either spelling.
_HOMOGLYPH_PAIRS = "AА BВ EЕ KК MМ HН OО PР CС TТ XХ aа eе oо pр cс yу xх"
_HOMOGLYPHS: dict[str, str] = {}
for _pair in _HOMOGLYPH_PAIRS.split():
    _HOMOGLYPHS[_pair[0]] = _HOMOGLYPHS[_pair[1]] = f"[{_pair}]"


def _token_pattern(token: str) -> str:
    return "".join(_HOMOGLYPHS.get(ch) or re.escape(ch) for ch in token)


def _term_pattern(folded_term: str) -> re.Pattern[str] | None:
    tokens = [tok for tok in _TERM_SPLIT.split(folded_term) if tok]
    if not tokens:
        return None
    # Punctuation closing an inner token tolerates OCR noise: a scan read
    # "Anapass, Inc." as "Anapass;, Inc." and the repeat went unredacted.
    def inner(tok: str) -> str:
        core = tok.rstrip(",;:.")
        if not core or core == tok and not tok[-1:].isalnum():
            return _token_pattern(tok)
        return _token_pattern(core) + r"[,;:.'’]{0,3}"

    body = _TOKEN_GAP.join(
        [inner(tok) for tok in tokens[:-1]] + [_token_pattern(tokens[-1])]
    )
    # Left: not mid-word. Right: end / non-word / Korean particle.
    pattern = (
        rf"(?<!\w)(?:{body})"
        rf"(?=$|[^\w]|(?:{_KO_PARTICLES}){_AFTER_PARTICLE})"
    )
    return re.compile(pattern, re.IGNORECASE | re.UNICODE)


def _hits_in_folded(
    folded_text: str,
    offset_map,
    source_text: str,
    term: str,
) -> list[tuple[int, int]]:
    """Match one term against an already-folded document string."""
    term = term.strip()
    if not term:
        return []
    folded_term, _ = fold_for_detection(term)
    needle = folded_term if folded_term else term
    compiled = _term_pattern(needle)
    if compiled is None:
        return []

    hits = [(m.start(), m.end()) for m in compiled.finditer(folded_text)]
    if not hits:
        return []
    if not offset_map and "\f" not in folded_text:
        return hits

    remapped = remap_spans(
        [
            TextSpan(
                start=s,
                end=e,
                text=folded_text[s:e],
                category=Category.OTHER,
                confidence=1.0,
                sources=[Source.WATCHLIST],
            )
            for s, e in hits
        ],
        offset_map,
        source_text,
    )
    return [(span.start, span.end) for span in remapped]


def find_term_occurrences(text: str, term: str) -> list[tuple[int, int]]:
    """All (start, end) hits for one deliberate term in *source* ``text``.

    Shared by watchlist detection and search-and-redact so counsel-typed
    needles get the same robust matching.
    """
    folded_text, offset_map = fold_for_detection(text)
    return _hits_in_folded(folded_text, offset_map, text, term)


def find_watchlist_occurrences(text: str, term: str) -> list[tuple[int, int]]:
    """Alias for :func:`find_term_occurrences` (watchlist call sites)."""
    return find_term_occurrences(text, term)


def watchlist_spans(text: str, terms: list[str]) -> list[TextSpan]:
    """Every occurrence of every watchlist term, as ``WATCHLIST`` spans.

    Folds the document text once per batch, then matches each term against
    that folded view (terms themselves are short and still folded per needle).
    """
    if not terms:
        return []
    folded_text, offset_map = fold_for_detection(text)
    spans: list[TextSpan] = []
    seen: set[tuple[int, int]] = set()
    for term in terms:
        for start, end in _hits_in_folded(folded_text, offset_map, text, term):
            key = (start, end)
            if key in seen or start >= end:
                continue
            seen.add(key)
            spans.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=text[start:end],
                    category=Category.OTHER,
                    confidence=1.0,
                    sources=[Source.WATCHLIST],
                )
            )
    return spans
