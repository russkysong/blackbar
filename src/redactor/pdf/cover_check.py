"""Check in pixels that accepted spots on scans and pictures are gone from an export.

Reading the page again depends on OCR getting the words right. This does not
read anything: every accepted spot must show solid black, and the picture under
the black must be blank there too.
"""

from __future__ import annotations

from math import ceil, floor, sqrt
from pathlib import Path

import fitz
from PIL import Image

from redactor.config import get_settings
from redactor.models import RedactionBox

_MAX_PIXELS = 20_000_000
# Clear of the blended pixels along the edge of a box.
_EDGE_POINTS = 0.25


def _strip(page: fitz.Page, *, drawings: bool) -> None:
    """Drop text, so labels do not count as leftovers, and drawings if asked."""
    page.add_redact_annot(page.rect * page.derotation_matrix, fill=False)
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,
        graphics=(fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED if drawings
                  else fitz.PDF_REDACT_LINE_ART_NONE),
        text=fitz.PDF_REDACT_TEXT_REMOVE,
    )


def _render(page: fitz.Page) -> tuple[Image.Image, float]:
    area = page.rect.width * page.rect.height
    scale = min(get_settings().ocr_dpi / 72, sqrt(_MAX_PIXELS / area))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False)
    return Image.frombytes("L", (pix.width, pix.height), pix.samples), scale


def _image_pixel_points(page: fitz.Page) -> float:
    """Size on the page of the coarsest picture's pixels; they blend when drawn."""
    size = 0.0
    for info in page.get_image_info():
        x0, y0, x1, y1 = info["bbox"]
        sides = sorted((x1 - x0, y1 - y0))
        pixels = sorted((info["width"], info["height"]))
        if pixels[0] > 1:
            size = max(size, sides[0] / pixels[0], sides[1] / pixels[1])
    return size


def _on_picture(page: fitz.Page, box: RedactionBox) -> bool:
    rect = fitz.Rect(box.x0, box.y0, box.x1, box.y1)
    return any((fitz.Rect(info["bbox"]) & rect).get_area() > 0 for info in page.get_image_info())


def _shades(image: Image.Image, scale: float, box: RedactionBox, margin: float) -> tuple[int, int]:
    """Darkest and lightest pixel well inside the box."""
    inset_x = min(margin, (box.x1 - box.x0) / 4)
    inset_y = min(margin, (box.y1 - box.y0) / 4)
    left = max(floor((box.x0 + inset_x) * scale), 0)
    top = max(floor((box.y0 + inset_y) * scale), 0)
    right = min(max(ceil((box.x1 - inset_x) * scale), left + 1), image.width)
    bottom = min(max(ceil((box.y1 - inset_y) * scale), top + 1), image.height)
    if left >= right or top >= bottom:
        return 0, 0  # Off the page: nothing there to show.
    return image.crop((left, top, right, bottom)).getextrema()


def uncovered_spots(
    redacted_pdf: str | Path, spots: list[tuple[RedactionBox, str]], scanned: set[int],
    *, typed_over: list[tuple[RedactionBox, str]] | None = None,
) -> list[str]:
    """Describe each accepted spot that still shows, or still holds, its content.

    Off the ``scanned`` pages only spots over a picture count: a searchable scan
    has a text layer, so it is not listed as scanned, yet its picture shows words.
    ``typed_over`` spots carry a stand-in instead of a black box.
    """
    by_page: dict[int, list[tuple[RedactionBox, str, bool]]] = {}
    for group, barred in ((spots, True), (typed_over or [], False)):
        for box, name in group:
            by_page.setdefault(box.page, []).append((box, name, barred))
    leaks: list[str] = []
    with fitz.open(redacted_pdf) as shown, fitz.open(redacted_pdf) as stored:
        for page_no, items in sorted(by_page.items()):
            if not 0 <= page_no < len(shown):
                leaks.append(f"page {page_no + 1}: missing from the export")
                continue
            if page_no not in scanned:
                items = [item for item in items if _on_picture(stored[page_no], item[0])]
                if not items:
                    continue
            _strip(shown[page_no], drawings=False)
            _strip(stored[page_no], drawings=True)
            margin = _EDGE_POINTS + _image_pixel_points(stored[page_no])
            surface, scale = _render(shown[page_no])
            under, _ = _render(stored[page_no])
            for box, name, barred in items:
                if barred and _shades(surface, scale, box, _EDGE_POINTS)[1] > 0:
                    leaks.append(f"page {page_no + 1}: {name} is not blacked out")
                    continue
                darkest, lightest = _shades(under, scale, box, margin)
                if darkest != lightest:
                    leaks.append(f"page {page_no + 1}: {name} is still in the picture under its "
                                 f"{'black box' if barred else 'stand-in'}")
    return list(dict.fromkeys(leaks))
