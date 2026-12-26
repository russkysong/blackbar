"""Markdown redaction.

Markdown's canonical text IS its raw source: a name in Markdown is plain text,
so detection runs over the file text directly and edits are a flat-string
splice at the detected offsets. The censored output is editable `.md`; the
mandatory PDF proof is rendered Markdown -> HTML -> PDF (via LibreOffice, in
office/convert.py), so the proof shows the document as a reader sees it.

Because canonical text == the whole raw file, the export gate's native re-read
scans the entire censored `.md` — any accepted original surviving anywhere
(including inside embedded raw HTML or an HTML comment) is caught, not shipped.
"""

from __future__ import annotations

from pathlib import Path

# `python-docx` writes universal newlines on text read; mirror that here so the
# offsets detection produces over read_md_text() match what apply edits.
_ENCODING = "utf-8"


def read_md_text(path) -> str:
    return Path(path).read_text(encoding=_ENCODING)


def apply_md_replacements(src, edits: list[tuple[int, int, str]], out) -> dict:
    """Splice (start, end, replacement) edits into the raw Markdown. Offsets
    index read_md_text(src). Applied right-to-left so earlier edits keep their
    positions."""
    text = read_md_text(src)
    n = len(text)
    for start, end, _ in edits:
        if not 0 <= start < end <= n + 1:
            raise ValueError(f"edit ({start}, {end}) outside markdown text")
    for start, end, replacement in sorted(edits, key=lambda e: e[0], reverse=True):
        text = text[:start] + replacement + text[end:]
    Path(out).write_text(text, encoding=_ENCODING)
    return {"applied": len(edits), "scrubbed_carriers": 0}


def harden_md(path) -> dict:
    """No hidden-data pass: Markdown is plain visible text with no metadata
    parts. (The native-re-read gate already scans the whole file.)"""
    return {}


def md_to_html(md_text: str) -> str:
    """Render Markdown to a standalone HTML document for the PDF proof. Uses the
    `markdown` library when available (tables, fenced code, faithful layout);
    falls back to an escaped <pre> block so the proof is always producible and
    extraction-safe even without the optional dependency."""
    try:
        import markdown

        body = markdown.markdown(
            md_text, extensions=["tables", "fenced_code", "sane_lists"]
        )
    except Exception:
        import html as _html

        body = "<pre>" + _html.escape(md_text) + "</pre>"
    from redactor.web.html_doc import harden_html_text

    return harden_html_text(
        "<!DOCTYPE html><html><head><meta charset='utf-8'></head>"
        f"<body>{body}</body></html>"
    )
