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


FLATTEN_DPI = 300  # 300/72 ≈ 4.17x; dangerzone's guarantee is pixels over fidelity.


def flatten_to_images(pdf_path: str | Path, out_path: str | Path, dpi: int = FLATTEN_DPI) -> list[str]:
    """Rebuild the PDF page by page as opaque images, with no text layer.

    The blunt guarantee: whatever is left on the page is pixels, so nothing
    can be selected, searched or copied out. Page geometry and rotation are
    kept. Fails closed — one page that will not render raises and leaves no
    output. Returns one SHA-256 per page (hex, of the page's raw pixel
    bytes) for the receipt.
    """
    import hashlib

    matrix = fitz.Matrix(dpi / 72, dpi / 72)
    hashes: list[str] = []
    doc = fitz.open(pdf_path)
    out = fitz.open()
    try:
        for page_no in range(doc.page_count):
            page = doc[page_no]
            try:
                pix = page.get_pixmap(matrix=matrix, alpha=False)
            except Exception:
                out.close()
                raise
            hashes.append(hashlib.sha256(pix.samples).hexdigest())
            rect = page.rect
            new_page = out.new_page(width=rect.width, height=rect.height)
            new_page.insert_image(rect, pixmap=pix, keep_proportion=False)
            new_page.set_rotation(page.rotation)
    finally:
        doc.close()
    try:
        out.save(out_path, garbage=3, deflate=True)
    finally:
        out.close()
    return hashes
