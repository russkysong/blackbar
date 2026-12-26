"""Accepted text must not stay readable where nobody reviewed it."""
from types import SimpleNamespace

import fitz
import pytest
from PIL import Image, ImageDraw

import redactor.cli as cli
from redactor import service
from redactor.config import get_settings
from redactor.models import Category, Proposal, ProposalStatus, RedactionBox, ScannedPage, Source, TextSpan
from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import locate
from redactor.session.store import SessionStore
from redactor.survivors import lookalikes, misread_survivors, readable_occurrences

NAME = "Nimbus Ventures LP"


@pytest.fixture
def document(tmp_path, monkeypatch):
    monkeypatch.setenv("REDACTOR_PSEUDONYMS_PATH", str(tmp_path / "vault.json"))
    get_settings.cache_clear()
    source = tmp_path / "source.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((50, 70), f"Agreement with {NAME}(each a Party).")
        doc.new_page().insert_text((50, 70), f"Signed for {NAME} today.")
        doc.save(source)
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(source.name, source.read_bytes())
    accept(store, doc_id, 1)
    yield store, doc_id
    get_settings.cache_clear()


def accept(store, doc_id, occurrence, status=ProposalStatus.ACCEPTED):
    with PdfDocument(store.original_pdf(doc_id)) as doc:
        start = -1
        for _ in range(occurrence + 1):
            start = doc.text.index(NAME, start + 1)
        boxes = locate(doc, start, start + len(NAME))
    state = store.load(doc_id)
    state.proposals.append(Proposal(
        id=f"p{occurrence}{status.value}", boxes=boxes, status=status,
        span=TextSpan(start=start, end=start + len(NAME), text=NAME, category=Category.ORG,
                      sources=[Source.NER])))
    store.save(doc_id, state)


def test_missed_repeat_refuses_and_becomes_an_open_change(document):
    store, doc_id = document
    with pytest.raises(service.ExportRefused) as refused:
        service.export_document(store, doc_id, require_all_reviewed=True)
    assert refused.value.code == "unreviewed_text"
    assert refused.value.leaks == [f"page 1: {NAME!r}"]
    assert not store.redacted_pdf(doc_id).exists()
    added = store.load(doc_id).proposals[-1]
    assert added.status is ProposalStatus.PROPOSED
    assert added.span.text == NAME and added.boxes[0].page == 0


@pytest.mark.parametrize("decision", [ProposalStatus.ACCEPTED, ProposalStatus.REJECTED])
def test_deciding_the_added_change_lets_the_export_through(document, decision):
    store, doc_id = document
    with pytest.raises(service.ExportRefused):
        service.export_document(store, doc_id)
    state = store.load(doc_id)
    state.proposals[-1].status = decision
    store.save(doc_id, state)
    out, _, result = service.export_document(store, doc_id, require_all_reviewed=True)
    assert result.safe
    with fitz.open(out) as doc:
        assert (NAME in doc[0].get_text()) is (decision is ProposalStatus.REJECTED)
        assert NAME not in doc[1].get_text()


def test_refusing_twice_does_not_duplicate_the_added_change(document):
    store, doc_id = document
    with pytest.raises(service.ExportRefused):
        service.export_document(store, doc_id)
    count = len(store.load(doc_id).proposals)
    assert service.export_document(store, doc_id)[2].safe  # Open changes were shown, and may be allowed.
    assert len(store.load(doc_id).proposals) == count


def test_a_hand_drawn_box_over_the_repeat_counts_as_reviewed(document):
    store, doc_id = document
    state = store.load(doc_id)
    state.proposals.append(Proposal(
        id="drawn", boxes=[RedactionBox(page=0, x0=40, y0=50, x1=400, y1=80)],
        status=ProposalStatus.ACCEPTED))
    store.save(doc_id, state)
    assert service.export_document(store, doc_id)[2].safe


def test_whole_page_redaction_covers_its_repeats(document):
    store, doc_id = document
    state = store.load(doc_id)
    width, height = state.meta.page_sizes[0]
    state.proposals.append(Proposal(
        id="page", scope="page", boxes=[RedactionBox(page=0, x0=0, y0=0, x1=width, y1=height)],
        status=ProposalStatus.ACCEPTED))
    store.save(doc_id, state)
    assert service.export_document(store, doc_id)[2].safe


