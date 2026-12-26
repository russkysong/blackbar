"""Tell printed spaces from the ones a scan reader made up.

Tesseract puts a space inside many Korean and Japanese words ("여 준석", "2028 년"),
and runs separate lines together after re-reading part of a page. The page itself
settles both: a printed space is wider than the gap between two letters.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

from redactor.ocr.skipped import ruled_lines

if TYPE_CHECKING:
    from redactor.ocr.engine import OcrWord

_INK = 150
# A gap in syllable widths: narrower is never a space, wider always is.
_NEVER, _ALWAYS = 0.15, 0.42
# How far the two groups of gaps outweigh a slightly better fit.
_TRUST = 5
_NEARLY = 0.95
_LIMITS = [round(_NEVER + 0.03 * i, 2) for i in range(10)]


def _wide_script(ch: str) -> bool:
    return "\u3041" <= ch <= "\u30fe" or "\u4e00" <= ch <= "\u9fff" or "\uac00" <= ch <= "\ud7a3"


def _may_touch(before: str, after: str) -> bool:
    """Only beside Korean or Japanese: Latin words are split reliably.

    A number after a Korean word follows a real space, and its narrow digits make
    that space look small.
    """
    if _wide_script(before) and after.isdigit():
        return False
    if _wide_script(before) or _wide_script(after):
        return not (before.isascii() and before.isalpha() or after.isascii() and after.isalpha())
    return False


def split_run_on_lines(words: list[OcrWord]) -> list[OcrWord]:
    """Give words their own line where the next one starts further left and lower."""
    out: list[OcrWord] = []
    extra: dict[tuple[int, int], int] = {}
    top = max((w.line for w in words), default=0)
    last: OcrWord | None = None
    line = 0
    for word in words:
        key = (word.block, word.line)
        if last is None or key != (last.block, last.line):
            line = extra.get(key, word.line)
        else:
            height = min(last.y1 - last.y0, word.y1 - word.y0)
            if word.x0 < last.x0 and word.y0 > last.y1 - height / 2:
                top += 1
                line = extra[key] = top
        out.append(replace(word, line=line) if line != word.line else word)
        last = word
    return out


def _syllable_width(words: list[OcrWord]) -> float:
    """Every Korean or Japanese character is set equally wide, whatever its height."""
    # A word's box leaves out the blank edges of its first and last character.
    widths = [(w.x1 - w.x0) / (len(w.text) - 0.12) for w in words
              if len(w.text) > 1 and all(map(_wide_script, w.text))]
    return float(np.median(widths or [w.y1 - w.y0 for w in words]))


def _gap(ink: np.ndarray, a: OcrWord, b: OcrWord, scale: float) -> float:
    """Widest blank strip between the two words, in points."""
    height = max(a.y1 - a.y0, b.y1 - b.y0)
    y0, y1 = int(min(a.y0, b.y0) / scale), int(max(a.y1, b.y1) / scale) + 1
    x0, x1 = int((a.x1 - 0.6 * height) / scale), int((b.x0 + 0.6 * height) / scale) + 1
    columns = np.flatnonzero(ink[max(y0, 0):y1, max(x0, 0):x1].any(axis=0))
    if len(columns) < 2:
        return height
    return float(np.diff(columns).max() - 1) * scale


def mark_false_spaces(words: list[OcrWord], gray: np.ndarray, scale: float) -> list[OcrWord]:
    """Set ``joined`` on each word that is printed without a space before it."""
    pairs = [i for i in range(1, len(words))
             if (words[i].block, words[i].line) == (words[i - 1].block, words[i - 1].line)
             and _may_touch(words[i - 1].text[-1], words[i].text[0])]
    if not pairs:
        return words
    ink = (gray < _INK) & ~ruled_lines(gray)
    width = _syllable_width(words)
    lines: list[tuple[int, list[OcrWord]]] = []
    for i, word in enumerate(words):
        if i and (word.block, word.line) == (words[i - 1].block, words[i - 1].line):
            lines[-1][1].append(word)
        else:
            lines.append((i, [word]))
    printed = [(start, line, _inked(ink, line, scale)) for start, line in lines]
    fits = []
    for limit in _LIMITS:
        total, apart = 0.0, set()
        for start, line, inked in printed:
            cost, starts = _fit(line, _runs(inked, limit * width, scale), width)
            total += cost
            apart |= {start + i for i in starts}
        fits.append((total, limit, apart))
    # Fonts differ: one sets its spaces as narrow as another's loosest letter gap. At
    # the right limit the words fill the runs best, and the gaps fall into two groups.
    guess = _between([_gap(ink, words[i - 1], words[i], scale) / width for i in pairs
                      if _wide_script(words[i - 1].text[-1]) and _wide_script(words[i].text[0])])
    per_line = width * len(lines)
    apart = min(fits, key=lambda f: f[0] / per_line + _TRUST * abs(f[1] - guess))[2]
    return [replace(w, joined=i not in apart) if i in pairs else w for i, w in enumerate(words)]


def _inked(ink: np.ndarray, line: list[OcrWord], scale: float) -> list[float]:
    """Where along the line there is print."""
    middle = np.array([(w.y0 + w.y1) / 2 for w in line])
    across = np.array([(w.x0 + w.x1) / 2 for w in line])
    half = float(np.median([w.y1 - w.y0 for w in line])) / 2
    x0, x1 = min(w.x0 for w in line), max(w.x1 for w in line)
    # A scan is rarely straight: follow the line instead of cutting a level strip.
    slope, base = np.polyfit(across, middle, 1) if np.ptp(across) > 8 * half else (0.0, np.median(middle))
    out = []
    for column in range(max(int(x0 / scale), 0), min(int(x1 / scale) + 1, ink.shape[1])):
        y = slope * column * scale + base
        if ink[max(int((y - half) / scale), 0):int((y + half) / scale) + 1, column].any():
            out.append(column * scale)
    return out


def _runs(inked: list[float], limit: float, scale: float) -> list[tuple[float, float]]:
    """The stretches of the line printed without a space, left to right."""
    runs: list[tuple[float, float]] = []
    for x in inked:
        if runs and x - runs[-1][1] - scale < limit:
            runs[-1] = (runs[-1][0], x)
        else:
            runs.append((x, x))
    return runs


def _fit(line: list[OcrWord], runs: list[tuple[float, float]], width: float) -> tuple[float, set[int]]:
    """How badly the words fit the runs, and which words start a new one.

    The reader's boxes can be a whole syllable off, so the boxes cannot say which
    blank belongs between which words. The widths can: three syllables fill a run
    three syllables wide.
    """
    if not runs:
        return 0.0, set(range(1, len(line)))
    size = [(len(w.text) - 0.12) * width if all(map(_wide_script, w.text)) else w.x1 - w.x0 for w in line]
    best = {(0, 0): (0.0, None)}
    for i in range(len(line)):
        for j in range(len(runs)):
            if (i, j) not in best:
                continue
            steps = [(k, j + 1) for k in range(i + 1, len(line) + 1)]
            steps += [(i + 1, k) for k in range(j + 2, len(runs) + 1)]
            for to, until in steps:
                x0, x1 = runs[j][0], runs[until - 1][1]
                middle = (line[i].x0 + line[to - 1].x1) / 2
                cost = abs(sum(size[i:to]) + 0.12 * width * (to - i - 1) - (x1 - x0)) + 0.3 * abs(middle - (x0 + x1) / 2)
                # A space the reader missed inside a word is possible, but rare.
                total = best[i, j][0] + cost + 0.3 * width * (until - j - 1)
                if (to, until) not in best or total < best[to, until][0]:
                    best[to, until] = (total, (i, j))
    at = (len(line), len(runs))
    total = best[at][0]
    starts = set()
    while (before := best[at][1]) is not None:
        starts.add(before[0])
        at = before
    return total, starts


def _between(gaps: list[float]) -> float:
    """Where this page's letter gaps end and its spaces begin.

    The cut that best parts the gaps into two groups; of cuts nearly as good, the one
    in the widest empty stretch.
    """
    values = np.sort(np.clip(gaps, 0, 1))
    cuts = []
    for i in range(1, len(values)):
        low, high = values[:i], values[i:]
        apart = i * (len(values) - i) * (high.mean() - low.mean()) ** 2
        cuts.append((apart, values[i] - values[i - 1], (values[i - 1] + values[i]) / 2))
    best = max((c[0] for c in cuts), default=0.0)
    if not best:
        return (_NEVER + _ALWAYS) / 2
    limit = max((c for c in cuts if c[0] >= _NEARLY * best), key=lambda c: c[1])[2]
    return float(min(max(limit, _NEVER), _ALWAYS))
