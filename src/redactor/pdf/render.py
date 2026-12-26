"""Render PDF pages to PNG for UI previews."""

from __future__ import annotations

from pathlib import Path

import fitz


def render_page_png(pdf_path: str | Path, page_no: int, zoom: float = 2.0) -> bytes:
    doc = fitz.open(pdf_path)
    try:
        page = doc[page_no]
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
        return pix.tobytes("png")
    finally:
        doc.close()