@pytest.mark.parametrize("text,surface,count", [
    ("Will signed. He will pay. WILL", "Will", 2),
    ("Kim and Kimberly", "Kim", 1),
    ("김민준은 서명했다. 김민준", "김민준", 2),
    ("write J.Doe@x.com or j.doe@x.com", "J.Doe@x.com", 2),
    ("a b a", "a", 0),
])
def test_only_readable_repeats_count(text, surface, count):
    assert len(readable_occurrences(text, surface)) == count


def scan(tmp_path, monkeypatch, read_back, box_x0=40.0, *, reviewed=True):
    """One scanned page: a letter-sized block at x 40-52 that OCR calls NAME."""
    monkeypatch.setenv("REDACTOR_PSEUDONYMS_PATH", str(tmp_path / "vault.json"))
    get_settings.cache_clear()
    image = Image.new("RGB", (800, 800), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((160, 200, 207, 247), fill="black")
    draw.rectangle((600, 600, 640, 640), fill="black")
    image.save(tmp_path / "scan.png")
    source = tmp_path / "scan.pdf"
    with fitz.open() as doc:
        doc.new_page(width=200, height=200).insert_image(
            fitz.Rect(0, 0, 200, 200), filename=tmp_path / "scan.png")
        doc.save(source)

    def words(doc):
        doc.ocr_pages = {0}
        return [[(box_x0, 49, 53, 63, "Nimbus", 0, 0, 0, .99)]]

    monkeypatch.setattr(PdfDocument, "_collect_page_word_lists", words)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page",
                        lambda page, *a, **k: [
                            SimpleNamespace(text=w, block=0, line=0, joined=None, redact_rect=(100 + 30 * i, 100, 125 + 30 * i, 112))
                            for i, w in enumerate(read_back.split())])
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(source.name, source.read_bytes())
    state = store.load(doc_id)
    state.meta.scanned_pages = [ScannedPage(page=0, extractable_chars=0, ocr_used=True)]
    state.proposals = [Proposal(
        id="p", status=ProposalStatus.ACCEPTED,
        span=TextSpan(start=0, end=6, text="Nimbus", category=Category.ORG, sources=[Source.OCR]),
        boxes=[RedactionBox(page=0, x0=box_x0, y0=49, x1=53, y1=63)])]
    store.save(doc_id, state)
    return store, doc_id


@pytest.mark.parametrize("reviewed", [True, False])
def test_rereading_the_finished_scan_catches_text_the_first_read_missed(tmp_path, monkeypatch, reviewed):
    store, doc_id = scan(tmp_path, monkeypatch, "Paid to Nimbus today")
    with pytest.raises(service.ExportRefused) as refused:
        service.export_document(store, doc_id, require_all_reviewed=reviewed)
    assert refused.value.code == "unreviewed_text"
    assert any("Nimbus" in leak for leak in refused.value.leaks)
    assert not store.redacted_pdf(doc_id).exists()
    offered = store.load(doc_id).proposals[-1]
    assert offered.status is ProposalStatus.PROPOSED
    assert (offered.boxes[0].x0, offered.boxes[0].x1) == (160, 185)
    # Still readable under the box it was offered: a plain refusal, not the same box again.
    count = len(store.load(doc_id).proposals)
    with pytest.raises(service.ExportRefused):
        service.export_document(store, doc_id, require_all_reviewed=False)
    assert len(store.load(doc_id).proposals) == count


@pytest.mark.parametrize("reviewed", [True, False])
def test_clean_scan_exports(tmp_path, monkeypatch, reviewed):
    store, doc_id = scan(tmp_path, monkeypatch, "Paid today")
    assert service.export_document(store, doc_id, require_all_reviewed=reviewed)[2].safe


def test_box_that_cuts_a_letter_refuses_until_the_rest_is_covered(tmp_path, monkeypatch):
    store, doc_id = scan(tmp_path, monkeypatch, "Paid today", box_x0=44.0)
    with pytest.raises(service.ExportRefused) as refused:
        service.export_document(store, doc_id)
    assert refused.value.code == "cut_letters"
    assert refused.value.leaks == ["page 1: 'Nimbus' (left edge)"]
    state = store.load(doc_id)
    state.proposals.append(Proposal(
        id="drawn", boxes=[RedactionBox(page=0, x0=38, y0=48, x1=46, y1=64)],
        status=ProposalStatus.ACCEPTED))
    store.save(doc_id, state)
    assert service.export_document(store, doc_id)[2].safe


