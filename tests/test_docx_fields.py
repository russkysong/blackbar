"""B-012: DOCX field-instruction redaction hole.

A sensitive literal can hide in a field instruction (`w:instrText`,
`w:fldSimple/@w:instr`). An UNFRAMED instrText (no surrounding `fldChar`
begin/end) renders its literal in Word/LibreOffice, so it must enter canonical
text and be redacted like any visible run; previously it survived into the PDF
proof AND passed verification. A FRAMED instrText is an interpreted field code
(only the result renders) and must stay OUT of canonical text. Data-bearing
field codes (HYPERLINK targets, etc.) are neutralized by hardening; structural
fields (PAGE/REF/TOC) are preserved. A carrier-text gate turns any survivor in
a non-visible carrier into a loud export failure.
"""

import re
import zipfile

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from redactor.docx.document import DocxDocument, carrier_text
from redactor.docx.harden import harden_docx
from redactor.docx.redact import apply_docx_replacements

TOK = "ZQXTOKEN"


def _append(paragraph, xml: str) -> None:
    paragraph._p.append(parse_xml(xml))


def _append_runs(paragraph, runs_xml: str) -> None:
    """Append a multi-run fragment (e.g. a complex field's begin/code/sep/
    result/end runs) — parse_xml needs a single root, so wrap then unwrap."""
    wrapper = parse_xml(f"<w:wrapper {nsdecls('w')}>{runs_xml}</w:wrapper>")
    for child in list(wrapper):
        paragraph._p.append(child)


def _raw_field_occurrences(path) -> int:
    """Count TOK across visible text and field/deletion carriers."""
    total = 0
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if not n.endswith(".xml"):
                continue
            xml = z.read(n).decode("utf-8", "ignore")
            for m in re.findall(
                r"<w:(?:t|delText|instrText)[^>]*>([^<]*)</w:(?:t|delText|instrText)>", xml
            ):
                total += m.count(TOK)
            for instr in re.findall(r'w:instr="([^"]*)"', xml):
                total += instr.count(TOK)
    return total


def _unframed(text: str) -> str:
    """A bare instrText run with no surrounding fldChar — renders literally."""
    return (
        f"<w:r {nsdecls('w')}><w:instrText xml:space='preserve'>{text}"
        f"</w:instrText></w:r>"
    )


def _framed_field(code: str, result: str) -> str:
    """A proper complex field: begin / instrText code / separate / result / end."""
    return (
        f"<w:r {nsdecls('w')}><w:fldChar w:fldCharType='begin'/></w:r>"
        f"<w:r {nsdecls('w')}><w:instrText xml:space='preserve'>{code}</w:instrText></w:r>"
        f"<w:r {nsdecls('w')}><w:fldChar w:fldCharType='separate'/></w:r>"
        f"<w:r {nsdecls('w')}><w:t xml:space='preserve'>{result}</w:t></w:r>"
        f"<w:r {nsdecls('w')}><w:fldChar w:fldCharType='end'/></w:r>"
    )


# --- Stage 1: depth-aware canonical text ------------------------------------


def test_unframed_instrtext_enters_canonical_and_redacts(tmp_path):
    path = tmp_path / "unframed.docx"
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("Visible lead. ")
    _append(p, _unframed(f" bare {TOK} instruction "))
    doc.save(str(path))

    ddoc = DocxDocument(path)
    assert f"bare {TOK} instruction" in ddoc.text  # now visible to detection

    edits = [(m.start(), m.start() + len(TOK), "[X]") for m in re.finditer(TOK, ddoc.text)]
    assert edits
    out = tmp_path / "censored.docx"
    apply_docx_replacements(path, edits, out)
    assert TOK not in DocxDocument(out).text
    assert _raw_field_occurrences(out) == 0  # gone from the raw XML too


def test_framed_field_code_excluded_but_result_kept(tmp_path):
    path = tmp_path / "framed.docx"
    doc = Document()
    p = doc.add_paragraph()
    _append_runs(p, _framed_field(f" MERGEFIELD {TOK}_code ", f"result {TOK} shown"))
    doc.save(str(path))

    text = DocxDocument(path).text
    assert f"{TOK}_code" not in text  # the field CODE must not pollute prose
    assert f"result {TOK} shown" in text  # the rendered RESULT is visible


# --- Stage 2: harden neutralizes data-bearing fields ------------------------


def _instr_blob(path) -> str:
    body = DocxDocument(path).doc.element.body
    return " ".join((n.text or "") for n in body.iter(qn("w:instrText")))


