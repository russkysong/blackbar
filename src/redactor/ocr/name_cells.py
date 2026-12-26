"""Cells under a "name" heading that a scan reader could not make out.

A name nobody read is never proposed, yet the ruled table around it says what it
is. Cells that were read clearly are left to detection.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from redactor.models import RedactionBox

if TYPE_CHECKING:
    from redactor.pdf.document import PdfDocument

_HEADING = re.compile(
    r"(?:氏名|お?名前|姓名|担当者名?|성명|이름|성함|환자명|고객명|담당자명?|(?:full ?)?name|(?:name)?(?:성명|이름)|"
    r"(?:성명|이름)name|имя|фио|ф\.и\.о\.?)[:：]?", re.IGNORECASE)
_SURE = 0.7
_INK = 140


def _segments(words: list) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Words of one line that stand close together, as text and box."""
    out: list[tuple[str, tuple[float, float, float, float], int]] = []
    for text, rect, line in words:
        if out and out[-1][2] == line:
            before, a, _ = out[-1]
            if 0 <= rect[0] - a[2] + 2 < 1.2 * (a[3] - a[1]) + 2:
                out[-1] = (before + text, (a[0], min(a[1], rect[1]), rect[2], max(a[3], rect[3])), line)
                continue
        out.append((text, rect, line))
    return [(text, rect) for text, rect, _ in out]


def _positions(hits: np.ndarray) -> list[int]:
    """Middle of each run of True."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], hits.astype(np.int8), [0]))))
    return [int(a + b) // 2 for a, b in zip(edges[::2], edges[1::2])]


def cells_below(ruled: np.ndarray, heading: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    """The cells under ``heading`` in its column of a ruled table, in pixels."""
    x0, y0, x1, y1 = heading
    if x1 - x0 < 4 or y1 - y0 < 4:
        return []
    rows = _positions(ruled[:, x0:x1].mean(axis=1) > 0.9)
    above = [y for y in rows if y < y0 + 3]
    below = [y for y in rows if y > y1 - 3]
    if not above or not below:
        return []
    top, foot = above[-1], below[0]
    columns = _positions(ruled[top + 4:foot - 3].mean(axis=0) > 0.9) if foot - top > 10 else []
    left = [x for x in columns if x < x0 + 3]
    right = [x for x in columns if x > x1 - 3]
    if not left or not right or foot - top > 6 * (y1 - y0):
        return []
    cells = []
    for start, end in zip(below, below[1:]):
        sides = ruled[start + 4:end - 3]
        if end - start < y1 - y0 or end - start > 4 * (foot - top) or not len(sides):
            break
        if min(sides[:, max(x - 4, 0):x + 5].any(axis=1).mean() for x in (left[-1], right[0])) < 0.9:
            break
        cells.append((left[-1], start, right[0], end))
    return cells


def unread_name_cells(
    gray: np.ndarray, scale: float,
    words: list[tuple[str, tuple[float, float, float, float], int, float]],
    covered: list[tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float]]:
    """Boxes in points over the ink of name cells that were not read clearly."""
    from redactor.ocr.skipped import ruled_lines

    headings = [rect for text, rect in _segments([w[:3] for w in words]) if _HEADING.fullmatch(text.strip())]
    if not headings:
        return []
    ruled = ruled_lines(gray)
    ink = (gray < _INK) & ~ruled
    hidden = np.zeros(gray.shape, bool)
    for x0, y0, x1, y1 in covered:
        hidden[max(int(y0 / scale), 0):int(y1 / scale) + 1, max(int(x0 / scale), 0):int(x1 / scale) + 1] = True
    read = np.zeros(gray.shape, bool)
    for _, (x0, y0, x1, y1), _, confidence in words:
        if confidence >= _SURE:
            read[max(int(y0 / scale) - 2, 0):int(y1 / scale) + 3, max(int(x0 / scale) - 2, 0):int(x1 / scale) + 3] = True
    found = []
    for heading in headings:
        for x0, y0, x1, y1 in cells_below(ruled, tuple(int(v / scale) for v in heading)):
            window = (slice(y0 + 4, y1 - 3), slice(x0 + 4, x1 - 3))
            mark = ink[window]
            total = int(mark.sum())
            # Specks and a lone dash name nobody.
            if total < 0.5 * ((heading[3] - heading[1]) / scale) ** 2:
                continue
            if (mark & ~read[window]).sum() < 0.15 * total or (mark & ~hidden[window]).sum() < 0.1 * total:
                continue
            ys, xs = np.flatnonzero(mark.sum(axis=1) > 1), np.flatnonzero(mark.sum(axis=0) > 1)
            if len(ys) and len(xs):
                found.append(tuple(v * scale for v in (
                    x0 + 2 + int(xs[0]), y0 + 2 + int(ys[0]), x0 + 7 + int(xs[-1]), y0 + 7 + int(ys[-1]))))
    return found


def name_cell_boxes(doc: PdfDocument, covered: list[RedactionBox]) -> list[RedactionBox]:
    from redactor.ocr.engine import _write_page_pgm

    out = []
    for page_no in sorted(doc.ocr_pages):
        here = [w for w in doc.words if w.page == page_no]
        words = [(doc.text[w.start:w.end], w.rect, doc.text.count("\n", 0, w.start), w.confidence) for w in here]
        if not any(_HEADING.search(text) for text, *_ in words):
            continue
        with tempfile.TemporaryDirectory(prefix="blackbar_cells_") as tmp:
            path = Path(tmp) / "page.pgm"
            scale = _write_page_pgm(doc.doc[page_no], path)
            with Image.open(path) as image:
                gray = np.asarray(image.convert("L"))
        boxes = [(b.x0, b.y0, b.x1, b.y1) for b in covered if b.page == page_no]
        out += [RedactionBox(page=page_no, x0=a, y0=b, x1=c, y1=d)
                for a, b, c, d in unread_name_cells(gray, scale, words, boxes)]
    return out
