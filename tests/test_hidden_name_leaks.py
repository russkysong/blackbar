"""Accepted text must not stay in descriptions and names nobody sees on the page."""
import io
import re
import zipfile

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.table import Table
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from redactor import service
from redactor.config import get_settings
from redactor.office import hidden_names
from redactor.session.store import SessionStore

NAME = "Tiberius Lockwood"
TEXT = f"The director is {NAME} and the notes follow in this document."


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("REDACTOR_PSEUDONYMS_PATH", str(tmp_path / "vault.json"))
    get_settings.cache_clear()
    yield SessionStore(tmp_path / "sessions")
    get_settings.cache_clear()


def logo():
    data = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(data, "PNG")
    data.seek(0)
    return data


def edit_part(data, part, old, new):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            body = zin.read(item.filename)
            if item.filename == part:
                assert old.encode() in body
                body = body.replace(old.encode(), new.encode(), 1)
            zout.writestr(item, body)
    return out.getvalue()


def docx_file(text=TEXT, description=f"Photo of {NAME}, 2026"):
    doc = Document()
    doc.add_paragraph(text)
    doc.add_picture(logo())
    shape = doc.inline_shapes[0]._inline
    shape.docPr.set("name", f"{NAME}.png")
    shape.docPr.set("title", NAME.upper())
    shape.docPr.set("descr", description)
    shape.graphic.graphicData.pic.nvPicPr.cNvPr.set("name", "Tiberius_Lockwood_2026.png")
    data = io.BytesIO()
    doc.save(data)
    return edit_part(data.getvalue(), "word/document.xml", "</w:p>",
                     f'</w:p><w:sdt><w:sdtPr><w:alias w:val="{NAME}"/><w:tag w:val="{NAME}"/></w:sdtPr>'
                     '<w:sdtContent><w:p><w:bookmarkStart w:id="7" w:name="Tiberius_Lockwood"/>'
                     '<w:bookmarkEnd w:id="7"/></w:p></w:sdtContent></w:sdt>')


def pptx_file():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = TEXT
    slide.name = NAME
    slide.shapes.add_picture(logo(), Inches(1), Inches(3))._element.nvPicPr.cNvPr.set("descr", f"Photo of {NAME}")
    slide.shapes.title.name = NAME
    data = io.BytesIO()
    deck.save(data)
    return edit_part(data.getvalue(), "docProps/app.xml", "</Properties>",
                     f"<TitlesOfParts>{NAME}</TitlesOfParts></Properties>")


def xlsx_file():
    book = Workbook()
    sheet = book.active
    sheet["A1"], sheet["A2"] = TEXT, "Second row"
    rule = DataValidation(type="whole", operator="greaterThan", formula1="0", promptTitle=NAME,
                          prompt=f"Ask {NAME}", errorTitle=NAME, error=f"Ask {NAME}")
    rule.add("A2")
    sheet.add_data_validation(rule)
    sheet["A2"].hyperlink = Hyperlink(ref="A2", location="Sheet!A1", tooltip=f"Ask {NAME}")
    sheet.oddHeader.center.text = f"Confidential | {NAME}"
    sheet.oddFooter.left.text = NAME
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


def hwpx_file():
    import hwpforge

    made = hwpforge.convert_md(f"# Notes\n\n{TEXT}\n\nAnother ordinary line.\n").document.to_bytes()
    data = getattr(made, "value", made)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        run = re.search(r"<hp:run\b[^>]*>", z.read("Contents/section0.xml").decode())[0]
    return edit_part(data, "Contents/section0.xml", run,
                     f'{run}<hp:rect><hp:shapeComment>Photo of {NAME}</hp:shapeComment></hp:rect>')


def parts(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n).decode("utf-8", "ignore") for n in z.namelist() if not n.endswith(".png")}


@pytest.mark.parametrize("mode", ["box", "label", "replace"])
@pytest.mark.parametrize("kind,make", [
    ("docx", docx_file), ("pptx", pptx_file), ("xlsx", xlsx_file), ("hwpx", hwpx_file)])
def test_accepted_text_leaves_descriptions_and_names(store, kind, make, mode):
    if kind == "hwpx":
        pytest.importorskip("hwpforge")
    doc_id = store.create_document(f"source.{kind}", make())
    service.redact_text_everywhere(store, doc_id, NAME)

    service.export_document(store, doc_id, mode=mode)

    left = {name: body for name, body in parts(store.censored_office(doc_id, kind)).items()
            if "lockwood" in body.casefold()}
    assert not left, {name: re.findall(r".{40}lockwood.{20}", body, re.I)[:3] for name, body in left.items()}


def test_the_rest_of_a_description_stays(store):
    doc_id = store.create_document("a.docx", docx_file())
    service.redact_text_everywhere(store, doc_id, NAME)
    service.export_document(store, doc_id)
    assert 'descr="Photo of [REDACTED], 2026"' in parts(store.censored_office(doc_id, "docx"))["word/document.xml"]


def test_an_unrelated_description_is_untouched(store):
    doc_id = store.create_document("a.docx", docx_file(description="Annual chart"))
    service.redact_text_everywhere(store, doc_id, NAME)
    service.export_document(store, doc_id)
    assert 'descr="Annual chart"' in parts(store.censored_office(doc_id, "docx"))["word/document.xml"]


@pytest.mark.parametrize("value,term,clean", [
    ("설윤재.png", "설윤재", "[REDACTED].png"),
    ("사진설윤재2", "설윤재", "사진[REDACTED]2"),
    ("Tiberius\nLockwood", NAME, "[REDACTED]"),
    ("call 010-7731-0426 now", "010 7731 0426", "call [REDACTED] now"),
    ("Annual chart", "Ann", "Annual chart"),
    ("Ann_2026.png", "Ann", "[REDACTED]_2026.png"),
])
def test_cleaned_value(value, term, clean):
    assert hidden_names.without(value, [term]) == clean


def test_export_stops_if_a_description_is_not_cleaned(store, monkeypatch):
    monkeypatch.setattr(hidden_names, "clean", lambda path, terms: 0)
    doc_id = store.create_document("a.docx", docx_file())
    service.redact_text_everywhere(store, doc_id, NAME)
    with pytest.raises(service.ExportRefused) as refused:
        service.export_document(store, doc_id)
    assert refused.value.code == "verification_failed"
    assert any("description or name" in leak for leak in refused.value.leaks)
    assert not store.censored_office(doc_id, "docx").exists()


@pytest.mark.parametrize("headers,kept", [((NAME, "Total"), True), ((NAME, "Anneliese Kvarn"), False)])
def test_table_columns_follow_their_redacted_headers(store, headers, kept):
    book = Workbook()
    sheet = book.active
    for row in (headers, (1, 2), (), (TEXT,)):
        sheet.append(row)
    sheet.add_table(Table(displayName="Pay", ref="A1:B2"))
    data = io.BytesIO()
    book.save(data)
    doc_id = store.create_document("a.xlsx", data.getvalue())
    for term in (NAME, "Anneliese Kvarn"):
        service.redact_text_everywhere(store, doc_id, term)

    service.export_document(store, doc_id)

    out = store.censored_office(doc_id, "xlsx")
    assert not any("Lockwood" in body or "Kvarn" in body for body in parts(out).values())
    done = load_workbook(out).active
    assert ("Pay" in done.tables) is kept
    if kept:
        assert [c.name for c in done.tables["Pay"].tableColumns] == [done["A1"].value, done["B1"].value]
