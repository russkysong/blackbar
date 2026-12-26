"""Accepted text must not stay readable inside a picture."""
import io

import fitz
import pytest
from docx import Document
from docx.shared import Inches
from PIL import Image, ImageDraw, ImageFont

from redactor import service
from redactor.config import get_settings
from redactor.models import ProposalStatus
from redactor.ocr.engine import _tesseract_languages, tesseract_available
from redactor.office.media import list_media, read_media
from redactor.session.store import SessionStore

pytestmark = pytest.mark.skipif(
    not tesseract_available() or "kor" not in _tesseract_languages(), reason="Korean tesseract not available")


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("REDACTOR_PSEUDONYMS_PATH", str(tmp_path / "vault.json"))
    get_settings.cache_clear()
    yield SessionStore(tmp_path / "sessions")
    get_settings.cache_clear()


def picture(*lines, fmt="PNG"):
    image = Image.new("RGB", (900, 80 + 90 * len(lines)), "white")
    font = ImageFont.truetype(io.BytesIO(fitz.Font("cjk").buffer), 48)
    for i, line in enumerate(lines):
        ImageDraw.Draw(image).text((40, 40 + 90 * i), line, fill="black", font=font)
    data = io.BytesIO()
    image.save(data, fmt)
    return data.getvalue()


def add(store, tmp_path, kind, text, *lines):
    path = tmp_path / f"source.{kind}"
    if kind == "docx":
        doc = Document()
        doc.add_paragraph(text)
        doc.add_picture(io.BytesIO(picture(*lines)), width=Inches(5))
        doc.save(path)
    else:
        with fitz.open() as doc:
            page = doc.new_page()
            for i, line in enumerate([text, "This invented page has enough ordinary text to count as digital.",
                                      "Another ordinary sentence follows here for the same reason."]):
                page.insert_text((60, 90 + 22 * i), line, fontname="korea", fontsize=12)
            page.insert_image(fitz.Rect(60, 200, 360, 290), stream=picture(*lines))
            doc.save(path)
    return store.create_document(path.name, path.read_bytes())


def accept_text_only(store, doc_id, term):
    """Accept the copy in the text; the picture copy is what nobody has seen."""
    service.redact_text_everywhere(store, doc_id, term)
    state = store.load(doc_id)
    state.proposals = state.proposals[:1]
    store.save(doc_id, state)


CASES = [("설윤재", "담당 이사는 설윤재 씨이다."), ("010-9083-1174", "전화 010-9083-1174 으로 연락 바랍니다 감사합니다"),
         ("Leopold Vance", "The referee is Leopold Vance.")]


@pytest.mark.parametrize("kind", ["docx", "pdf"])
@pytest.mark.parametrize("term,text", CASES)
def test_accepted_text_in_a_picture_stops_the_export_until_decided(store, tmp_path, kind, term, text):
    doc_id = add(store, tmp_path, kind, text, term)
    accept_text_only(store, doc_id, term)
    for code in ("unreviewed_text", "review_incomplete"):
        with pytest.raises(service.ExportRefused) as refused:
            service.export_document(store, doc_id, require_all_reviewed=True)
        assert refused.value.code == code
        assert not store.redacted_pdf(doc_id).exists()
    state = store.load(doc_id)
    assert len(state.proposals) == 2
    assert state.proposals[1].status is ProposalStatus.PROPOSED
    state.proposals[1].status = ProposalStatus.ACCEPTED
    store.save(doc_id, state)
    assert service.export_document(store, doc_id)[2].safe
    if kind == "docx":
        censored = store.censored_office(doc_id, kind)
        data = read_media(censored, list_media(censored)[0])
    else:
        with fitz.open(store.redacted_pdf(doc_id)) as doc:
            data = doc[0].get_pixmap(clip=fitz.Rect(60, 200, 360, 290)).tobytes()
    dark = Image.open(io.BytesIO(data)).convert("L").histogram()
    assert sum(dark[:60]) > .05 * sum(dark)


@pytest.mark.parametrize("kind", ["docx", "pdf"])
def test_rejecting_the_picture_keeps_it(store, tmp_path, kind):
    doc_id = add(store, tmp_path, kind, CASES[0][1], "설윤재")
    accept_text_only(store, doc_id, "설윤재")
    with pytest.raises(service.ExportRefused):
        service.export_document(store, doc_id)
    state = store.load(doc_id)
    state.proposals[1].status = ProposalStatus.REJECTED
    store.save(doc_id, state)
    assert service.export_document(store, doc_id)[2].safe


@pytest.mark.parametrize("kind", ["docx", "pdf"])
def test_a_picture_without_accepted_text_does_not_stop_the_export(store, tmp_path, kind):
    doc_id = add(store, tmp_path, kind, CASES[0][1], "분기 매출 현황", "Quarterly overview")
    accept_text_only(store, doc_id, "설윤재")
    assert service.export_document(store, doc_id)[2].safe
