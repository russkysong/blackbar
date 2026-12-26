"""Offset-exact censored replacement inside a .docx.

Edits are character ranges over DocxDocument's canonical text, so the same
occurrence-aware review decisions that drive PDF redaction drive the DOCX
edit — no term-dict re-matching, no accidental over-replacement.

Redaction edits the underlying <w:t> XML nodes in place by offset (via the
deep-walk index in DocxDocument.nodes), which reaches text the python-docx
`Run` API cannot see — inside hyperlinks, fields, smart tags, tracked
insertions, content controls, nested tables, and textboxes. A span may cross
several nodes (Word splits text arbitrarily): the replacement is emitted at
the start node and the matched characters are removed from every node they
touch. A final scrub pass neutralizes redacted literals hiding in
non-visible carriers — field instructions (`w:instrText`, `w:instr`) and
tracked deletions (`w:delText`).
"""

from __future__ import annotations

from pathlib import Path

from docx.oxml.ns import qn

from redactor.docx.document import DocxDocument

_W_INSTRTEXT = qn("w:instrText")
_W_DELTEXT = qn("w:delText")
_W_INSTR = qn("w:instr")
_W_FLDSIMPLE = qn("w:fldSimple")


def apply_docx_replacements(
    src: str | Path,
    edits: list[tuple[int, int, str]],
    out: str | Path,
) -> dict:
    """Apply (start, end, replacement) edits to a copy of src.

    Offsets index DocxDocument(src).text. Returns
    {"applied": int, "scrubbed_carriers": int}."""
    ddoc = DocxDocument(src)
    n = len(ddoc.text)
    for start, end, _ in edits:
        if not 0 <= start < end <= n + 1:
            raise ValueError(f"edit ({start}, {end}) outside canonical text")

    # Per <w:t> node, collect the covered local offsets and the replacement
    # emit points (a replacement is emitted once, at the global edit start).
    covered: dict[int, set] = {}
    emit_at: dict[int, dict] = {}
    originals: set[str] = set()
    node_by_id = {id(tn.elem): tn for tn in ddoc.nodes}

    for start, end, replacement in edits:
        originals.add(ddoc.text[start:end])
        for tn in ddoc.nodes:
            if tn.start >= end or tn.end <= start:
                continue
            local_cov = covered.setdefault(id(tn.elem), set())
            lo = max(start, tn.start) - tn.start
            hi = min(end, tn.end) - tn.start
            local_cov.update(range(lo, hi))
            if start >= tn.start and replacement:
                emit_at.setdefault(id(tn.elem), {})[start - tn.start] = replacement

    for elem_id, cov in covered.items():
        tn = node_by_id[elem_id]
        emits = emit_at.get(elem_id, {})
        text = tn.elem.text or ""
        buf = []
        for i, ch in enumerate(text):
            if i in emits:
                buf.append(emits[i])
            if i not in cov:
                buf.append(ch)
        if len(text) in emits:  # replacement anchored at node end
            buf.append(emits[len(text)])
        tn.elem.text = "".join(buf)

    scrubbed = _scrub_carriers(originals, ddoc.roots)
    ddoc.flush()
    ddoc.doc.save(str(out))
    return {"applied": len(edits), "scrubbed_carriers": scrubbed}


def _scrub_carriers(originals: set[str], roots) -> int:
    """Remove redacted literals from non-visible carriers that the canonical
    text (and thus the offset edits) does not cover: field instructions
    (`w:instrText`, `w:fldSimple/@w:instr`) and tracked deletions
    (`w:delText`). Substring replacement, scoped strictly to redacted
    originals, so nothing else is touched."""
    literals = sorted((o for o in originals if o.strip()), key=len, reverse=True)
    if not literals:
        return 0
    count = 0
    seen = set()
    for root in roots:
        if id(root) in seen:
            continue
        seen.add(id(root))
        for node in root.iter(_W_INSTRTEXT, _W_DELTEXT):
            if node.text and any(lit in node.text for lit in literals):
                new = node.text
                for lit in literals:
                    new = new.replace(lit, "[REDACTED]")
                node.text = new
                count += 1
        for node in root.iter(_W_FLDSIMPLE):
            instr = node.get(_W_INSTR)
            if instr and any(lit in instr for lit in literals):
                for lit in literals:
                    instr = instr.replace(lit, "[REDACTED]")
                node.set(_W_INSTR, instr)
                count += 1
    return count
