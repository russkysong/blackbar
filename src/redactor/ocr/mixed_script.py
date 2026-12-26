"""Latin text and numbers on Korean pages.

Tesseract's Korean model has almost no Latin letters: it reads an email address
as digits and stray jamo. Its Korean+English model reads most addresses but turns
some Korean words into capitals. This takes each spot from the reading that got
it, and finds the spots neither got, to be read once more as English alone.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from redactor.ocr.engine import OcrWord

# Correct syllables score about 0.9; jamo and syllables made of Latin letters stay below this.
_SURE = 0.75
# Narrowest space between words, as a share of the line height.
_SPACE = 0.17
_HANGUL = re.compile("[가-힣]")
_LATIN = re.compile("[A-Za-z]{2}")
_ADDRESS = re.compile(r"([A-Za-z0-9][\w.+-]*)@[A-Za-z0-9-]+\.[A-Za-z]{2}", re.ASCII)
_AFTER_ADDRESS = re.compile(r"(@[A-Za-z0-9-]+(?:\.[A-Za-z]{2,})+)[0-9'’‘]+\.?$")


def _same_spot(a: OcrWord, b: OcrWord) -> bool:
    across = min(a.x1, b.x1) - max(a.x0, b.x0)
    down = min(a.y1, b.y1) - max(a.y0, b.y0)
    return (across > 0.3 * min(a.x1 - a.x0, b.x1 - b.x0)
            and down > 0.4 * min(a.y1 - a.y0, b.y1 - b.y0))


def _spots(korean: list[OcrWord], mixed: list[OcrWord]) -> list[tuple[list[int], list[int]]]:
    """Word numbers that cover the same ink in the two readings."""
    touching = [[k for k, word in enumerate(korean) if _same_spot(word, other)] for other in mixed]
    spots: list[tuple[set[int], set[int]]] = []
    for m, ks in enumerate(touching):
        if not ks:
            continue
        joined = (set(ks), {m})
        apart = []
        for spot in spots:
            if spot[0] & joined[0]:
                joined = (spot[0] | joined[0], spot[1] | joined[1])
            else:
                apart.append(spot)
        spots = [*apart, joined]
    return [(sorted(ks), sorted(ms)) for ks, ms in spots]


def _hangul(words: list[OcrWord], sure: float = 0.0) -> str:
    return "".join(c for w in words if w.confidence >= sure for c in _HANGUL.findall(w.text))


def _confidence(words: list[OcrWord]) -> float:
    return sum(w.confidence for w in words) / len(words)


def _mixed_is_better(korean: list[OcrWord], mixed: list[OcrWord]) -> bool:
    if len({(w.block, w.line) for w in korean}) > 1:
        return False
    text = "".join(w.text for w in mixed)
    if not _LATIN.search(text) and _hangul(korean):
        return False
    # An ending glued to an address (…@example.com으로) must survive in both readings.
    return (_hangul(korean, _SURE) in _hangul(mixed)
            and _confidence(mixed) > _confidence(korean))


def combine_readings(korean: list[OcrWord], mixed: list[OcrWord]) -> list[OcrWord]:
    """The Korean reading, with Latin text and numbers from the Korean+English one."""
    swapped: dict[int, list[OcrWord]] = {}
    dropped: set[int] = set()
    for ks, ms in _spots(korean, mixed):
        old, new = [korean[k] for k in ks], [mixed[m] for m in ms]
        if "".join(w.text for w in old) == "".join(w.text for w in new) or not _mixed_is_better(old, new):
            continue
        # Lines are numbered per reading; keep the Korean one's so the words stay in their line.
        swapped[ks[0]] = [replace(w, block=old[0].block, line=old[0].line) for w in new]
        dropped.update(ks)
    out: list[OcrWord] = []
    for k, word in enumerate(korean):
        out.extend(swapped.get(k, []))
        if k not in dropped:
            out.append(word)
    return out


def _likely_korean(word: OcrWord) -> bool:
    return word.confidence >= 0.4 and all(_HANGUL.match(c) for c in word.text)


def unsure_runs(words: list[OcrWord]) -> list[list[int]]:
    """Neighbouring words on a line, free of certain Korean, with a doubtful one among them."""
    runs: list[list[int]] = [[]]
    for i, word in enumerate(words):
        if word.confidence >= _SURE and _HANGUL.search(word.text):
            runs.append([])
            continue
        if runs[-1]:
            last = words[runs[-1][-1]]
            if ((last.block, last.line) != (word.block, word.line) or word.x0 < last.x0
                    or word.x0 - last.x1 > word.y1 - word.y0):
                runs.append([])
        runs[-1].append(i)
    for run in runs:
        for end in (0, -1):
            while run and _likely_korean(words[run[end]]):
                run.pop(end)
    return [run for run in runs if any(words[i].confidence < _SURE for i in run)]


def _name_length(words: list[OcrWord]) -> int:
    """Length of the part before the @ of the longest email address, 0 without one."""
    return max((len(m[1]) for w in words for m in _ADDRESS.finditer(w.text)), default=0)


def _joined(first: OcrWord, second: OcrWord, between: str = "") -> OcrWord:
    a, b = first.redact_rect, second.redact_rect
    return replace(
        first, text=first.text + between + second.text, confidence=min(first.confidence, second.confidence),
        x0=min(first.x0, second.x0), y0=min(first.y0, second.y0),
        x1=max(first.x1, second.x1), y1=max(first.y1, second.y1),
        cover=(min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])),
    )


def _join_address(words: list[OcrWord]) -> list[OcrWord]:
    """Undo a space read inside an address, and drop the start of a Korean ending read as a digit."""
    out: list[OcrWord] = []
    for word in words:
        last = out[-1] if out else None
        if last and (last.text.endswith("_") or ("@" in last.text and last.text.endswith("."))
                     ) and word.text[0].isascii() and word.text[0].isalnum():
            out[-1] = _joined(last, word)
        else:
            out.append(word)
    return [replace(w, text=_AFTER_ADDRESS.sub(r"\1", w.text)) for w in out]


def _underscore_between(gray: np.ndarray, a: OcrWord, b: OcrWord, scale: float) -> bool:
    """Does ink run on where two words meet? A space leaves a blank strip, an underscore none.

    Tesseract often stretches a word's box over the underscore, so there may be no gap to look in.
    """
    top, foot = min(a.y0, b.y0) / scale, max(a.y1, b.y1) / scale
    height = foot - top
    meet = sorted((a.x1 / scale, b.x0 / scale))
    if meet[1] - meet[0] > height:
        return False
    left = max(int(meet[0] - height / 2), int(a.x0 / scale), 0)
    area = gray[int(top):int(foot + height / 8), left:int(meet[1] + height / 2)]
    if not area.size:
        return False
    paper, dark = int(np.median(area)), int(area.min())
    # Thin lines scan pale, so a third of the way to the darkest ink counts.
    inked = (area < paper - (paper - dark) / 3).any(axis=0)
    marks = np.flatnonzero(inked)
    return len(marks) > 1 and int(np.diff(marks).max()) - 1 < _SPACE * height


def join_underscored(words: list[OcrWord], gray: np.ndarray, scale: float) -> list[OcrWord]:
    """Put back an underscore read as a space, or the start of the address stays uncovered."""
    out: list[OcrWord] = []
    for word in words:
        last = out[-1] if out else None
        if (last and (last.block, last.line) == (word.block, word.line) and _ADDRESS.match(word.text)
                and last.text[-1].isascii() and last.text[-1].isalnum()
                and _underscore_between(gray, last, word, scale)):
            out[-1] = _joined(last, word, "_")
        else:
            out.append(word)
    return out


# A word as English prints it, then whatever the English model made of a Korean ending: "Vance(#]".
_ENGLISH_WORD = re.compile(r"\(?((?=[A-Za-z]*[aeiouyAEIOUY])(?:[A-Z]?[a-z]{2,}|[A-Z]{3,}))(?![A-Za-z])")


_TAIL = re.compile(r"[\d(]*[=\[\]{}|®°¥\\][\d=\[\]{}|®°¥\\]*")


def _without_tail(word: OcrWord) -> OcrWord:
    """"Vance2]" as "Vance": the rest is a Korean ending, and hides the name from detection."""
    m = _ENGLISH_WORD.match(word.text)
    return replace(word, text=word.text[:m.end()]) if m and _TAIL.fullmatch(word.text, m.end()) else word


def _words_read_as_digits(old: list[OcrWord], new: list[OcrWord]) -> list[OcrWord] | None:
    """``old`` with each word that the Korean model turned into digits put right, or None."""
    out, changed = [], False
    for word in old:
        better = None
        if word.confidence < 0.6 and len(word.text) > 2 and not _LATIN.search(word.text) and not _hangul([word]):
            better = next((
                (w, m[1]) for w in new if (m := _ENGLISH_WORD.match(w.text))
                and min(w.x1, word.x1) - max(w.x0, word.x0) > 0.5 * min(w.x1 - w.x0, word.x1 - word.x0)
                and abs(w.x0 - word.x0) < word.y1 - word.y0), None)
        if better is None:
            out.append(word)
            continue
        changed = True
        # The box stays as wide as either reading, so no letter is left out.
        a, b = word.redact_rect, better[0].redact_rect
        out.append(replace(word, text=better[1], confidence=better[0].confidence, cover=(
            min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))))
    return out if changed else None


def replace_runs(words: list[OcrWord], english: list[tuple[list[int], list[OcrWord]]]) -> list[OcrWord]:
    """Put the English reading of a run in its place where it is clearly the better one."""
    out: list[OcrWord | None] = list(words)
    swapped: dict[int, list[OcrWord]] = {}
    for run, new in english:
        old, new = [words[i] for i in run], _join_address(new)
        if not new or not _LATIN.search("".join(w.text for w in new)):
            continue
        # Doubtful Korean can also look like English, so it takes a certain reading to replace it.
        floor = max(_confidence(old), _SURE if _hangul(old) else 0.0)
        # The shape of an address says more than its score, which an underscore alone can sink.
        if _confidence(new) <= floor and _name_length(new) <= _name_length(old):
            new = _words_read_as_digits(old, new)
            if new is None:
                continue
        swapped[run[0]] = [replace(w, block=old[0].block, line=old[0].line) for w in new]
        for i in run:
            out[i] = None
    return [_without_tail(w) for i, word in enumerate(out)
            for w in (*swapped.get(i, []), *([word] if word else []))]
