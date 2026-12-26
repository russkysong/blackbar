"""Detect scanned / image-only pages.

This module does no OCR itself. A page that carries images
but almost no extractable text is a leak trap: detection would silently see
nothing while the pixels show everything. Such pages are flagged so the UI
can block export until the user acknowledges or OCR lands.
"""

from __future__ import annotations

import fitz

from redactor.models import ScannedPage


def find_scanned_pages(doc: fitz.Document, min_chars: int = 24) -> list[ScannedPage]:
    flagged: list[ScannedPage] = []
    for page_no, page in enumerate(doc):
        chars = len("".join(page.get_text().split()))
        if chars >= min_chars:
            continue
        if page.get_images(full=True):
            flagged.append(ScannedPage(page=page_no, extractable_chars=chars))
    return flagged
