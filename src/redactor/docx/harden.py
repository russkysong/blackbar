"""Strip hidden data from a censored .docx before proof generation.

Ported from local/task1 (src/ai_redactor/core/docx_redaction.py). A censored
.docx still ships data a human reviewer can't see in the visible text and
that the PDF proof would not reveal either:

- document metadata (author, last-modified-by, title, company, comments)
- comments and commenter identities
- tracked changes (the original, pre-edit text lives in <w:del>)
- hidden text (runs marked <w:vanish>)
- data-bearing field instructions: a HYPERLINK target URL, an INCLUDETEXT /
  INCLUDEPICTURE source path, a QUOTE/FILLIN/ASK/DOCPROPERTY/DOCVARIABLE
  literal — hidden in the field code, never shown, persisting in the file
  (B-012). Structural fields (PAGE/NUMPAGES/TOC/REF/PAGEREF/SEQ/STYLEREF/
  DATE/TIME) are preserved verbatim so fields and the proof keep working.

For legal use this is a worse leak than a missed visible entity, so it is
stripped from the censored output before the proof is generated.
"""

from __future__ import annotations

import re
import tempfile
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from redactor.docx.document import flush_story_parts, story_roots

# Package parts that hold comments / commenter identities / custom metadata.
_DROP_PARTS = {
    "word/comments.xml",
    "word/commentsExtended.xml",
    "word/commentsIds.xml",
    "word/commentsExtensible.xml",
    "word/people.xml",
    "docProps/custom.xml",
}


# Fields whose instruction carries user data that never renders: strip the
# arguments, keep only the field keyword. Conservative, curated allow-by-name.
_DATA_BEARING_FIELDS = {
    "HYPERLINK", "INCLUDETEXT", "INCLUDEPICTURE", "IMPORT", "QUOTE",
    "DDE", "DDEAUTO", "FILLIN", "ASK", "DOCPROPERTY", "DOCVARIABLE", "LINK",
}

_W_FLDCHAR = qn("w:fldChar")
_W_FLDCHARTYPE = qn("w:fldCharType")
_W_INSTRTEXT = qn("w:instrText")
_W_FLDSIMPLE = qn("w:fldSimple")
_W_INSTR = qn("w:instr")


def _neutralized_instruction(instr: str) -> str | None:
    """Keyword-only rewrite of a data-bearing field instruction (arguments
    dropped); None to leave a structural field verbatim."""
    tokens = instr.strip().split()
    if not tokens:
        return None
    keyword = tokens[0].upper()
    if keyword in _DATA_BEARING_FIELDS:
        return f" {keyword} "
    return None


def _neutralize_field_instructions(root) -> int:
    """Strip data-bearing arguments from field instructions in `root`.

    Handles both simple fields (`w:fldSimple/@w:instr`) and complex fields
    (`w:instrText` runs between `fldChar begin` and `separate`/`end`). A
    complex field's instruction may be split across several instrText nodes;
    they are reassembled, classified, and — if data-bearing — collapsed to the
    keyword on the first node with the rest blanked."""
    count = 0
    for fld in root.iter(_W_FLDSIMPLE):
        instr = fld.get(_W_INSTR)
        if not instr:
            continue
        neutral = _neutralized_instruction(instr)
        if neutral is not None and neutral != instr:
            fld.set(_W_INSTR, neutral)
            count += 1

    stack: list[dict] = []  # nested complex fields: {"nodes": [...], "code": bool}
    for el in root.iter(_W_FLDCHAR, _W_INSTRTEXT):
        if el.tag == _W_FLDCHAR:
            kind = el.get(_W_FLDCHARTYPE)
            if kind == "begin":
                stack.append({"nodes": [], "code": True})
            elif kind == "separate" and stack:
                stack[-1]["code"] = False  # result region begins
            elif kind == "end" and stack:
                count += _neutralize_complex_field(stack.pop()["nodes"])
        elif stack and stack[-1]["code"]:
            stack[-1]["nodes"].append(el)
    return count


def _neutralize_complex_field(nodes: list) -> int:
    if not nodes:
        return 0
    neutral = _neutralized_instruction("".join(n.text or "" for n in nodes))
    if neutral is None:
        return 0
    nodes[0].text = neutral
    for n in nodes[1:]:
        n.text = ""
    return 1


