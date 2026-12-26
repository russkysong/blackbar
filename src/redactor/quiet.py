"""Import PyMuPDF's old module name without its startup notice."""

from __future__ import annotations

import io
import os
import sys


def import_fitz_quietly() -> None:
    import pymupdf

    if os.environ.get("PYMUPDF_MESSAGE"):
        return
    pymupdf.set_messages(stream=io.StringIO())
    try:
        import fitz  # noqa: F401
    finally:
        pymupdf.set_messages(stream=sys.stdout)
