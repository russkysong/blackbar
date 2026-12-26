"""Per-format adapters for the shared "censored original + mandatory PDF proof"
pipeline.

DOCX, PPTX, XLSX, HTML, and Markdown share one skeleton; only a few things
differ per format — how to read canonical text, how to apply offset edits, how
to harden, and (for DOCX) how to read non-visible carriers. This registry
captures exactly those, so office/service.py stays format-agnostic.

`ZIP_OFFICE_KINDS` are the OOXML zip formats that can embed raster images
(OCR + pixel redaction applies); HTML/Markdown are flat text formats that
reuse the same review/proof/verify machinery but have no embedded-image layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# Zip formats with an embedded-image layer (OOXML plus Hangul HWPX).
ZIP_OFFICE_KINDS = ("docx", "pptx", "xlsx", "hwpx")
# Every non-PDF format routed through the censored + PDF-proof pipeline.
OFFICE_KINDS = ZIP_OFFICE_KINDS + ("html", "md")


@dataclass(frozen=True)
class OfficeFormat:
    kind: str
    # path -> canonical text (offsets index this string)
    read_text: Callable[[Path], str]
    # (src, [(start, end, replacement)], out) -> report dict
    apply_edits: Callable[..., dict]
    # in-place harden -> report dict
    harden: Callable[[Path], dict]
    # path -> non-visible carrier text (field instructions, tracked deletions)
    # scanned by the export gate for accepted-original survivors (B-012).
    # Formats without such carriers return "".
    carrier_text: Callable[[Path], str] = lambda _p: ""


def _docx_text(path: Path) -> str:
    from redactor.docx.document import DocxDocument

    return DocxDocument(path).text


def _docx_carrier_text(path: Path) -> str:
    from redactor.docx.document import carrier_text

    return carrier_text(path)


def _pptx_text(path: Path) -> str:
    from redactor.office.pptx import PptxDocument

    return PptxDocument(path).text


def _xlsx_text(path: Path) -> str:
    from redactor.office.xlsx import XlsxDocument

    return XlsxDocument(path).text


def get_format(kind: str) -> OfficeFormat:
    if kind == "docx":
        from redactor.docx.harden import harden_docx
        from redactor.docx.redact import apply_docx_replacements

        return OfficeFormat(
            "docx", _docx_text, apply_docx_replacements, harden_docx, _docx_carrier_text
        )
    if kind == "pptx":
        from redactor.office.pptx import apply_pptx_replacements, harden_pptx

        return OfficeFormat("pptx", _pptx_text, apply_pptx_replacements, harden_pptx)
    if kind == "xlsx":
        from redactor.office.xlsx import apply_xlsx_replacements, harden_xlsx

        return OfficeFormat("xlsx", _xlsx_text, apply_xlsx_replacements, harden_xlsx)
    if kind == "hwpx":
        from redactor.hwpx.document import (
            apply_hwpx_replacements,
            carrier_text,
            harden_hwpx,
            read_hwpx_text,
        )

        return OfficeFormat("hwpx", read_hwpx_text, apply_hwpx_replacements, harden_hwpx, carrier_text)
    if kind == "html":
        from redactor.web.html_doc import (
            apply_html_replacements,
            harden_html,
            html_carrier_text,
            read_html_text,
        )

        return OfficeFormat(
            "html", read_html_text, apply_html_replacements, harden_html, html_carrier_text
        )
    if kind == "md":
        from redactor.web.md_doc import apply_md_replacements, harden_md, read_md_text

        return OfficeFormat("md", read_md_text, apply_md_replacements, harden_md)
    raise ValueError(f"not an office kind: {kind!r}")
