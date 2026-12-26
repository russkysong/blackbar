"""Find a term whose letters are interrupted by line breaks, hyphens or spacing.

The watchlist matcher treats a term as whole words. A reader does not: "설윤⏎재",
"설 윤 재" and "Lock-⏎wood" still show the name. This search compares letters and
digits only, then checks that what lies between them is a layout break.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from itertools import pairwise

_BREAK = re.compile(r"[\r\n\x0b\x85\u2028\u2029]")
# Layout, not content: white space, hyphens of every kind, invisible characters.
_LAYOUT = re.compile(r"[\s\-\u00ad\u2010-\u2015\u2212\ufe58\ufe63\uff0d\u200b-\u200f\u2060-\u206f\ufeff]")
_MAX_GAP = 12
_NUMBER_MARKS = str.maketrans("", "", ".()/·")
_KO_FOLLOWER = re.compile(
    r"\s?(?:[은는이가을를의과와도만로에께]|에게|에서|으로|까지|부터|이다|이며|이고|입니다|라고|"
    r"씨|님|대표|이사|위원|감사|사장|회장|부장|차장|과장|팀장|실장|원장|교수|변호사|및|등)")
_KO_TITLE_BEFORE = re.compile(r"(?:대표|이사|위원|감사|사장|회장|부장|차장|과장|팀장|실장|원장|교수|변호사)$")


def is_cjk(ch: str) -> bool:
    return "\u3040" <= ch <= "\u9fff" or "\uac00" <= ch <= "\ud7a3"


@lru_cache(maxsize=4)
def letters_of(text: str) -> tuple[str, tuple[int, ...]]:
    """Case-folded letters and digits of ``text``, and the source index of each."""
    letters: list[str] = []
    at: list[int] = []
    for i, ch in enumerate(text):
        for piece in unicodedata.normalize("NFKC", ch).casefold():
            if piece.isalnum():
                letters.append(piece)
                at.append(i)
    return "".join(letters), tuple(at)


def _gaps(text: str, at: tuple[int, ...]) -> list[str]:
    return [text[a + 1:b] for a, b in pairwise(at)]


def _same_script(a: str, b: str) -> bool:
    return is_cjk(a) == is_cjk(b)


def _is_break_of(gaps: list[str], own: list[str], wanted: str) -> bool:
    """True when the gaps are only layout that interrupts the term's own form."""
    digits = wanted.isdigit()
    interrupted = False
    inside: list[str] = []  # gaps within one unspaced Latin or digit run of the term
    for k, (gap, expected) in enumerate(zip(gaps, own)):
        if len(gap) > _MAX_GAP or "\f" in gap:
            return False
        marks, expected_marks = _LAYOUT.sub("", gap), _LAYOUT.sub("", expected)
        if digits and len(wanted) >= 9:
            marks, expected_marks = marks.translate(_NUMBER_MARKS), ""
        if marks not in ("", expected_marks):
            return False
        interrupted |= gap != expected
        if not expected and not is_cjk(wanted[k]) and not is_cjk(wanted[k + 1]):
            inside.append(gap)
    if not interrupted:
        return False
    # "Forall" is not "for all": inside a word only a line break or letter-by-letter
    # spacing counts. Long numbers are often grouped with spaces.
    if any(inside) and not all(inside) and not (digits and len(wanted) >= 8):
        return all(_BREAK.search(gap) for gap in inside if gap)
    return True


def _stands_alone(text: str, start: int, end: int, wanted: str, gaps: list[str]) -> bool:
    before, after = text[start - 1:start], text[end:end + 1]
    line_only = all(_BREAK.search(g) for g in gaps if g)
    cjk = is_cjk(wanted[0]) and is_cjk(wanted[-1])
    if cjk and len(wanted) >= 3 and line_only and any(gaps):
        return True
    if before.isalnum() and _same_script(before, wanted[0]):
        return False
    if cjk and len(wanted) == 2 and not line_only:
        # Two spaced syllables are usually ordinary words, except filled into a form.
        head = text[:start].rstrip(" \t")
        tail = text[end:].lstrip(" \t")
        return (not head or head[-1] in ":：(\n") and (not tail or tail[0] in "(),\n")
    if not after.isalnum() or not _same_script(after, wanted[-1]):
        return True
    return cjk and bool(_KO_FOLLOWER.match(text, end))


def _joined_to_title(text: str, start: int, end: int, wanted: str) -> bool:
    """A Korean name written without a space beside its title: "설윤재씨", "대표이사설윤재"."""
    if len(wanted) < 3 or not all(map(is_cjk, wanted)):
        return False
    before = bool(_KO_TITLE_BEFORE.search(text[max(0, start - 4):start]))
    after = text[end:end + 1]
    follower = after.isalnum() and bool(_KO_FOLLOWER.match(text, end))
    return (before or not text[start - 1:start].isalnum()) and (follower or before and not after.isalnum())


def find_broken_occurrences(text: str, term: str) -> list[tuple[int, int]]:
    """(start, end) of every copy of ``term`` that a whole-word search passes over.

    Copies interrupted by layout, and Korean names joined to a title. Plain copies
    are left out, except where a particle follows; ``find_every_form`` merges those.
    """
    term = term.strip()
    wanted, own_at = letters_of(term)
    shortest = 2 if any(map(is_cjk, wanted)) else 6 if wanted.isdigit() else 4
    if len(wanted) < shortest:
        return []
    letters, at = letters_of(text)
    own = _gaps(term, own_at)
    hits: list[tuple[int, int]] = []
    pos = letters.find(wanted)
    while pos >= 0:
        here = at[pos:pos + len(wanted)]
        start, end = here[0], here[-1] + 1
        gaps = _gaps(text, here)
        if (_is_break_of(gaps, own, wanted) and _stands_alone(text, start, end, wanted, gaps)
                or gaps == own and _joined_to_title(text, start, end, wanted)):
            hits.append((start, end))
            pos = letters.find(wanted, pos + len(wanted))
        else:
            pos = letters.find(wanted, pos + 1)
    return hits


def find_every_form(text: str, term: str) -> list[tuple[int, int]]:
    """Whole and interrupted copies of ``term``, in order and without overlaps."""
    from redactor.detection.watchlist import find_term_occurrences

    whole = find_term_occurrences(text, term)
    broken = [(s, e) for s, e in find_broken_occurrences(text, term)
              if not any(s < end and start < e for start, end in whole)]
    return sorted(whole + broken)
