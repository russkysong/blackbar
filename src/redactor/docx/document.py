"""DOCX canonical text + an offset index over the underlying <w:t> nodes.

The analog of pdf/document.py for Word files: one canonical string with a
per-character map back to the actual text-carrying XML nodes, so detection
results (character offsets) translate into exact in-place edits.

Critically, the text is built from a DEEP descendant walk of every text node
— not python-docx's `paragraph.text`/`runs`, which only see *direct-child*
runs of a `<w:p>`. Real contracts hide sensitive text inside containers that
the shallow API misses entirely: hyperlinks, fields (cached results),
smart tags, tracked insertions, content controls (`w:sdt`), tables nested
behind a content control, and textboxes in headers/footers. Anything visible
in Word/LibreOffice must enter this canonical text so it can be redacted
(B-011).

Field *instructions* (`w:instrText`) are split into two cases (B-012). A
`w:instrText` enclosed in a proper field (`w:fldChar` begin..end) is a field
*code* — Word interprets it and renders only the result, so it stays OUT of
canonical text (no field-code pollution of prose). But an **unframed**
`w:instrText` (field_depth 0, e.g. an orphaned/malformed field) renders its
literal characters in Word and LibreOffice — so it IS visible text and must
enter canonical text to be detected, redacted, and verified. The depth-aware
walk below makes exactly that distinction. Field *instructions* still hiding
in framed codes (`w:instr`) and tracked *deletions* (`w:delText`) are
non-visible carriers, handled by the scrub pass in redact.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from lxml import etree

_W_P = qn("w:p")
_W_T = qn("w:t")
_W_TAB = qn("w:tab")
_W_BR = qn("w:br")
_W_CR = qn("w:cr")
_W_FLDCHAR = qn("w:fldChar")
_W_FLDCHARTYPE = qn("w:fldCharType")
_W_INSTRTEXT = qn("w:instrText")
# fldChar/instrText are walked too (B-012) so the depth-aware pass can tell a
# framed field code from an unframed (rendered) instruction. They produce no
# text output except an unframed instrText, which is emitted like a <w:t>.
_LEAF_TAGS = (_W_T, _W_TAB, _W_BR, _W_CR, _W_FLDCHAR, _W_INSTRTEXT)
# Tags that carry canonical text and get a TextNode (offset-editable).
_TEXT_TAGS = (_W_T, _W_INSTRTEXT)
_NOTE_CONTENT_TYPE_MARKERS = ("footnotes+xml", "endnotes+xml")
_NOTE_RELTYPE_SUFFIXES = ("/footnotes", "/endnotes")


def _is_note_part(part) -> bool:
    ct = (getattr(part, "content_type", "") or "").lower()
    return any(marker in ct for marker in _NOTE_CONTENT_TYPE_MARKERS)


def _related_note_parts(doc: Document):
    rels = getattr(doc.part, "rels", None)
    if not rels:
        return
    values = rels.values() if hasattr(rels, "values") else rels
    for rel in values:
        reltype = (getattr(rel, "reltype", "") or "").lower()
        if any(reltype.endswith(suffix) for suffix in _NOTE_RELTYPE_SUFFIXES):
            target = getattr(rel, "target_part", None)
            if target is not None:
                yield target


def _package_parts(doc: Document):
    package = getattr(doc.part, "package", None)
    if package is None:
        return ()
    parts = getattr(package, "parts", None)
    if parts is None:
        return ()
    if hasattr(parts, "values"):
        return parts.values()
    return parts


def _load_part_element(part):
    """XmlPart exposes .element; generic OPC parts only expose .blob."""
    elem = getattr(part, "element", None)
    if elem is not None:
        return elem, False
    blob = getattr(part, "blob", None)
    if not blob:
        return None, False
    return parse_xml(blob), True


def story_roots(doc: Document) -> tuple[list, list[tuple[object, object]]]:
    """Visible story parts plus generic footnote/endnote parts that need a blob flush."""
    roots: list = []
    flushable: list[tuple[object, object]] = []
    seen: set[int] = set()
    body = doc.element.body
    seen.add(id(body))
    roots.append(body)
    for section in doc.sections:
        for hf_attr in (
            "header", "footer",
            "first_page_header", "first_page_footer",
            "even_page_header", "even_page_footer",
        ):
            hf = getattr(section, hf_attr, None)
            if hf is None:
                continue
            try:
                elem = hf.part.element
            except Exception:
                continue
            if id(elem) not in seen:
                seen.add(id(elem))
                roots.append(elem)
    ordered: list = []
    seen_part_ids: set[int] = set()
    for part in _related_note_parts(doc):
        if id(part) in seen_part_ids:
            continue
        seen_part_ids.add(id(part))
        ordered.append(part)
    for part in _package_parts(doc):
        if id(part) in seen_part_ids or not _is_note_part(part):
            continue
        seen_part_ids.add(id(part))
        ordered.append(part)
    for part in ordered:
        elem, needs_flush = _load_part_element(part)
        if elem is None or id(elem) in seen:
            continue
        seen.add(id(elem))
        roots.append(elem)
        if needs_flush:
            flushable.append((part, elem))
    return roots, flushable


def flush_story_parts(flushable: list[tuple[object, object]]) -> None:
    for part, element in flushable:
        xml = etree.tostring(
            element, xml_declaration=True, encoding="UTF-8", standalone=True
        )
        try:
            part.blob = xml
        except AttributeError:
            part._blob = xml


def iter_story_roots(doc: Document):
    """Body, distinct headers/footers, footnotes, and endnotes."""
    roots, _ = story_roots(doc)
    return iter(roots)


def _roots(doc: Document):
    roots, _ = story_roots(doc)
    return roots


def _nearest_p(node):
    el = node
    while el is not None and el.tag != _W_P:
        el = el.getparent()
    return el


_W_DELTEXT = qn("w:delText")
_W_FLDSIMPLE = qn("w:fldSimple")
_W_INSTR = qn("w:instr")


def carrier_text(path: str | Path) -> str:
    """All non-visible carrier text in a .docx: field instructions
    (`w:instrText`, `w:fldSimple/@w:instr`) and tracked deletions
    (`w:delText`), across body + distinct header/footer parts.

    This is the verification seam (B-012): the export gate scans it for any
    accepted-original surface that survived in a carrier the visible canonical
    text — and thus the proof and the offset edits — never covered. Unframed
    instrText is also part of the visible canonical text now, but including it
    here too is harmless (belt and suspenders).

    Consecutive `instrText` nodes are concatenated with NO separator: Word
    splits a single field instruction across runs at arbitrary points (even
    mid-token), so a literal can straddle two nodes. Joining with a separator
    would hide such a split literal from the whitespace-squashed gate scan.
    Distinct carriers (a tracked deletion, or instrText after a deletion) are
    kept on separate chunks."""
    doc = Document(str(Path(path)))
    chunks: list[str] = []
    for root in _roots(doc):
        instr_buf: list[str] = []
        for node in root.iter(_W_INSTRTEXT, _W_DELTEXT):
            if node.tag == _W_INSTRTEXT:
                instr_buf.append(node.text or "")
                continue
            if instr_buf:
                chunks.append("".join(instr_buf))
                instr_buf = []
            if node.text:
                chunks.append(node.text)
        if instr_buf:
            chunks.append("".join(instr_buf))
        for fld in root.iter(_W_FLDSIMPLE):
            instr = fld.get(_W_INSTR)
            if instr:
                chunks.append(instr)
    return "\n".join(chunks)


@dataclass(frozen=True)
class TextNode:
    """One <w:t> element and the span of canonical text it carries."""

    start: int
    end: int  # exclusive
    elem: object  # the lxml <w:t> element (edit .text in place)


class DocxDocument:
    """Canonical text built from a deep <w:t> walk, with an offset->node index.

    `text` is the canonical string (paragraphs joined by "\\n", tabs/breaks as
    their literal chars). `nodes` maps offset ranges to the <w:t> elements that
    redaction edits in place.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.doc = Document(str(self.path))
        self.nodes: list[TextNode] = []
        self.roots, self._flushable = story_roots(self.doc)
        self.text = self._build()

    def flush(self) -> None:
        flush_story_parts(self._flushable)

    def _build(self) -> str:
        # 1. Collect every VISIBLE text leaf across all parts, grouped into
        #    "paragraph units" by nearest-ancestor <w:p>, in document order.
        #    A per-root field_depth (fldChar begin +1 / end -1) distinguishes a
        #    framed field code from an unframed (rendered) instruction (B-012):
        #    fldChar itself emits nothing; a framed instrText (depth>0) is a
        #    field code and skipped; an unframed instrText (depth 0) renders and
        #    is kept; a field RESULT <w:t> (depth>0) is visible and kept.
        units: list[list] = []
        for root in self.roots:
            current_p = None
            unit: list = []
            field_depth = 0
            for leaf in root.iter(*_LEAF_TAGS):
                if leaf.tag == _W_FLDCHAR:
                    kind = leaf.get(_W_FLDCHARTYPE)
                    if kind == "begin":
                        field_depth += 1
                    elif kind == "end":
                        field_depth = max(0, field_depth - 1)
                    continue  # field boundaries carry no text
                if leaf.tag == _W_INSTRTEXT and field_depth > 0:
                    continue  # framed field code: interpreted, not rendered
                p = _nearest_p(leaf)
                if p is not current_p:
                    if unit:
                        units.append(unit)
                    unit = []
                    current_p = p
                unit.append(leaf)
            if unit:
                units.append(unit)

        # 2. Concatenate, joining paragraph units with "\n" and recording the
        #    canonical span of each text node (<w:t> and unframed <w:instrText>).
        parts: list[str] = []
        offset = 0
        for i, unit in enumerate(units):
            if i > 0:
                parts.append("\n")
                offset += 1
            for leaf in unit:
                if leaf.tag in _TEXT_TAGS:
                    t = leaf.text or ""
                    self.nodes.append(TextNode(offset, offset + len(t), leaf))
                    parts.append(t)
                    offset += len(t)
                elif leaf.tag == _W_TAB:
                    parts.append("\t")
                    offset += 1
                else:  # w:br / w:cr
                    parts.append("\n")
                    offset += 1
        return "".join(parts)