def _clear_core_properties(doc: Document) -> None:
    cp = doc.core_properties
    for attr in (
        "author", "last_modified_by", "comments", "category", "content_status",
        "identifier", "keywords", "language", "subject", "title", "version",
    ):
        try:
            setattr(cp, attr, "")
        except Exception:
            pass


def _scrub_element(root) -> dict:
    """Accept tracked changes (drop <w:del>, unwrap <w:ins>), remove hidden
    runs (<w:vanish>) and comment anchors. Returns removal counts."""
    counts = {"tracked_del": 0, "tracked_ins": 0, "hidden_runs": 0, "comment_refs": 0}

    for el in root.findall(".//" + qn("w:del")):
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)
            counts["tracked_del"] += 1

    for ins in root.findall(".//" + qn("w:ins")):
        parent = ins.getparent()
        if parent is None:
            continue
        idx = list(parent).index(ins)
        for child in list(ins):
            parent.insert(idx, child)
            idx += 1
        parent.remove(ins)
        counts["tracked_ins"] += 1

    for r in root.findall(".//" + qn("w:r")):
        rpr = r.find(qn("w:rPr"))
        if rpr is not None and rpr.find(qn("w:vanish")) is not None:
            parent = r.getparent()
            if parent is not None:
                parent.remove(r)
                counts["hidden_runs"] += 1

    for tag in ("w:commentRangeStart", "w:commentRangeEnd", "w:commentReference"):
        for c in root.findall(".//" + qn(tag)):
            parent = c.getparent()
            if parent is not None:
                parent.remove(c)
                counts["comment_refs"] += 1

    return counts


def _harden_doc_object(doc: Document) -> dict:
    _clear_core_properties(doc)
    report = {
        "tracked_del": 0, "tracked_ins": 0, "hidden_runs": 0,
        "comment_refs": 0, "neutralized_fields": 0,
    }
    roots, flushable = story_roots(doc)
    seen = set()
    for root in roots:
        if id(root) in seen:  # linked header/footer parts are shared
            continue
        seen.add(id(root))
        for k, v in _scrub_element(root).items():
            report[k] += v
        report["neutralized_fields"] += _neutralize_field_instructions(root)
    flush_story_parts(flushable)
    return report


def _zip_strip_docx(path: Path) -> list[str]:
    """Drop comment/people/custom parts and clean dangling references in
    [Content_Types].xml and .rels; blank Company/Manager in app.xml."""
    path = Path(path)
    with zipfile.ZipFile(path) as zin:
        names = set(zin.namelist())
    drop = {n for n in names if n in _DROP_PARTS}
    if not drop and "docProps/app.xml" not in names:
        return []

    with tempfile.NamedTemporaryFile(suffix=path.suffix, dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                name = item.filename
                if name in drop:
                    continue
                data = zin.read(name)
                if name == "[Content_Types].xml":
                    text = data.decode("utf-8", "ignore")
                    for part in drop:
                        text = re.sub(
                            r'<Override PartName="/' + re.escape(part) + r'"[^>]*/>', "", text
                        )
                    data = text.encode("utf-8")
                elif name.endswith(".rels"):
                    text = data.decode("utf-8", "ignore")
                    for part in drop:
                        base = part.split("/")[-1]
                        text = re.sub(
                            r'<Relationship[^>]*Target="[^"]*' + re.escape(base) + r'"[^>]*/>',
                            "",
                            text,
                        )
                    data = text.encode("utf-8")
                elif name == "docProps/app.xml":
                    text = data.decode("utf-8", "ignore")
                    text = re.sub(r"<Company>.*?</Company>", "<Company></Company>", text, flags=re.DOTALL)
                    text = re.sub(r"<Manager>.*?</Manager>", "<Manager></Manager>", text, flags=re.DOTALL)
                    data = text.encode("utf-8")
                zout.writestr(item, data)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return sorted(drop)


def harden_docx(path: str | Path) -> dict:
    """Strip metadata, comments, tracked changes, and hidden text in place.
    Call on the censored output before proof generation. Returns a report."""
    path = Path(path)
    doc = Document(str(path))
    report = _harden_doc_object(doc)
    doc.save(str(path))
    report["dropped_parts"] = _zip_strip_docx(path)
    return report