def test_command_line_accepts_repeats_found_at_export(tmp_path, monkeypatch, capsys, document):
    source = tmp_path / "source.pdf"

    def detect_second_only(store, doc_id, **_):
        accept(store, doc_id, 1, ProposalStatus.PROPOSED)

    monkeypatch.setattr(service, "run_detection", detect_second_only)
    out = tmp_path / "out.pdf"
    assert cli.main(["redact", str(source), "-o", str(out)]) == 0
    assert "repeats found at export and accepted: 1" in capsys.readouterr().out
    with fitz.open(out) as doc:
        assert not any(NAME in page.get_text() for page in doc)


def test_moving_the_box_off_accepted_text_is_not_a_decision_to_keep_it(document):
    store, doc_id = document
    accept(store, doc_id, 0)
    state = store.load(doc_id)
    state.proposals[-1].boxes = [RedactionBox(page=0, x0=10, y0=700, x1=60, y1=720)]
    store.save(doc_id, state)
    with pytest.raises(service.ExportRefused) as refused:
        service.export_document(store, doc_id)
    assert refused.value.code == "verification_failed"


def test_growing_an_ocr_box_never_changes_how_syllables_join(tmp_path, monkeypatch):
    from redactor.ocr.engine import OcrWord

    source = tmp_path / "blank.pdf"
    with fitz.open() as doc:
        doc.new_page()
        doc.save(source)
    words = [OcrWord("한", 10, 10, 20, 20, .9, cover=(6, 10, 20, 20)),
             OcrWord("빛", 21, 10, 31, 20, .9),
             # Far enough to be a new word, though its grown box reaches back.
             OcrWord("와", 45, 10, 55, 20, .9, cover=(32, 10, 55, 20))]
    monkeypatch.setattr(PdfDocument, "_collect_page_word_lists",
                        lambda doc: [PdfDocument._ocr_words_as_tuples(words)])
    with PdfDocument(source) as doc:
        assert doc.text == "한빛 와"
        assert doc.words[0].rect == (6, 10, 20, 20)


@pytest.mark.parametrize("text,surface,count", [
    ("갑: 주식회사 한 빗 물 산 대표", "주식회사 한빛물산", 1),  # one syllable misread, spaces added
    ("대표김민슈는", "김민수", 1),
    ("Nimbvs Ventures LP", NAME, 1),
    ("Nimbus Ventres LP", NAME, 1),  # a letter lost
    ("Nimbuss Ventures LP", NAME, 1),  # a letter gained
    ("Nimbvs Venturos LP", NAME, 0),
    ("OIO-1234-5678", "010-1234-5678", 0),
    ("0I0-1234-5678 and 010-1234-5678", "010-1234-5678", 2),
    ("she and the", "THE", 0),  # too short to tell apart
    ("이산 이신", "이산", 0),
    ("", NAME, 0),
])
def test_lookalikes_allow_one_misread_letter(text, surface, count):
    assert len(lookalikes(text, surface)) == count


@pytest.mark.parametrize("recognized,visible,leaks", [
    ("대표 김민슈", "대표", ["김민수"]),
    ("대표 김민준", "대표 김민준", []),  # a different person the reviewer left in place
    ("대표 김민쥰", "대표 김민준", []),  # the same person, read a little differently this time
    ("대표 김민슈 증인 김민준", "대표 증인 김민준", ["김민수"]),
])
def test_only_unexpected_lookalikes_are_leaks(recognized, visible, leaks):
    assert misread_survivors(recognized, visible, ["김민수"]) == leaks


@pytest.mark.parametrize("reread,kept_text,safe", [
    ("Signed Nimbvs", "", False),
    ("Signed Nimbvs", "Nimbos", True),
    ("Signed", "", True),
])
def test_export_refuses_a_name_misread_on_the_redacted_page(tmp_path, monkeypatch, reread, kept_text, safe):
    store, doc_id = scan(tmp_path, monkeypatch, reread)

    def words(doc):
        doc.ocr_pages = {0}
        page = [(40.0, 49, 53, 63, "Nimbus", 0, 0, 0, .99)]
        return [page + [(100, 100, 140, 110, kept_text, 0, 1, 1, .99)] if kept_text else page]

    monkeypatch.setattr(PdfDocument, "_collect_page_word_lists", words)
    try:
        if safe:
            assert service.export_document(store, doc_id)[2].safe
        else:
            with pytest.raises(service.ExportRefused) as refused:
                service.export_document(store, doc_id)
            assert refused.value.leaks == ["re-OCR page 0: 'Nimbus'"]
            assert not store.redacted_pdf(doc_id).exists()
    finally:
        get_settings.cache_clear()
