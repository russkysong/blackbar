"""Where a scanned page was not read well enough to search it for names."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import fitz
import numpy as np
from PIL import Image

from redactor.models import RedactionBox

if TYPE_CHECKING:
    from redactor.pdf.document import PdfDocument

# On the labelled scans, names read wrong mostly fall below this and names read
# right mostly do not.
_SURE = 0.7
_CELL = 24


def unsure_places(doc: PdfDocument) -> dict[int, list[RedactionBox]]:
    """Page -> words read with little confidence, and ink nobody read at all."""
    places: dict[int, list[RedactionBox]] = {}
    for page_no in sorted(doc.ocr_pages):
        words = [w for w in doc.words if w.page == page_no]
        rects = [w.rect for w in words
                 if w.confidence < _SURE and any(c.isalnum() for c in doc.text[w.start:w.end])]
        rects += unread_areas(doc.doc[page_no], [w.rect for w in words])
        found = _joined(rects)
        if found:
            places[page_no] = [RedactionBox(page=page_no, x0=x0, y0=y0, x1=x1, y1=y1)
                               for x0, y0, x1, y1 in found]
    return places


def unread_areas(page: fitz.Page, read: list[tuple]) -> list[tuple[float, float, float, float]]:
    from redactor.ocr.engine import OcrWord, _write_page_pgm
    from redactor.ocr.skipped import unread_ink

    with tempfile.TemporaryDirectory(prefix="blackbar_unsure_") as tmp:
        path = Path(tmp) / "page.pgm"
        scale = _write_page_pgm(page, path)
        with Image.open(path) as image:
            gray = np.asarray(image.convert("L"))
    words = [OcrWord(text="", x0=r[0], y0=r[1], x1=r[2], y1=r[3], confidence=1.0) for r in read]
    rest = unread_ink(gray, words, scale)
    if rest is None:
        return []
    rows, cols = rest.shape[0] // _CELL, rest.shape[1] // _CELL
    left = (rest[:rows * _CELL, :cols * _CELL] < 160).reshape(rows, _CELL, cols, _CELL)
    marked = {(int(r), int(c)) for r, c in np.argwhere(left.mean(axis=(1, 3)) > 0.08)}
    areas = []
    while marked:
        group = [marked.pop()]
        for r, c in group:
            for near in [(r + dr, c + dc) for dr in (-1, 0, 1) for dc in (-2, -1, 0, 1, 2)]:
                if near in marked:
                    marked.discard(near)
                    group.append(near)
        # One or two cells are a smudge or the edge of a drawn line.
        if len(group) > 2:
            ys, xs = zip(*group)
            areas.append(tuple(v * _CELL * scale for v in (min(xs), min(ys), max(xs) + 1, max(ys) + 1)))
    return areas


def _joined(rects: list[tuple]) -> list[tuple[float, float, float, float]]:
    """Neighbours on one line become one place."""
    out: list[tuple[float, float, float, float]] = []
    for rect in sorted(rects, key=lambda r: (round((r[1] + r[3]) / 2 / 8), r[0])):
        x0, y0, x1, y1 = rect
        for i, (a0, b0, a1, b1) in enumerate(out):
            height = min(y1 - y0, b1 - b0)
            if min(y1, b1) - max(y0, b0) > height / 2 and max(x0, a0) - min(x1, a1) < height:
                out[i] = (min(x0, a0), min(y0, b0), max(x1, a1), max(y1, b1))
                break
        else:
            out.append((x0, y0, x1, y1))
    return sorted(out, key=lambda r: (r[1], r[0]))
