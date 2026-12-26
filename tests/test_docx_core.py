"""DOCX document model, offset-exact replacement, and hardening."""

import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn

from redactor.docx.document import DocxDocument
from redactor.docx.harden import harden_docx
from redactor.docx.redact import apply_docx_replacements

CORPUS = Path(__file__).parent / "corpus" / "docx"


def _make_fixture(path: Path) -> None:
    """Body + table + header + hidden run, with a name split across runs."""
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "CONFIDENTIAL — Acme Holdings LLC"
    p1 = doc.add_paragraph()
    p1.add_run("This Agreement is between ")
    p1.add_run("Margaret ")  # name split across two runs on purpose
    p1.add_run("Ellison and Acme Holdings LLC.")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Contact"
    table.cell(0, 1).text = "m.ellison@acme.example"
    p2 = doc.add_paragraph("Visible tail.")
    hidden = p2.add_run("HIDDEN-SECRET-99")
    rpr = hidden._r.get_or_add_rPr()
    rpr.append(rpr.makeelement(qn("w:vanish"), {}))
    doc.core_properties.author = "Real Author"
    doc.save(str(path))


def test_canonical_text_covers_body_tables_headers(tmp_path):
    path = tmp_path / "fixture.docx"
    _make_fixture(path)
    ddoc = DocxDocument(path)
    assert "Margaret Ellison" in ddoc.text  # joined across runs
    assert "m.ellison@acme.example" in ddoc.text  # table cell
    assert "CONFIDENTIAL — Acme Holdings LLC" in ddoc.text  # header
    # the offset invariant detection relies on
    i = ddoc.text.index("Margaret Ellison")
    assert ddoc.text[i : i + len("Margaret Ellison")] == "Margaret Ellison"


def test_offset_exact_cross_run_replacement(tmp_path):
    path = tmp_path / "fixture.docx"
    _make_fixture(path)
    ddoc = DocxDocument(path)
    target = "Margaret Ellison"
    start = ddoc.text.index(target)
    out = tmp_path / "censored.docx"
    report = apply_docx_replacements(
        path, [(start, start + len(target), "Sarah Chen")], out
    )
    assert report["applied"] == 1
    new_text = DocxDocument(out).text
    assert "Margaret Ellison" not in new_text
    assert "Sarah Chen" in new_text
    # untouched content survives — no carpet-bombing
    assert "m.ellison@acme.example" in new_text
    assert "Acme Holdings LLC" in new_text


def test_occurrence_exact_only_the_edited_occurrence_changes(tmp_path):
    path = tmp_path / "fixture.docx"
    _make_fixture(path)
    ddoc = DocxDocument(path)
    occurrences = []
    idx = ddoc.text.find("Acme Holdings LLC")
    while idx >= 0:
        occurrences.append(idx)
        idx = ddoc.text.find("Acme Holdings LLC", idx + 1)
    assert len(occurrences) == 2  # header + body
    # edit only the body occurrence
    body_at = occurrences[1] if occurrences[1] > occurrences[0] else occurrences[0]
    out = tmp_path / "censored.docx"
    apply_docx_replacements(
        path, [(body_at, body_at + len("Acme Holdings LLC"), "Birch Corp")], out
    )
    new_text = DocxDocument(out).text
    assert new_text.count("Acme Holdings LLC") == 1  # the other occurrence stays
    assert "Birch Corp" in new_text


def test_table_cell_replacement(tmp_path):
    path = tmp_path / "fixture.docx"
    _make_fixture(path)
    ddoc = DocxDocument(path)
    target = "m.ellison@acme.example"
    start = ddoc.text.index(target)
    out = tmp_path / "censored.docx"
    apply_docx_replacements(path, [(start, start + len(target), "x@example.com")], out)
    new_text = DocxDocument(out).text
    assert target not in new_text
    assert "x@example.com" in new_text


def test_harden_strips_hidden_text_and_metadata(tmp_path):
    path = tmp_path / "fixture.docx"
    _make_fixture(path)
    report = harden_docx(path)
    assert report["hidden_runs"] >= 1
    doc = Document(str(path))
    assert doc.core_properties.author == ""
    full = DocxDocument(path).text
    assert "HIDDEN-SECRET-99" not in full
    assert "Visible tail." in full


def test_harden_drops_comment_parts_from_corpus_doc(tmp_path):
    # the ported corpus docs are plain, but hardening must be a no-op-safe pass
    src = CORPUS / "nda_contract.docx"
    work = tmp_path / "nda.docx"
    work.write_bytes(src.read_bytes())
    report = harden_docx(work)
    assert isinstance(report["dropped_parts"], list)
    with zipfile.ZipFile(work) as z:
        names = set(z.namelist())
    assert "word/comments.xml" not in names
    assert "word/document.xml" in names  # still a valid docx


@pytest.mark.parametrize("name", ["nda_contract", "msa_contract", "employment_letter"])
def test_corpus_docs_load_and_index(name):
    ddoc = DocxDocument(CORPUS / f"{name}.docx")
    assert len(ddoc.text) > 100
    assert ddoc.nodes
    # every indexed <w:t> node's recorded span must match the canonical text
    for tn in ddoc.nodes:
        assert ddoc.text[tn.start : tn.end] == (tn.elem.text or "")
