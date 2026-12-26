"""Map canonical-text offset ranges to redaction rectangles.

A span may cross lines or pages. Native characters are tightened only with
exact alignment; OCR/unknown mappings retain full words. Wide gaps stay open.
"""

from __future__ import annotations

from collections import defaultdict

from redactor.models import RedactionBox
from redactor.pdf.document import PdfDocument


def _unspaced(text: str) -> bool:
    return any("\u3041" <= c <= "\u30fe" or "\u4e00" <= c <= "\u9fff" for c in text)


def locate(doc: PdfDocument, start: int, end: int) -> list[RedactionBox]:
    """Native glyph rectangles when aligned; whole-word fallback for OCR/unknown geometry."""
    words = doc.words_in_range(start, end)
    groups: dict[tuple[int, int, int], list[tuple[float, float, float, float]]] = defaultdict(list)
    # Scanned Japanese and Chinese: a gap between two words can hold half a letter.
    unspaced: set[tuple[float, float, float, float]] = set()
    for w in words:
        chars = doc.word_characters(w)
        selected = chars[max(0, start-w.start):min(w.end, end)-w.start] if chars else []
        rects = [c["bbox"] for c in selected] or [w.rect]
        groups[(w.page, w.block, w.line)].extend(rects)
        if w.page in doc.ocr_pages and _unspaced(doc.text[w.start:w.end]):
            unspaced.update(rects)
    boxes: list[RedactionBox] = []
    for (page, _block, _line), rects in sorted(groups.items()):
        chunks = []
        last = None
        for rect in sorted(rects, key=lambda r: r[0]):
            near = 1.0 if rect in unspaced and last in unspaced else .5
            last = rect
            if chunks and rect[0]-chunks[-1][2] <= min(rect[3]-rect[1], chunks[-1][3]-chunks[-1][1])*near:
                old=chunks[-1];chunks[-1]=(min(old[0],rect[0]),min(old[1],rect[1]),max(old[2],rect[2]),max(old[3],rect[3]))
            else:
                chunks.append(tuple(rect))
        boxes.extend(RedactionBox(page=page,x0=r[0],y0=r[1],x1=r[2],y1=r[3]) for r in chunks)
    return boxes


def find_all_occurrences(
    text: str,
    needle: str,
    *,
    flexible_whitespace: bool = False,
) -> list[tuple[int, int]]:
    """All (start, end) occurrences of needle in the canonical text.

    Whitespace in the needle matches a canonical separator (space, tab, newline,
    carriage return, form feed), so phrases located across line wraps are still found. Office
    proof conversion can collapse Korean word spaces; ``flexible_whitespace``
    permits zero or more separators for that advisory proof-location path.
    """
    if not needle:
        return []
    tokens = needle.split()
    out: list[tuple[int, int]] = []
    pos = 0
    first = tokens[0]
    while True:
        i = text.find(first, pos)
        if i == -1:
            break
        j = i + len(first)
        ok = True
        for tok in tokens[1:]:
            if flexible_whitespace:
                while j < len(text) and text[j] in " \t\n\r\f":
                    j += 1
            elif j < len(text) and text[j] in " \t\n\r\f":
                j += 1
            else:
                ok = False
                break
            if text.startswith(tok, j):
                j += len(tok)
            else:
                ok = False
                break
        if ok:
            out.append((i, j))
            pos = j
        else:
            pos = i + 1
    return out
