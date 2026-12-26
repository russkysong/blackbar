"""Search-and-redact uses the same robust term matcher as watchlist."""

import fitz
import pytest
from fastapi.testclient import TestClient

import redactor.service as service
from redactor.api.app import create_app
from redactor.detection.watchlist import find_term_occurrences


def test_search_case_insensitive_phrase():
    text = "payable to ACME holdings llc on demand"
    hits = find_term_occurrences(text, "Acme Holdings LLC")
    assert hits == [(11, 28)]
    assert text[hits[0][0] : hits[0][1]] == "ACME holdings llc"


def test_search_word_boundaries_reject_substring():
    text = "Anniversary party for Ann and Channel partners."
    hits = find_term_occurrences(text, "Ann")
    assert len(hits) == 1
    assert text[hits[0][0] : hits[0][1]] == "Ann"


def test_search_phrase_gaps_wraps_and_dashes():
    text = "codename Project\tFalcon then Project\nFalcon and Project-Falcon done"
    hits = find_term_occurrences(text, "Project Falcon")
    assert len(hits) == 3


def test_search_unicode_fold_fullwidth_and_dash():
    text = "counterparty \uff21\uff43\uff4d\uff45 Holdings\u2013LLC signed"
    hits = find_term_occurrences(text, "Acme Holdings LLC")
    assert len(hits) == 1


def test_search_soft_hyphen_inside_term():
    text = "contact Mar\u00ADgaret Ellison today"
    hits = find_term_occurrences(text, "Margaret Ellison")
    assert len(hits) == 1
    assert text[hits[0][0] : hits[0][1]] == "Mar\u00ADgaret Ellison"


def test_search_typographic_apostrophe_folds_to_ascii():
    text = "Counsel for O\u2019Brien appeared."
    hits = find_term_occurrences(text, "O'Brien")
    assert len(hits) == 1
    assert text[hits[0][0] : hits[0][1]] == "O\u2019Brien"


def test_search_hyphenated_id_tolerates_space_ocr_gap():
    """Identifier segments stay ordered; OCR/space may replace hyphens."""
    text = "Matter ACM 2025 0042 and acm-2025-0042 close."
    hits = find_term_occurrences(text, "ACM-2025-0042")
    assert len(hits) == 2
    assert {text[s:e] for s, e in hits} == {"ACM 2025 0042", "acm-2025-0042"}


def test_search_does_not_reorder_id_segments():
    text = "Matter 0042-2025-ACM close."
    assert find_term_occurrences(text, "ACM-2025-0042") == []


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


def test_api_search_and_redact_case_and_boundaries(client):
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
        files={"file": ("search.pdf", raw, "application/pdf")},
    )
    assert up.status_code == 200, up.text
    doc_id = up.json()["meta"]["id"]

    ann = client.get(f"/api/v1/documents/{doc_id}/search", params={"q": "Ann"})
    assert ann.status_code == 200
    ann_matches = ann.json()["matches"]
    assert len(ann_matches) == 1
    assert "ANN" in ann_matches[0]["snippet"]

    acme = client.get(
        f"/api/v1/documents/{doc_id}/search", params={"q": "acme holdings llc"}
    )
    assert acme.status_code == 200
    assert len(acme.json()["matches"]) == 1

    resp = client.post(
        f"/api/v1/documents/{doc_id}/redact-text",
        json={"text": "acme holdings llc"},
    )
    assert resp.status_code == 200
    created = resp.json()["proposals"]
    assert len(created) == 1
    assert created[0]["status"] == "accepted"
    assert created[0]["span"]["sources"] == ["search"]
    assert created[0]["span"]["text"].lower() == "acme holdings llc"

def test_search_korean_date_with_from_until_particles():
    text = "계약기간: 2026년 2월 23일부터 2026년 12월 31일까지"
    assert find_term_occurrences(text, "2026년 2월 23일") == [(6, 18)]
    assert find_term_occurrences(text, "2026년 12월 31일") == [(21, 34)]


def _pdf_doc(client, lines):
    doc = fitz.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((72, 72 + 18 * i), line)
    raw = doc.tobytes()
    doc.close()
    up = client.post("/api/v1/documents", files={"file": ("russia.pdf", raw, "application/pdf")})
    assert up.status_code == 200, up.text
    return up.json()["meta"]["id"]


def test_redact_all_accepts_occurrences_that_already_have_suggestions(client):
    """'Redact all' means every occurrence ends up redacted.

    An occurrence the detector already suggested (open) or that the user
    rejected earlier used to be skipped, so it stayed unredacted.
    """
    doc_id = _pdf_doc(client, [
        "This MOU is governed by the laws of Russia.",
        "SoKia Ltd. exists under the laws of Russia.",
        "Delivery to Russia within ten days.",
    ])
    service.run_detection(client.app.state.store, doc_id)
    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    suggested = [p for p in proposals if p["span"] and p["span"]["text"] == "Russia"]
    assert len(suggested) == 2, [p["span"]["text"] for p in proposals if p["span"]]
    client.patch(f"/api/v1/documents/{doc_id}/proposals/{suggested[0]['id']}",
                 json={"status": "rejected"})

    resp = client.post(f"/api/v1/documents/{doc_id}/redact-text", json={"text": "Russia"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["matched"] == 3
    assert len(body["proposals"]) == 3
    assert all(p["status"] == "accepted" for p in body["proposals"])

    after = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    russia = [p for p in after if p["span"] and p["span"]["text"] == "Russia"]
    # Existing suggestions are reused, not duplicated.
    assert len(russia) == 3
    assert all(p["status"] == "accepted" for p in russia)

    # Running it again changes nothing and still reports the matches.
    again = client.post(f"/api/v1/documents/{doc_id}/redact-text", json={"text": "Russia"}).json()
    assert again["matched"] == 3 and again["proposals"] == []
