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

import re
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
    """Render Markdown to a standalone HTML document for the PDF proof.

    The built-in renderer covers the syntax a proof document uses — headings,
    lists, blockquotes, code, links, emphasis, tables. Anything it does not
    recognise passes through as escaped text, so the proof is always producible
    and extraction-safe.
    """
    body = _markdown_to_body(md_text)
    from redactor.web.html_doc import harden_html_text

    return harden_html_text(
        "<!DOCTYPE html><html><head><meta charset='utf-8'></head>"
        f"<body>{body}</body></html>"
    )


# ---------------------------------------------------------------------------
# Renderer
# ---------------------------------------------------------------------------

_H_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^(```|~~~)\s*(\S*)\s*$")
_HR_RE = re.compile(r"^(?:\*{3,}|-{3,}|_{3,})\s*$")
_RAWHTML_RE = re.compile(r"^\s*<([A-Za-z!/][^\s>/]*)")
_BULLET_RE = re.compile(r"^(\s*)([-*+])\s+(.*)$")
_ORDERED_RE = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)")
_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\s][^*]*?)\*(?!\*)|(?<!_)_([^_\s][^_]*?)_(?!_)")
_STRIKE_RE = re.compile(r"~~(.+?)~~")


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _inline(text: str) -> str:
    """Render inline markup: escapes first, then the safe constructs."""
    text = _esc(text)
    # code spans first: their contents must not be re-processed
    spans: list[str] = []

    def stash(m):
        spans.append(f"<code>{m.group(1)}</code>")
        return f"\x00{len(spans) - 1}\x00"

    text = _CODE_RE.sub(stash, text)
    text = _IMAGE_RE.sub(
        lambda m: f'<img alt="{m.group(1)}" src="{m.group(2)}">', text
    )
    text = _LINK_RE.sub(lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', text)
    text = _BOLD_RE.sub(lambda m: f"<strong>{m.group(1) or m.group(2)}</strong>", text)
    text = _ITALIC_RE.sub(lambda m: f"<em>{m.group(1) or m.group(2)}</em>", text)
    text = _STRIKE_RE.sub(lambda m: f"<del>{m.group(1)}</del>", text)
    for i, frag in enumerate(spans):
        text = text.replace(f"\x00{i}\x00", frag)
    return text


def _table_rows(lines: list[str], i: int) -> tuple[list[list[str]], int]:
    """Parse a pipe table starting at ``lines[i]``; returns (rows, next_i)."""
    rows: list[list[str]] = []
    while i < len(lines) and "|" in lines[i]:
        row = [c.strip() for c in lines[i].strip().strip("|").split("|")]
        rows.append(row)
        i += 1
    if len(rows) >= 2 and _TABLE_SEP_RE.match(" ".join(rows[1])):
        return rows[:1] + rows[2:], i
    return [], i


def _markdown_to_body(md_text: str) -> str:
    lines = md_text.split("\n")
    out: list[str] = []
    i, n = 0, len(lines)

    def close_lists(state: list):
        while state:
            out.append(f"</{state.pop()[0]}>")

    list_stack: list[tuple[str, bool]] = []  # (tag, ordered)

    def ensure_list(ordered: bool, indent: int):
        while list_stack and list_stack[-1][1] != ordered:
            out.append(f"</{list_stack.pop()[0]}>")
        if list_stack:
            return
        tag = "ol" if ordered else "ul"
        out.append(f"<{tag}>")
        list_stack.append((tag, ordered))

    while i < n:
        line = lines[i]

        if not line.strip():
            close_lists(list_stack)
            i += 1
            continue

        fence = _FENCE_RE.match(line)
        if fence:
            close_lists(list_stack)
            marker = fence.group(1)
            buf: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith(marker):
                buf.append(lines[i])
                i += 1
            i += 1  # consume closing fence
            cls = f' class="language-{fence.group(2)}"' if fence.group(2) else ""
            out.append(f"<pre><code{cls}>{_esc(chr(10).join(buf))}</code></pre>")
            continue

        heading = _H_RE.match(line)
        if heading:
            close_lists(list_stack)
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            i += 1
            continue

        if _HR_RE.match(line):
            close_lists(list_stack)
            out.append("<hr>")
            i += 1
            continue

        raw = _RAWHTML_RE.match(line)
        if raw:
            # a raw HTML block passes through untouched
            close_lists(list_stack)
            buf = [line]
            i += 1
            while i < n and lines[i].strip():
                buf.append(lines[i])
                i += 1
            out.append("\n".join(buf))
            continue

        quote = _QUOTE_RE.match(line)
        if quote:
            close_lists(list_stack)
            buf: list[str] = []
            while i < n:
                qm = _QUOTE_RE.match(lines[i])
                if not qm:
                    break
                buf.append(qm.group(1))
                i += 1
            out.append(f"<blockquote>{_markdown_to_body(chr(10).join(buf))}</blockquote>")
            continue

        if "|" in line and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
            close_lists(list_stack)
            rows: list[list[str]] = []
            while i < n and "|" in lines[i]:
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            body_rows = rows[2:] if len(rows) >= 2 else rows
            out.append("<table>")
            if rows:
                out.append(
                    "<thead><tr>"
                    + "".join(f"<th>{_inline(c)}</th>" for c in rows[0])
                    + "</tr></thead>"
                )
            if body_rows:
                out.append("<tbody>")
                for row in body_rows:
                    out.append(
                        "<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>"
                    )
                out.append("</tbody>")
            out.append("</table>")
            continue

        bullet = _BULLET_RE.match(line)
        if bullet:
            ensure_list(False, len(bullet.group(1)))
            out.append(f"<li>{_inline(bullet.group(3))}</li>")
            i += 1
            continue

        ordered = _ORDERED_RE.match(line)
        if ordered:
            ensure_list(True, len(ordered.group(1)))
            out.append(f"<li>{_inline(ordered.group(3))}</li>")
            i += 1
            continue

        # paragraph: gather until a blank line or a block-level construct
        close_lists(list_stack)
        buf = [line]
        i += 1
        while i < n and lines[i].strip() and not (
            _H_RE.match(lines[i]) or _FENCE_RE.match(lines[i]) or _HR_RE.match(lines[i])
            or _BULLET_RE.match(lines[i]) or _ORDERED_RE.match(lines[i])
            or _QUOTE_RE.match(lines[i])
            or ("|" in lines[i] and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]))
        ):
            buf.append(lines[i])
            i += 1
        text = " ".join(s.strip() for s in buf)
        out.append(f"<p>{_inline(text)}</p>")

    close_lists(list_stack)
    return "\n".join(out)