def test_harden_strips_hyperlink_target_keeps_structural(tmp_path):
    path = tmp_path / "fields.docx"
    doc = Document()
    p = doc.add_paragraph()
    _append_runs(p, _framed_field(' HYPERLINK "http://secret.example/SECRETPATH" ', "click here"))
    p2 = doc.add_paragraph()
    _append_runs(p2, _framed_field(" PAGE ", "1"))
    p3 = doc.add_paragraph()
    _append_runs(p3, _framed_field(" REF _Ref12345 ", "see above"))
    doc.save(str(path))

    report = harden_docx(path)
    assert report["neutralized_fields"] >= 1
    blob = _instr_blob(path)
    assert "SECRETPATH" not in blob  # data-bearing target stripped
    assert "secret.example" not in blob
    assert "HYPERLINK" in blob  # keyword preserved so the field is still valid
    assert "PAGE" in blob and "REF" in blob  # structural fields untouched


def test_harden_strips_fldsimple_data_bearing(tmp_path):
    path = tmp_path / "fldsimple.docx"
    doc = Document()
    p = doc.add_paragraph()
    _append(
        p,
        f"<w:fldSimple {nsdecls('w')} w:instr=' DOCPROPERTY \"Secret {TOK} value\" '>"
        f"<w:r><w:t>cached</w:t></w:r></w:fldSimple>",
    )
    doc.save(str(path))
    harden_docx(path)
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    assert TOK not in xml  # the data-bearing argument is gone
    assert "DOCPROPERTY" in xml  # keyword kept


# --- Stage 3: carrier-text verification net ---------------------------------


def test_carrier_text_reads_field_and_deletion_carriers(tmp_path):
    path = tmp_path / "carriers.docx"
    doc = Document()
    p = doc.add_paragraph()
    _append_runs(p, _framed_field(f" QUOTE \"{TOK}_in_code\" ", "shown"))
    _append(
        p,
        f"<w:del {nsdecls('w')} w:id='3' w:author='x' w:date='2020-01-01T00:00:00Z'>"
        f"<w:r><w:delText xml:space='preserve'>deleted {TOK}_del text</w:delText></w:r></w:del>",
    )
    doc.save(str(path))
    blob = carrier_text(path)
    assert f"{TOK}_in_code" in blob
    assert f"{TOK}_del" in blob


def test_gate_flags_split_literal_carrier_survivor(tmp_path):
    """A literal split across two instrText nodes evades the per-node scrub but
    is caught by the concatenated carrier scan — the export gate must fail."""
    from redactor.office.service import _native_reread_leaks

    secret = "AcmeSecret"
    path = tmp_path / "split.docx"
    doc = Document()
    p = doc.add_paragraph()
    # the secret straddles two framed instrText nodes: "Acme" + "Secret"
    _append_runs(
        p,
        f"<w:r {nsdecls('w')}><w:fldChar w:fldCharType='begin'/></w:r>"
        f"<w:r {nsdecls('w')}><w:instrText xml:space='preserve'> QUOTE \"Acme</w:instrText></w:r>"
        f"<w:r {nsdecls('w')}><w:instrText xml:space='preserve'>Secret\" </w:instrText></w:r>"
        f"<w:r {nsdecls('w')}><w:fldChar w:fldCharType='end'/></w:r>",
    )
    doc.save(str(path))
    # secret is NOT in visible canonical text (framed code), so read_text is clean
    assert secret not in DocxDocument(path).text
    leaks = _native_reread_leaks("docx", path, [secret])
    assert leaks and "carrier survivor" in leaks[0]


# --- Stage 4: end-to-end proof regression (the original headline leak) -------


def test_unframed_instrtext_redacted_from_pdf_proof(tmp_path):
    """The B-012 headline: a sensitive literal in an unframed instrText used to
    render into the 'verified-safe' PDF proof AND pass verification. After the
    fix it must be detected, redacted, gone from the proof, and the export safe."""
    import pytest

    from redactor.office.convert import proof_available_for

    if not proof_available_for(".docx"):
        pytest.skip("no PDF proof backend for DOCX")

    import fitz

    import redactor.service as service
    from redactor.session.store import SessionStore

    org = "Globex Industries Inc."
    path = tmp_path / "leaky.docx"
    doc = Document()
    doc.add_paragraph("This contract references a counterparty.")
    p = doc.add_paragraph()
    p.add_run("Lead-in. ")
    _append(p, _unframed(f" {org} hidden in an orphaned field "))
    doc.save(str(path))

    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("leaky.docx", path.read_bytes())
    # search-and-redact accepts every canonical occurrence — including the one
    # now exposed inside the unframed instrText.
    created = service.redact_text_everywhere(store, doc_id, org)
    assert created, "the unframed-instrText occurrence must be in canonical text"

    out, _, result = service.export_document(store, doc_id, mode="box")
    assert result.safe
    proof = " ".join(page.get_text() for page in fitz.open(out))
    assert org not in proof  # the headline leak is closed
    # and the censored .docx itself no longer carries it (visible or carrier)
    censored = store.censored_office(doc_id, "docx")
    assert org not in DocxDocument(censored).text
    assert org not in carrier_text(censored)
