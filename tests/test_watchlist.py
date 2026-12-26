"""Robust pre-listed / watchlist term matching."""

import time
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

import redactor.service as service
from redactor.api.app import create_app
from redactor.detection.watchlist import find_watchlist_occurrences, watchlist_spans
from redactor.models import Source


def test_case_insensitive_phrase():
    text = "payable to ACME holdings llc on demand"
    hits = find_watchlist_occurrences(text, "Acme Holdings LLC")
    assert hits == [(11, 28)]
    assert text[hits[0][0] : hits[0][1]] == "ACME holdings llc"


def test_word_boundaries_reject_substring():
    text = "Anniversary party for Ann and Channel partners."
    hits = find_watchlist_occurrences(text, "Ann")
    assert len(hits) == 1
    assert text[hits[0][0] : hits[0][1]] == "Ann"


def test_multiword_across_tab_newline_and_dash():
    text = "codename Project\tFalcon then Project\nFalcon and Project-Falcon done"
    hits = find_watchlist_occurrences(text, "Project Falcon")
    assert len(hits) == 3
    assert {text[s:e] for s, e in hits} == {
        "Project\tFalcon",
        "Project\nFalcon",
        "Project-Falcon",
    }


def test_fullwidth_and_dash_unicode_fold():
    text = "counterparty Ａｃｍｅ Holdings\u2013LLC signed"
    hits = find_watchlist_occurrences(text, "Acme Holdings LLC")
    assert len(hits) == 1
    start, end = hits[0]
    assert "Ａｃｍｅ" in text[start:end]
    assert "\u2013" in text[start:end]


def test_soft_hyphen_inside_term():
    text = "contact Mar\u00ADgaret Ellison today"
    hits = find_watchlist_occurrences(text, "Margaret Ellison")
    assert len(hits) == 1
    assert text[hits[0][0] : hits[0][1]] == "Mar\u00ADgaret Ellison"


def test_typographic_apostrophe_folds_to_ascii():
    """Curly/modifier apostrophes must match counsel-typed ASCII names."""
    text = "Counsel for O\u2019Brien and O\u02BCConnor appeared."
    assert len(find_watchlist_occurrences(text, "O'Brien")) == 1
    assert len(find_watchlist_occurrences(text, "O'Connor")) == 1
    # Needle may also use a curly apostrophe.
    assert len(find_watchlist_occurrences(text, "O\u2019Brien")) == 1


def test_korean_particle_allowed_after_term():
    text = "김민수에게 통지한다. 김민수영은 다른 사람이다."
    hits = find_watchlist_occurrences(text, "김민수")
    assert len(hits) == 1
    assert text[hits[0][0] : hits[0][1]] == "김민수"


def test_korean_date_range_particles_from_until():
    """Date terms must match when glued to 부터/까지 (and 까지다)."""
    text = "계약기간: 2026년 2월 23일부터 2026년 12월 31일까지"
    assert find_watchlist_occurrences(text, "2026년 2월 23일") == [(6, 18)]
    assert find_watchlist_occurrences(text, "2026년 12월 31일") == [(21, 34)]
    stacked = "계약기간은 2026년 3월 22일까지다."
    hits = find_watchlist_occurrences(stacked, "2026년 3월 22일")
    assert len(hits) == 1
    assert stacked[hits[0][0] : hits[0][1]] == "2026년 3월 22일"


def test_korean_short_org_not_matched_inside_longer_org():
    """Particle 은 must not let 한빛 match inside 한빛은행."""
    text = "한빛은행과 한빛에서 만났다"
    hits = find_watchlist_occurrences(text, "한빛")
    assert len(hits) == 1
    assert text[hits[0][0] : hits[0][1]] == "한빛"
    assert hits[0][0] == text.index("한빛에서")


def test_identifier_term_with_hyphens():
    text = "Matter acm-2025-0042 and ACM-2025-0042 close."
    hits = find_watchlist_occurrences(text, "ACM-2025-0042")
    assert len(hits) == 2


def test_watchlist_spans_dedupes_overlapping_identical_ranges():
    text = "Acme and Acme again"
    spans = watchlist_spans(text, ["Acme", "ACME"])
    assert len(spans) == 2
    assert all(s.sources == [Source.WATCHLIST] for s in spans)


def test_empty_and_blank_terms_are_ignored():
    assert find_watchlist_occurrences("Acme", "") == []
    assert watchlist_spans("Acme", ["  ", ""]) == []


def test_find_all_occurrences_accepts_tab_separator():
    from redactor.pdf.locate import find_all_occurrences

    text = "Acme\tHoldings LLC"
    assert find_all_occurrences(text, "Acme Holdings LLC") == [(0, len(text))]


@pytest.fixture(autouse=True)
def deterministic_mode(monkeypatch):
    monkeypatch.setattr(
        service,
        "choose_mode",
        lambda settings, deep=None, level=None, **kw: ("deterministic", []),
    )


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(sessions_dir=tmp_path / "sessions"))


def test_watchlist_detects_case_variant_in_pdf(client):
    resp = client.put(
        "/api/v1/watchlist",
        json={"terms": ["acme holdings llc", "ann"]},
    )
    assert resp.status_code == 200

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "Anniversary for ANN at ACME HOLDINGS LLC headquarters.",
    )
    raw = doc.tobytes()
    doc.close()

    up = client.post(
        "/api/v1/documents",
        files={"file": ("watch.pdf", raw, "application/pdf")},
    )
    assert up.status_code == 200, up.text
    doc_id = up.json()["meta"]["id"]

    client.post(f"/api/v1/documents/{doc_id}/detect")
    deadline = time.monotonic() + 60
    job = {"status": "running"}
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{doc_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.2)
    assert job["status"] == "done", job

    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    watch = [
        p for p in proposals if p["span"] and "watchlist" in p["span"]["sources"]
    ]
    texts = {p["span"]["text"] for p in watch}
    assert "ANN" in texts
    assert any(t.lower() == "acme holdings llc" for t in texts)
    # "Ann" inside Anniversary must not be proposed from the watchlist.
    false_pos = [
        p
        for p in watch
        if p["span"]["text"].lower() == "ann" and p["span"]["start"] == 0
    ]
    assert not false_pos


def test_watchlist_on_html_and_markdown_text():
    """Same matcher backs Office/HTML/MD canonical strings."""
    htmlish = "Memo for ACME HOLDINGS LLC\nContact ANN about Project-Falcon."
    mdish = "Client: acme holdings llc\n\n- ann\n- Project Falcon"
    for text in (htmlish, mdish):
        spans = watchlist_spans(
            text, ["Acme Holdings LLC", "Ann", "Project Falcon"]
        )
        texts = {s.text.lower().replace("-", " ") for s in spans}
        assert "acme holdings llc" in texts
        assert "ann" in {s.text.lower() for s in spans}
        assert any("project" in s.text.lower() and "falcon" in s.text.lower() for s in spans)


def test_identifier_space_gap_ocr_tolerance():
    text = "ref ACM 2025 0042 filed"
    hits = find_watchlist_occurrences(text, "ACM-2025-0042")
    assert len(hits) == 1
    assert text[hits[0][0] : hits[0][1]] == "ACM 2025 0042"
