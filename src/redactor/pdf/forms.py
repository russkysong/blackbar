"""AcroForm / XFA leak scan for PDF export safety.

Interactive form field values sit outside content streams, so box redaction
does not clear them. Export refuses when accepted literals appear in fields,
or when XFA is present (values may not be readable via widgets()).
"""

from __future__ import annotations

from pathlib import Path

import fitz


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def pdf_has_xfa(pdf: Path | fitz.Document) -> bool:
    """True when the catalog (or an object) declares XFA form data."""
    owns = False
    if isinstance(pdf, (str, Path)):
        doc = fitz.open(pdf)
        owns = True
    else:
        doc = pdf
    try:
        for xref in range(1, doc.xref_length()):
            try:
                kind, _ = doc.xref_get_key(xref, "XFA")
            except RuntimeError:
                continue
            if kind not in ("null", ""):
                return True
        return False
    finally:
        if owns:
            doc.close()


def iter_form_field_values(pdf: Path | fitz.Document) -> list[tuple[str, str]]:
    """Return ``(field_name, field_value)`` for every widget with a value."""
    owns = False
    if isinstance(pdf, (str, Path)):
        doc = fitz.open(pdf)
        owns = True
    else:
        doc = pdf
    out: list[tuple[str, str]] = []
    try:
        if not getattr(doc, "is_form_pdf", False):
            return out
        for page in doc:
            for widget in page.widgets() or []:
                value = widget.field_value
                if value is None:
                    continue
                text = str(value).strip()
                if not text:
                    continue
                name = widget.field_name or ""
                out.append((name, text))
        return out
    finally:
        if owns:
            doc.close()


def scan_form_field_leaks(pdf: Path, sensitive: list[str]) -> list[str]:
    """Leak messages for accepted surfaces that still appear in form fields."""
    needles = [_normalize(s) for s in sensitive if s and s.strip()]
    if not needles:
        return []
    leaks: list[str] = []
    if pdf_has_xfa(pdf):
        leaks.append("pdf has XFA form data (interactive forms are not redacted)")
    for name, value in iter_form_field_values(pdf):
        norm = _normalize(value)
        for needle in needles:
            if needle and needle in norm:
                label = name or "(unnamed)"
                leaks.append(f"form field {label!r} contains accepted text")
                break
    return leaks
