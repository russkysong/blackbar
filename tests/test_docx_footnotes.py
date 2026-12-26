"""Visible DOCX footnotes/endnotes must enter canonical text and be removable."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from redactor.docx.document import DocxDocument
from redactor.docx.redact import apply_docx_replacements

SECRET = "ZypherFootnote99"
SAFE = "Public clause remains."


def _inject_note(
    src: Path, dest: Path, *, part: str, reltype: str, secret: str, xml_name: str | None = None
) -> None:
    xml_name = xml_name or f"{part}.xml"
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:{part} xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:{part[:-1]} w:id="1"><w:p><w:r><w:t>{secret}</w:t></w:r></w:p></w:{part[:-1]}>'
        f"</w:{part}>"
    )
    content_type = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml."
        f"{part}+xml"
    )
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(
                    b"</Types>",
                    (
                        f'<Override PartName="/word/{xml_name}" '
                        f'ContentType="{content_type}"/></Types>'
                    ).encode(),
                )
            elif item.filename == "word/_rels/document.xml.rels":
                data = data.replace(
                    b"</Relationships>",
                    (
                        f'<Relationship Id="rId{part.title()}" '
                        f'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{reltype}" '
                        f'Target="{xml_name}"/></Relationships>'
                    ).encode(),
                )
            zout.writestr(item, data)
        zout.writestr(f"word/{xml_name}", xml.encode())


def test_selected_edit_check_still_blocks_an_unselected_split_run_note(tmp_path):
    from redactor.office.service import _native_reread_leaks

    src = tmp_path / "body.docx"
    doc = Document(); doc.add_paragraph("Selected: [REDACTED]."); doc.save(src)
    noted = tmp_path / "notes.docx"
    split = SECRET.replace("Footnote", "</w:t></w:r><!-- layout --><w:r><w:t>Footnote")
    _inject_note(src, noted, part="footnotes", reltype="footnotes", secret=split)
    expected = DocxDocument(noted).text
    assert SECRET in expected
    leaks = _native_reread_leaks("docx", noted, [SECRET], expected_text=expected)
    assert any("note survivor" in leak for leak in leaks)


@pytest.mark.parametrize('part',['footnotes','endnotes'])
@pytest.mark.parametrize('gap',['</w:t><w:tab/><w:t>','</w:t><w:br/><w:t>',
                                '</w:t></w:r></w:p><w:p><w:r><w:t>'])
def test_selected_edit_check_preserves_note_word_separators(tmp_path,part,gap):
    from redactor.office.service import _native_reread_leaks
    src=tmp_path/'body.docx';doc=Document();doc.add_paragraph('Selected: [REDACTED].');doc.save(src)
    noted=tmp_path/'notes.docx';_inject_note(src,noted,part=part,reltype=part,secret='Jane'+gap+'Doe')
    expected=DocxDocument(noted).text
    assert 'Jane Doe' in ' '.join(expected.split())
    assert _native_reread_leaks('docx',noted,['Jane Doe'],expected_text=expected)


def test_footnote_secret_enters_canonical_text_and_redacts(tmp_path):
    src = tmp_path / "body.docx"
    doc = Document()
    doc.add_paragraph(SAFE)
    doc.save(src)
    footnoted = tmp_path / "notes.docx"
    _inject_note(src, footnoted, part="footnotes", reltype="footnotes", secret=SECRET)

    ddoc = DocxDocument(footnoted)
    assert SECRET in ddoc.text
    assert SAFE in ddoc.text
    start = ddoc.text.index(SECRET)
    out = tmp_path / "censored.docx"
    apply_docx_replacements(footnoted, [(start, start + len(SECRET), "[PARTY]")], out)
    redacted = DocxDocument(out)
    assert SECRET not in redacted.text
    assert SAFE in redacted.text
    with zipfile.ZipFile(out) as z:
        xml = z.read("word/footnotes.xml").decode("utf-8")
    assert SECRET not in xml
    assert "[PARTY]" in xml


def test_endnote_secret_enters_canonical_text(tmp_path):
    src = tmp_path / "body.docx"
    doc = Document()
    doc.add_paragraph(SAFE)
    doc.save(src)
    noted = tmp_path / "endnotes.docx"
    _inject_note(src, noted, part="endnotes", reltype="endnotes", secret=SECRET)
    assert SECRET in DocxDocument(noted).text
    assert SAFE in DocxDocument(noted).text


def test_nondefault_footnote_part_name_enters_canonical_text(tmp_path):
    src = tmp_path / "body.docx"
    doc = Document()
    doc.add_paragraph(SAFE)
    doc.save(src)
    noted = tmp_path / "notes.docx"
    _inject_note(
        src,
        noted,
        part="footnotes",
        reltype="footnotes",
        secret=SECRET,
        xml_name="footnotes1.xml",
    )
    assert SECRET in DocxDocument(noted).text
    with zipfile.ZipFile(noted) as z:
        assert SECRET in z.read("word/footnotes1.xml").decode("utf-8")


def test_export_burns_unaccepted_footnote_copy_of_accepted_secret(
    tmp_path, monkeypatch
):
    """Accepting the body occurrence also burns the footnote copy; export is safe.

    The residual burn is strict and case-folded. Any extractable copy of an accepted surface is burned,
    including one in a non-default footnote part that the user never reviewed.
    The export must succeed, and the secret must be gone from
    the PDF proof and from every part of the censored DOCX, not just reported
    safe by the verifier.
    """
    import json

    import fitz

    from redactor.config import get_settings
    from redactor.models import Category, Proposal, ProposalStatus, Source, TextSpan
    from redactor.session.store import SessionStore
    import redactor.service as service

    monkeypatch.setenv("REDACTOR_PROOF_BACKENDS", "native")
    get_settings.cache_clear()

    src = tmp_path / "body.docx"
    doc = Document()
    doc.add_paragraph(f"{SAFE} {SECRET}")
    doc.save(src)
    noted = tmp_path / "notes.docx"
    _inject_note(
        src,
        noted,
        part="footnotes",
        reltype="footnotes",
        secret=SECRET,
        xml_name="footnotes1.xml",
    )

    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("notes.docx", noted.read_bytes())
    text = DocxDocument(store.original_office(doc_id, "docx")).text
    body_at = text.index(SECRET)
    footnote_at = text.rindex(SECRET)
    assert body_at != footnote_at

    with store.lock(doc_id):
        state = store.load(doc_id)
        # Only the body occurrence is accepted; the footnote copy is unreviewed.
        state.proposals = [
            Proposal(
                id="body",
                span=TextSpan(
                    start=body_at,
                    end=body_at + len(SECRET),
                    text=SECRET,
                    category=Category.OTHER,
                    sources=[Source.SEARCH],
                ),
                boxes=[],
                status=ProposalStatus.ACCEPTED,
            )
        ]
        store.save(doc_id, state)

    pdf, _, result = service.export_document(store, doc_id, mode="box")
    try:
        assert result.safe is True
        assert result.leaks == []
        assert json.loads(store.receipt_json(doc_id).read_text())["extraction_safe"] is True

        needle = SECRET.casefold()
        with fitz.open(pdf) as rendered:
            pdf_text = "\n".join(page.get_text() for page in rendered)
            assert needle not in " ".join(pdf_text.split()).casefold()
            assert all(not page.search_for(SECRET) for page in rendered)
            assert SAFE in pdf_text

        censored = store.censored_office(doc_id, "docx")
        with zipfile.ZipFile(censored) as z:
            names = z.namelist()
            assert "word/footnotes1.xml" in names
            footnote_xml = z.read("word/footnotes1.xml").decode("utf-8")
            parts = {name: z.read(name) for name in names}
        assert needle not in footnote_xml.casefold()
        assert [n for n, data in parts.items() if needle.encode() in data.lower()] == []
        assert needle not in DocxDocument(censored).text.casefold()
        assert SAFE in DocxDocument(censored).text
    finally:
        get_settings.cache_clear()


def test_export_redacts_nondefault_footnote_when_every_occurrence_is_accepted(
    tmp_path, monkeypatch
):
    from redactor.config import get_settings
    from redactor.models import Category, Proposal, ProposalStatus, Source, TextSpan
    from redactor.session.store import SessionStore
    import redactor.service as service

    monkeypatch.setenv("REDACTOR_PROOF_BACKENDS", "native")
    get_settings.cache_clear()

    src = tmp_path / "body.docx"
    doc = Document()
    doc.add_paragraph(f"{SAFE} {SECRET}")
    doc.save(src)
    noted = tmp_path / "notes.docx"
    _inject_note(
        src,
        noted,
        part="footnotes",
        reltype="footnotes",
        secret=SECRET,
        xml_name="footnotes1.xml",
    )

    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("notes.docx", noted.read_bytes())
    text = DocxDocument(store.original_office(doc_id, "docx")).text
    starts = []
    start = 0
    while True:
        at = text.find(SECRET, start)
        if at < 0:
            break
        starts.append(at)
        start = at + 1
    assert len(starts) == 2

    with store.lock(doc_id):
        state = store.load(doc_id)
        state.proposals = [
            Proposal(
                id=f"p{i}",
                span=TextSpan(
                    start=at,
                    end=at + len(SECRET),
                    text=SECRET,
                    category=Category.OTHER,
                    sources=[Source.SEARCH],
                ),
                boxes=[],
                status=ProposalStatus.ACCEPTED,
            )
            for i, at in enumerate(starts)
        ]
        store.save(doc_id, state)

    _, _, result = service.export_document(store, doc_id, mode="box")
    with zipfile.ZipFile(store.censored_office(doc_id, "docx")) as z:
        footnote_xml = z.read("word/footnotes1.xml").decode("utf-8")
        body_xml = z.read("word/document.xml").decode("utf-8")
    assert SECRET not in footnote_xml
    assert SECRET not in body_xml
    assert result.safe is True
    get_settings.cache_clear()


NOTE_SURVIVES = "PublicNoteSurvives"


def test_layout_proof_omitting_endnote_falls_through_to_native(tmp_path, monkeypatch):
    import fitz

    from redactor.office import convert
    from redactor.office import proof_backends as pb

    src = tmp_path / "body.docx"
    doc = Document()
    doc.add_paragraph(SAFE)
    doc.save(src)
    noted = tmp_path / "endnotes.docx"
    _inject_note(src, noted, part="endnotes", reltype="endnotes", secret=NOTE_SURVIVES)

    class DropNotes:
        name = "dxpdf"

        def available(self, source: Path) -> bool:
            return source.suffix.lower() == ".docx"

        def convert(self, source: Path, dest: Path, timeout=None):
            convert.write_native_proof_pdf(SAFE, dest)
            return dest

    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: [DropNotes(), pb.NativeBackend()])
    out = tmp_path / "proof.pdf"
    result = convert.convert_to_pdf(noted, out)
    with fitz.open(result) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert NOTE_SURVIVES in text
    assert SAFE in text


def test_layout_proof_without_endnote_is_refused_when_native_unavailable(
    tmp_path, monkeypatch
):
    from redactor.office import convert
    from redactor.office import proof_backends as pb

    src = tmp_path / "body.docx"
    doc = Document()
    doc.add_paragraph(SAFE)
    doc.save(src)
    noted = tmp_path / "endnotes.docx"
    _inject_note(src, noted, part="endnotes", reltype="endnotes", secret=NOTE_SURVIVES)

    class DropNotes:
        name = "dxpdf"

        def available(self, source: Path) -> bool:
            return source.suffix.lower() == ".docx"

        def convert(self, source: Path, dest: Path, timeout=None):
            convert.write_native_proof_pdf(SAFE, dest)
            return dest

    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: [DropNotes()])
    with pytest.raises(convert.ConversionError, match="note"):
        convert.convert_to_pdf(noted, tmp_path / "proof.pdf")


@pytest.mark.skipif(
    __import__("importlib.util").util.find_spec("dxpdf") is None,
    reason="dxpdf not installed",
)
def test_dxpdf_or_native_proof_keeps_endnote_text(tmp_path, monkeypatch):
    import fitz

    from redactor.config import get_settings
    from redactor.office import convert

    monkeypatch.setenv("REDACTOR_PROOF_BACKENDS", "dxpdf,native")
    get_settings.cache_clear()
    src = tmp_path / "body.docx"
    doc = Document()
    doc.add_paragraph(SAFE)
    doc.save(src)
    noted = tmp_path / "endnotes.docx"
    _inject_note(src, noted, part="endnotes", reltype="endnotes", secret=NOTE_SURVIVES)
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(noted, out)
    with fitz.open(out) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert NOTE_SURVIVES in text
    get_settings.cache_clear()


def _endnote_docx(tmp_path: Path, body: str, paragraphs: list[str]) -> Path:
    base = tmp_path / "end-base.docx"
    dest = tmp_path / "end.docx"
    doc = Document()
    para = doc.add_paragraph(body)
    run = OxmlElement("w:r")
    ref = OxmlElement("w:endnoteReference")
    ref.set(qn("w:id"), "1")
    run.append(ref)
    para._p.append(run)
    doc.save(base)
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    note_xml = "".join(
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs
    )
    xml = f'<w:endnotes xmlns:w="{ns}"><w:endnote w:id="1">{note_xml}</w:endnote></w:endnotes>'
    with zipfile.ZipFile(base) as zin, zipfile.ZipFile(dest, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if name == "[Content_Types].xml":
                data = data.replace(
                    b"</Types>",
                    b'<Override PartName="/word/endnotes1.xml" '
                    b'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml"/></Types>',
                )
            if name == "word/_rels/document.xml.rels":
                data = data.replace(
                    b"</Relationships>",
                    b'<Relationship Id="rIdNotes" '
                    b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes" '
                    b'Target="endnotes1.xml"/></Relationships>',
                )
            zout.writestr(name, data)
        zout.writestr("word/endnotes1.xml", xml)
    return dest


def _dropping_layout():
    import fitz
    from docx import Document as Word

    from redactor.office import convert
    from redactor.office import proof_backends as pb

    class DropNotes:
        name = "dxpdf"

        def available(self, source: Path) -> bool:
            return source.suffix.lower() == ".docx"

        def convert(self, source: Path, dest: Path, timeout=None):
            body = "\n".join(p.text for p in Word(source).paragraphs)
            convert.write_native_proof_pdf(body, dest)
            return dest

    return DropNotes(), pb.NativeBackend()


def test_short_endnote_omission_falls_through_to_native(tmp_path, monkeypatch):
    import fitz

    from redactor.office import convert
    from redactor.office import proof_backends as pb

    noted = _endnote_docx(tmp_path, f"{SAFE} {SECRET}", ["US"])
    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: _dropping_layout())
    out = tmp_path / "proof.pdf"
    result = convert.convert_to_pdf(noted, out)
    with fitz.open(result) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert "US" in text


def test_endnote_duplicate_of_body_cannot_be_satisfied_by_body_only(
    tmp_path, monkeypatch
):
    import fitz

    from redactor.office import convert
    from redactor.office import proof_backends as pb

    noted = _endnote_docx(tmp_path, f"{SECRET} Public note", ["Public note"])
    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: _dropping_layout())
    out = tmp_path / "proof.pdf"
    result = convert.convert_to_pdf(noted, out)
    with fitz.open(result) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert text.count("Public note") >= 2


def test_multiparagraph_endnote_is_accepted_on_native_proof(tmp_path, monkeypatch):
    import fitz

    from redactor.office import convert
    from redactor.office import proof_backends as pb

    noted = _endnote_docx(tmp_path, f"{SAFE} {SECRET}", ["First paragraph", "Second paragraph"])
    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: [pb.NativeBackend()])
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(noted, out)
    with fitz.open(out) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert "First paragraph" in text
    assert "Second paragraph" in text


def test_dxpdf_backend_refuses_when_it_omits_notes(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from redactor.office import convert
    from redactor.office import proof_backends as pb

    noted = _endnote_docx(tmp_path, f"{SAFE} {SECRET}", ["Unambiguous public note"])

    def fake_run(argv, timeout, **kwargs):
        convert.write_native_proof_pdf(SAFE, Path(argv[-1]))
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr(pb, "_run_proof_process", fake_run)
    monkeypatch.setattr(convert, "_require_app_converter_allowed", lambda _binary: None)
    with pytest.raises(convert.ConversionError, match="note"):
        pb.DxpdfBackend().convert(noted, tmp_path / "out.pdf")
