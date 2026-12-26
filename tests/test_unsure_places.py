"""Places a scan reader was not sure of are reported until an accepted box covers them."""
from types import SimpleNamespace

import fitz
import pytest

from redactor import service
from redactor.models import Proposal, ProposalStatus, RedactionBox
from redactor.ocr import unsure
from redactor.ocr.engine import tesseract_available
from redactor.session.store import SessionStore


def fake_doc(words):
    text = " ".join(w[0] for w in words)
    at, out = 0, []
    for word, confidence, rect in words:
        out.append(SimpleNamespace(page=0, rect=rect, start=at, end=at + len(word), confidence=confidence))
        at += len(word) + 1
    return SimpleNamespace(ocr_pages={0}, words=out, text=text, doc=[None])


def test_doubtful_neighbours_become_one_place_and_clear_words_none(monkeypatch):
    monkeypatch.setattr(unsure, "unread_areas", lambda page, read: [(300, 200, 340, 215)])
    places = unsure.unsure_places(fake_doc([
        ("Paid", 0.95, (10, 10, 40, 20)), ("Le0p", 0.4, (45, 10, 75, 20)), ("V4nce", 0.6, (80, 10, 120, 20)),
        ("|", 0.1, (200, 10, 202, 20)), ("today", 0.9, (10, 40, 50, 50))]))
    assert [(b.x0, b.x1, b.y0) for b in places[0]] == [(45, 120, 10), (300, 340, 200)]


def test_unread_areas_ignore_read_words_and_table_lines():
    with fitz.open() as doc:
        page = doc.new_page(width=400, height=400)
        page.draw_rect(fitz.Rect(20, 20, 380, 200), width=1)
        page.insert_text((40, 60), "Leopold Vance", fontsize=14)
        page.insert_text((40, 120), "Ingrid Solheim", fontsize=14)
        found = unsure.unread_areas(page, [(38, 45, 140, 66)])
        assert found and all(100 < y0 and y1 < 130 for _, y0, _, y1 in found)
        assert unsure.unread_areas(page, [(38, 45, 140, 66), (38, 104, 142, 126)]) == []


@pytest.mark.skipif(not tesseract_available(), reason="tesseract not available")
def test_a_blurred_name_is_reported_until_it_is_covered(tmp_path):
    source = tmp_path / "scan.pdf"
    with fitz.open() as text, fitz.open() as scan:
        page = text.new_page(width=400, height=300)
        for i, line in enumerate(("This agreement is made between the parties", "and is signed today by both of them",
                                  "for the services described in the annex")):
            page.insert_text((30, 40 + 24 * i), line, fontsize=14)
        page.insert_text((30, 200), "Leopold Vance", fontsize=14)
        sharp = page.get_pixmap(dpi=200)
        smudged = page.get_pixmap(dpi=22, clip=fitz.Rect(20, 180, 200, 210))
        out = scan.new_page(width=400, height=300)
        out.insert_image(out.rect, pixmap=sharp)
        out.insert_image(fitz.Rect(20, 180, 200, 210), pixmap=smudged)
        flat = out.get_pixmap(dpi=200)
        final = fitz.open()
        final.new_page(width=400, height=300).insert_image(fitz.Rect(0, 0, 400, 300), pixmap=flat)
        final.save(source)
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("scan.pdf", source.read_bytes())
    service.run_detection(store, doc_id, mode="deterministic")
    state = store.load(doc_id)
    places = state.meta.scanned_pages[0].unsure_boxes
    assert places and all(b.y0 > 150 for b in places)
    assert "page 1" in service.unsure_note(state)
    state.proposals = [Proposal(id="m", boxes=[RedactionBox(page=0, x0=10, y0=170, x1=220, y1=220)])]
    assert service.unsure_note(state)
    state.proposals[0].status = ProposalStatus.ACCEPTED
    assert service.unsure_note(state) is None
