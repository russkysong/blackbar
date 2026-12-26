"""Find the ink a first reading passed over, such as rows of a ruled table."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from redactor.ocr.engine import OcrWord

_INK = 160
_PAPER = 200
_CELL = 24


def _in_long_runs(ink: np.ndarray, length: int) -> np.ndarray:
    """Ink that belongs to an unbroken horizontal stroke of at least ``length`` pixels."""
    if ink.shape[1] < length:
        return np.zeros_like(ink)
    padded = np.zeros((ink.shape[0], ink.shape[1] + 1), dtype=np.int32)
    np.cumsum(ink, axis=1, dtype=np.int32, out=padded[:, 1:])
    starts = (padded[:, length:] - padded[:, :-length]) == length
    count = np.zeros_like(padded)
    np.cumsum(starts, axis=1, dtype=np.int32, out=count[:, 1:starts.shape[1] + 1])
    count[:, starts.shape[1] + 1:] = count[:, starts.shape[1]][:, None]
    before = np.zeros((ink.shape[0], ink.shape[1]), dtype=np.int32)
    before[:, length:] = count[:, 1:ink.shape[1] - length + 1]
    return (count[:, 1:] - before) > 0


def ruled_lines(gray: np.ndarray) -> np.ndarray:
    """Table rules, underlines and solid bars, with their grey edge."""
    ink = gray < _INK
    length = max(min(gray.shape) // 20, 60)
    ruled = _in_long_runs(ink, length) | _in_long_runs(ink.T, length).T
    for axis in (0, 1):
        for step in (-1, 1, -1, 1):
            ruled |= np.roll(ruled, step, axis)
    return ruled


def unread_ink(gray: np.ndarray, words: list[OcrWord], scale: float) -> np.ndarray | None:
    """The page without its read words, ruled lines and bars; None if nothing much is left."""
    rest = gray.copy()
    height, width = rest.shape
    rest[ruled_lines(gray)] = 255
    for word in words:
        x0, y0, x1, y1 = (v / scale for v in word.redact_rect)
        rest[max(int(y0) - 2, 0):int(y1) + 3, max(int(x0) - 2, 0):int(x1) + 3] = 255
    # Paper grain and scanner dust would otherwise be read as short words.
    dark = np.pad((rest < _PAPER).astype(np.uint8), 1)
    around = sum(np.roll(np.roll(dark, dy, 0), dx, 1) for dy in (-1, 0, 1) for dx in (-1, 0, 1))
    rest[(rest >= _PAPER) | (around[1:-1, 1:-1] < 5)] = 255
    rows, cols = height // _CELL, width // _CELL
    cells = (rest[:rows * _CELL, :cols * _CELL] < _INK).reshape(rows, _CELL, cols, _CELL).mean(axis=(1, 3))
    return rest if (cells > 0.08).sum() >= 3 else None


def believable(word: OcrWord) -> bool:
    letters = [c for c in word.text if c.isalnum()]
    return bool(letters) and word.confidence >= (0.4 if len(letters) > 3 else 0.6)


def insert_rows(words: list[OcrWord], found: list[OcrWord]) -> list[OcrWord]:
    """Put newly read words into the reading order, one line per printed row."""
    rows: list[list[OcrWord]] = []
    for word in sorted(found, key=lambda w: (w.y0 + w.y1) / 2):
        middle = (word.y0 + word.y1) / 2
        if rows and middle < max(w.y1 for w in rows[-1]) and middle > min(w.y0 for w in rows[-1]):
            rows[-1].append(word)
        else:
            rows.append([word])
    out = list(words)
    block = max((w.block for w in words), default=0)
    for row in rows:
        block += 1
        row = [replace(w, block=block, line=1) for w in sorted(row, key=lambda w: w.x0)]
        middle = sum(w.y0 + w.y1 for w in row) / 2 / len(row)
        left, right = row[0].x0, max(w.x1 for w in row)
        lines: dict[tuple[int, int], list[int]] = {}
        for i, w in enumerate(out):
            lines.setdefault((w.block, w.line), []).append(i)
        at = len(out)
        for members in lines.values():
            here = [out[i] for i in members]
            if (min(w.x0 for w in here) < right and max(w.x1 for w in here) > left
                    and sum(w.y0 + w.y1 for w in here) / 2 / len(here) > middle):
                at = members[0]
                break
        out[at:at] = row
    return out
