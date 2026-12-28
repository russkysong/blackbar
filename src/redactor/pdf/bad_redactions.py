"""The x-ray leak scan: text a later opaque fill covers in the SOURCE.

A Word document "fixed" by blacking over a name with a rectangle — or a PDF
whose author drew a box over text — can look complete while the text underneath
is still there. Blackbar's own boxes are drawn on the EXPORT, never here: this
scans the uploaded original only, so a clean export is never accused of its own
black bars.

The scan is a geometry question: for every text run, does an opaque fill
rectangle painted after it cover at least half the run's bounding box? If so,
the text is invisible on the page but still extractable from the file — a leak
waiting for someone to copy the PDF's contents.

Paint order: PyMuPDF's ``seqno`` on text traces (``get_texttrace()``) and on
drawings (``get_drawings()``) is the order the content stream wrote them. A
fill painted before the text never covers it, no matter how it overlaps.

The result is a boolean on the manifest (``source_had_covered_text``) plus the
per-page leak details the API serves. It is not a refusal: the scan reports,
the reviewer decides.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

#: Fraction of a span's bbox that a covering fill must overlap.
COVER_FRACTION = 0.5


@dataclass
class Leak:
    """One piece of text a later opaque fill covers in the source."""

    page: int          # 0-based, matching the rest of Blackbar
    text: str
    bbox: tuple[float, float, float, float]


@dataclass
class LeakScan:
    """The outcome of scanning one uploaded file."""

    pages: dict[int, list[Leak]] = field(default_factory=dict)

    @property
    def source_had_covered_text(self) -> bool:
        return bool(self.pages)

    @property
    def leak_count(self) -> int:
        return sum(len(leaks) for leaks in self.pages.values())


def _rgb_int(color: tuple[float, float, float] | None) -> int | None:
    if not color:
        return None
    r, g, b = (max(0.0, min(1.0, c)) for c in color)
    return (round(r * 255) << 16) | (round(g * 255) << 8) | round(b * 255)


def _overlap_area(rect, fill) -> float:
    x0 = max(rect[0], fill[0])
    y0 = max(rect[1], fill[1])
    x1 = min(rect[2], fill[2])
    y1 = min(rect[3], fill[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def _run_text(trace) -> str:
    """Rebuild a text run from its chars.

    ``chars`` is a tuple of ``(unicode_codepoint, gid, origin, char_bbox)`` per
    glyph; the gid is font-private, so the codepoint is what to read. Some
    PyMuPDF builds hand back a plain string instead.
    """
    chars = trace.get("chars")
    if isinstance(chars, str):
        return chars
    if isinstance(chars, (list, tuple)):
        out = []
        for item in chars:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, (list, tuple)) and len(item) >= 1:
                codepoint = item[0]
                if codepoint:
                    out.append(chr(codepoint))
        return "".join(out)
    return ""


def scan_pdf(source: Path) -> LeakScan:
    """Scan the pre-redaction original PDF for text hidden under opaque fills.

    Runs on upload and on demand (``GET /documents/{id}/leaks``). Office
    sources have no drawing-layer coverage of their own, so they scan clean.
    """
    import fitz

    scan = LeakScan()
    with fitz.open(source) as doc:
        for page_no, page in enumerate(doc):
            runs = [
                t for t in page.get_texttrace()
                if t.get("type") == 0 and _run_text(t).strip()
            ]
            fills = _opaque_fills(page)
            if not runs or not fills:
                continue
            for trace in runs:
                bbox = tuple(trace.get("bbox") or ())
                if len(bbox) != 4 or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
                    continue
                seqno = trace.get("seqno", 0)
                text_rgb = _rgb_int(trace.get("color"))
                covered = 0.0
                for fill_seqno, rect, fill_rgb in fills:
                    if fill_seqno < seqno:
                        continue  # painted before the text — the text wins
                    if text_rgb is not None and text_rgb == fill_rgb == 0xFFFFFF:
                        continue  # white text on white fill: invisible by design
                    covered += _overlap_area(bbox, rect)
                area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
                if area > 0 and covered / area >= COVER_FRACTION:
                    scan.pages.setdefault(page_no, []).append(
                        Leak(page=page_no, text=_run_text(trace), bbox=bbox))
    for leaks in scan.pages.values():
        leaks.sort(key=lambda leak: leak.bbox)
    return scan


def _opaque_fills(page) -> list[tuple[int, tuple[float, float, float, float], int | None]]:
    """Opaque filled rectangles on the page, as (seqno, rect, fill_rgb)."""
    fills: list[tuple[int, tuple[float, float, float, float], int | None]] = []
    for item in page.get_drawings():
        fill = item.get("fill")
        if fill is None or item.get("fill_opacity", 1.0) < 0.99:
            continue  # no fill, or translucent — not opaque coverage
        rgb = _rgb_int(fill)
        for sub in item.get("items", []):
            if not sub or sub[0] != "re":
                continue
            r = sub[1]
            rect = (r.x0, r.y0, r.x1, r.y1)
            if rect[2] <= rect[0] or rect[3] <= rect[1]:
                continue
            fills.append((item.get("seqno", 0), rect, rgb))
    return fills


def scan_source(source: Path) -> LeakScan:
    """Dispatch on file extension; non-PDF sources carry no drawing coverage."""
    if source.suffix.lower() == ".pdf":
        return scan_pdf(source)
    return LeakScan()
