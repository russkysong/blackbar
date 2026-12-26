"""PPTX document model, offset-exact replacement, hardening."""

import zipfile
from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches

from redactor.office.pptx import (
    PptxDocument,
    apply_pptx_replacements,
    harden_pptx,
)


def _make_fixture(path: Path) -> None:
    """Title + body (name split across runs) + table + speaker notes."""
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank

    box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2))
    tf = box.text_frame
    tf.text = "Engagement for Acme Holdings LLC"
    p = tf.add_paragraph()
    r1 = p.add_run(); r1.text = "Contact Margaret "   # name split across runs
    r2 = p.add_run(); r2.text = "Ellison directly."

    table_shape = slide.shapes.add_table(2, 2, Inches(1), Inches(4), Inches(6), Inches(1))
    table = table_shape.table
    table.cell(0, 0).text = "Email"
    table.cell(0, 1).text = "m.ellison@acme.example"

    notes = slide.notes_slide.notes_text_frame
    notes.text = "Private: deal value $1,250,000 with Theodore Vance."

    prs.core_properties.author = "Real Author"
    prs.save(str(path))


def test_canonical_text_covers_shapes_tables_notes(tmp_path):
    path = tmp_path / "deck.pptx"
    _make_fixture(path)
    pdoc = PptxDocument(path)
    assert "Acme Holdings LLC" in pdoc.text
    assert "Margaret Ellison" in pdoc.text          # joined across runs
    assert "m.ellison@acme.example" in pdoc.text    # table cell
    assert "Theodore Vance" in pdoc.text            # speaker notes
    assert "$1,250,000" in pdoc.text
    for ref in pdoc.paras:
        assert pdoc.text[ref.start : ref.end] == ref.paragraph.text


def test_offset_exact_cross_run_replacement(tmp_path):
    path = tmp_path / "deck.pptx"
    _make_fixture(path)
    pdoc = PptxDocument(path)
    target = "Margaret Ellison"
    start = pdoc.text.index(target)
    out = tmp_path / "censored.pptx"
    report = apply_pptx_replacements(path, [(start, start + len(target), "Sarah Chen")], out)
    assert report["applied"] == 1
    new = PptxDocument(out).text
    assert "Margaret Ellison" not in new
    assert "Sarah Chen" in new
    assert "Acme Holdings LLC" in new  # untouched


def test_notes_replacement(tmp_path):
    path = tmp_path / "deck.pptx"
    _make_fixture(path)
    pdoc = PptxDocument(path)
    for target, repl in [("Theodore Vance", "John Park"), ("$1,250,000", "$9,999,999")]:
        start = pdoc.text.index(target)
        apply_pptx_replacements(path, [(start, start + len(target), repl)], path)
        pdoc = PptxDocument(path)
    new = PptxDocument(path).text
    assert "Theodore Vance" not in new and "John Park" in new
    assert "$1,250,000" not in new and "$9,999,999" in new


def test_table_cell_replacement(tmp_path):
    path = tmp_path / "deck.pptx"
    _make_fixture(path)
    pdoc = PptxDocument(path)
    target = "m.ellison@acme.example"
    start = pdoc.text.index(target)
    out = tmp_path / "censored.pptx"
    apply_pptx_replacements(path, [(start, start + len(target), "x@example.com")], out)
    new = PptxDocument(out).text
    assert target not in new and "x@example.com" in new


def test_harden_clears_metadata(tmp_path):
    path = tmp_path / "deck.pptx"
    _make_fixture(path)
    harden_pptx(path)
    assert Presentation(str(path)).core_properties.author == ""
    # still a valid pptx after the zip surgery
    with zipfile.ZipFile(path) as z:
        assert "ppt/presentation.xml" in z.namelist()


def _inject_notes_textbox(src: Path, dest: Path, text: str) -> None:
    extra = (
        "<p:sp>"
        '<p:nvSpPr><p:cNvPr id="99" name="Extra Notes Box"/>'
        '<p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        "<p:spPr><a:xfrm><a:off x='457200' y='4114800'/>"
        "<a:ext cx='7315200' cy='914400'/></a:xfrm></p:spPr>"
        "<p:txBody><a:bodyPr/><a:lstStyle/>"
        f"<a:p><a:r><a:t>{text}</a:t></a:r></a:p>"
        "</p:txBody></p:sp>"
    )
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if name == "ppt/notesSlides/notesSlide1.xml":
                data = data.replace(b"</p:spTree>", extra.encode("utf-8") + b"</p:spTree>")
            zout.writestr(name, data)


def test_extra_notes_slide_textbox_is_detected_and_redacted(tmp_path):
    """A textbox on the notes slide, outside the body placeholder, must be
    canonical text. ZIP XML is the leak oracle, not PptxDocument alone.
    """
    secret = "ZypherNotesBox99"
    public = "PublicSlideClause"
    base = tmp_path / "base.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1))
    box.text_frame.text = f"{public} and {secret}"
    slide.notes_slide.notes_text_frame.text = "Placeholder only"
    prs.save(str(base))
    src = tmp_path / "extra.pptx"
    _inject_notes_textbox(base, src, secret)

    with zipfile.ZipFile(src) as z:
        notes = z.read("ppt/notesSlides/notesSlide1.xml").decode("utf-8")
    assert notes.count(secret) == 1

    pdoc = PptxDocument(src)
    assert public in pdoc.text
    assert pdoc.text.count(secret) >= 2

    out = tmp_path / "censored.pptx"
    edits = []
    start = 0
    while True:
        idx = pdoc.text.find(secret, start)
        if idx < 0:
            break
        edits.append((idx, idx + len(secret), "[ORG]"))
        start = idx + 1
    apply_pptx_replacements(src, edits, out)

    with zipfile.ZipFile(out) as z:
        blob = "\n".join(
            z.read(name).decode("utf-8")
            for name in z.namelist()
            if name.endswith(".xml")
        )
    assert secret not in blob
    assert public in blob
    assert blob.count("[ORG]") >= 2
