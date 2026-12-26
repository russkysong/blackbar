"""B-011 regression: sensitive text hidden in non-direct-child containers
(hyperlinks, fields, smart tags, tracked insertions, content controls,
textboxes) must be reached by the deep-walk canonical text and redacted.

These structures are built with raw OOXML because python-docx's high-level
API cannot create (or even see) them — which was exactly the bug.
"""

import re
import zipfile

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from redactor.docx.document import DocxDocument
from redactor.docx.redact import apply_docx_replacements

TOK = "ZQXTOKEN"


def _run_xml(text: str) -> str:
    return f"<w:r {nsdecls('w')}><w:t xml:space='preserve'>{text}</w:t></w:r>"


def _append(paragraph, xml: str) -> None:
    paragraph._p.append(parse_xml(xml))


def _build_nested(path) -> None:
    doc = Document()
    p = doc.add_paragraph()
    p.add_run(f"Plain {TOK} run. ")  # ordinary run (control)
    # hyperlink wrapped in a smartTag (NOT a direct child of w:p)
    _append(p, f"<w:smartTag {nsdecls('w')} w:element='place'>"
               f"<w:hyperlink>{_run_xml(f'link {TOK} text')}</w:hyperlink></w:smartTag>")
    # field with a cached result run
    _append(p, f"<w:fldSimple {nsdecls('w')} w:instr='REF bm'>"
               f"{_run_xml(f'field {TOK} cached')}</w:fldSimple>")
    # tracked insertion wrapper
    _append(p, f"<w:ins {nsdecls('w')} w:id='9' w:author='x' w:date='2020-01-01T00:00:00Z'>"
               f"{_run_xml(f'inserted {TOK} run')}</w:ins>")

    # a textbox paragraph carrying the token (w:txbxContent)
    p2 = doc.add_paragraph()
    _append(p2, f"<w:r {nsdecls('w')}><mc:AlternateContent "
                f"xmlns:mc='http://schemas.openxmlformats.org/markup-compatibility/2006'>"
                f"<mc:Fallback><w:pict xmlns:v='urn:schemas-microsoft-com:vml'>"
                f"<v:shape><v:textbox><w:txbxContent>"
                f"<w:p>{_run_xml(f'textbox {TOK} body')}</w:p>"
                f"</w:txbxContent></v:textbox></v:shape></w:pict></mc:Fallback>"
                f"</mc:AlternateContent></w:r>")
    doc.save(str(path))


def _raw_wt_occurrences(path) -> int:
    """Count TOK inside <w:t>/<w:delText>/<w:instrText> across all parts."""
    total = 0
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if not n.endswith(".xml"):
                continue
            xml = z.read(n).decode("utf-8", "ignore")
            for m in re.findall(r"<w:(?:t|delText|instrText)[^>]*>([^<]*)</w:(?:t|delText|instrText)>", xml):
                total += m.count(TOK)
            # fldSimple instr attribute
            for instr in re.findall(r'w:instr="([^"]*)"', xml):
                total += instr.count(TOK)
    return total


def test_deep_walk_sees_nested_text(tmp_path):
    path = tmp_path / "nested.docx"
    _build_nested(path)
    text = DocxDocument(path).text
    # every nested occurrence is now visible in canonical text
    for ctx in ["Plain", "link", "field", "inserted", "textbox"]:
        assert f"{ctx} {TOK}" in text, f"missing {ctx} occurrence: {text!r}"


def test_redaction_removes_all_nested_occurrences(tmp_path):
    path = tmp_path / "nested.docx"
    _build_nested(path)
    ddoc = DocxDocument(path)
    edits = [(m.start(), m.start() + len(TOK), "[X]") for m in re.finditer(TOK, ddoc.text)]
    assert len(edits) >= 5
    out = tmp_path / "censored.docx"
    apply_docx_replacements(path, edits, out)
    # neither canonical text nor any raw <w:t>/<w:delText>/<w:instrText> retains it
    assert TOK not in DocxDocument(out).text
    assert _raw_wt_occurrences(out) == 0


def test_field_instruction_and_deltext_scrubbed(tmp_path):
    path = tmp_path / "carriers.docx"
    doc = Document()
    p = doc.add_paragraph()
    p.add_run(f"Visible {TOK}.")
    # token in a field instruction and in tracked-deleted text (not visible,
    # not in canonical text) — must be scrubbed via the carrier pass
    _append(p, f"<w:fldSimple {nsdecls('w')} w:instr='REF {TOK}_bm'>{_run_xml('result')}</w:fldSimple>")
    _append(p, f"<w:del {nsdecls('w')} w:id='3' w:author='x' w:date='2020-01-01T00:00:00Z'>"
               f"<w:r><w:delText xml:space='preserve'>deleted {TOK} text</w:delText></w:r></w:del>")
    doc.save(str(path))
    ddoc = DocxDocument(path)
    edits = [(m.start(), m.start() + len(TOK), "[X]") for m in re.finditer(TOK, ddoc.text)]
    out = tmp_path / "censored.docx"
    report = apply_docx_replacements(path, edits, out)
    assert report["scrubbed_carriers"] >= 2
    assert _raw_wt_occurrences(out) == 0
