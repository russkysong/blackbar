"""Stage 8: non-AI-first features — structure extraction, search-and-redact,
watchlist, alias labels."""

import json
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

import redactor.service as service
from redactor.api.app import create_app
from redactor.detection.structure import StructureDetector
from redactor.models import Category, Source

CORPUS = Path(__file__).parent / "corpus" / "pdf"


# --- structure layer ---------------------------------------------------------


def _detect(text):
    return StructureDetector().detect(text)


def test_preamble_parties_without_org_suffix():
    text = (
        'This Agreement is entered into by and between The Whitford Family Trust, '
        'a revocable trust ("Seller"), and Rosalind Achterberg, an individual '
        '("Buyer").'
    )
    spans = _detect(text)
    texts = {s.text for s in spans}
    assert "The Whitford Family Trust" in texts
    assert "Rosalind Achterberg" in texts
    for s in spans:
        assert text[s.start : s.end] == s.text


def test_defined_term_alias_is_flagged_but_role_words_are_not():
    text = (
        'between Acme Holdings LLC ("Acme") and Bluestem Therapeutics Inc. '
        '(the "Tenant"), regarding the premises.'
    )
    spans = _detect(text)
    texts = {s.text for s in spans}
    assert "Acme" in texts  # name-fragment alias: sensitive
    assert "Tenant" not in texts  # role word: boilerplate
    alias = next(s for s in spans if s.text == "Acme")
    assert alias.sources == [Source.STRUCTURE]
    assert alias.category is Category.ORG


def test_alias_propagates_document_wide():
    from redactor.detection.engine import HybridDetector
    from redactor.detection.patterns import PatternDetector

    text = (
        'between Acme Holdings LLC ("Acme") and another party.\n'
        "Acme shall deliver. Acme may terminate."
    )
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    acme_occurrences = [s for s in spans if s.text == "Acme"]
    assert len(acme_occurrences) == 3  # definition + 2 uses


def test_structure_ignores_boilerplate_phrases():
    spans = _detect(
        'between the Effective Date and the Termination Date, and Confidential '
        'Information (the "Information") shall survive.'
    )
    assert spans == []


# --- API: search, redact-text, watchlist, alias labels ------------------------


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


def _upload(client, pdf_path: Path) -> str:
    with open(pdf_path, "rb") as f:
        resp = client.post(
            "/api/v1/documents", files={"file": (pdf_path.name, f, "application/pdf")}
        )
    assert resp.status_code == 200, resp.text
    return resp.json()["meta"]["id"]


def test_search_and_redact_text(client):
    doc_id = _upload(client, CORPUS / "msa_acme.pdf")

    resp = client.get(f"/api/v1/documents/{doc_id}/search", params={"q": "Acme Holdings LLC"})
    assert resp.status_code == 200
    matches = resp.json()["matches"]
    assert len(matches) >= 3
    assert all("snippet" in m and m["page"] >= 0 for m in matches)

    resp = client.post(
        f"/api/v1/documents/{doc_id}/redact-text", json={"text": "Acme Holdings LLC"}
    )
    assert resp.status_code == 200
    created = resp.json()["proposals"]
    assert len(created) == len(matches)
    assert all(p["status"] == "accepted" for p in created)
    assert all(p["span"]["sources"] == ["search"] for p in created)

    # Idempotent: occurrences already proposed are not duplicated.
    resp = client.post(
        f"/api/v1/documents/{doc_id}/redact-text", json={"text": "Acme Holdings LLC"}
    )
    assert resp.json()["proposals"] == []

    # Export is safe with search-created proposals alone.
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={})
    assert resp.status_code == 200 and resp.json()["extraction_safe"]


def test_watchlist_roundtrip_and_detection(client):
    resp = client.put("/api/v1/watchlist", json={"terms": ["Margaret Ellison", "  ", "ACM-2025-0042"]})
    assert resp.status_code == 200
    assert resp.json()["terms"] == ["ACM-2025-0042", "Margaret Ellison"]
    assert client.get("/api/v1/watchlist").json()["terms"] == ["ACM-2025-0042", "Margaret Ellison"]

    doc_id = _upload(client, CORPUS / "msa_acme.pdf")
    client.post(f"/api/v1/documents/{doc_id}/detect")
    import time

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{doc_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.2)
    assert job["status"] == "done"
    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    watch_hits = [
        p for p in proposals if p["span"] and "watchlist" in p["span"]["sources"]
    ]
    # "Margaret Ellison" is caught by other layers too (merged sources), but
    # at least the merge must record the watchlist source somewhere.
    assert watch_hits, "watchlist term occurrences must be flagged"


def test_alias_labels_on_export(client):
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    for text in ("Caldera Robotics Corp.", "Priya Raghunathan"):
        client.post(f"/api/v1/documents/{doc_id}/redact-text", json={"text": text})

    resp = client.post(
        f"/api/v1/documents/{doc_id}/export", json={"alias_labels": True}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    manifest = json.loads(client.get(body["manifest_url"]).content)
    assert manifest["alias_map"], "alias map must be recorded"
    labels = set(manifest["alias_map"].values())
    assert len(labels) == len(manifest["alias_map"])  # labels unique

    redacted = client.get(body["redacted_url"]).content
    doc = fitz.open(stream=redacted, filetype="pdf")
    try:
        text = "\n".join(p.get_text() for p in doc)
    finally:
        doc.close()
    assert "Caldera Robotics Corp." not in text  # original gone
    for label in labels:
        assert label in text, f"label {label!r} must be drawn on its box"


def test_alias_labels_use_subtypes_and_group_entity_variants():
    from redactor.models import (
        DocumentMeta,
        Proposal,
        ProposalStatus,
        RedactionBox,
        TextSpan,
    )
    from redactor.session.store import DocumentState

    def accepted(text, start, category, subtype, entity_key):
        return Proposal(
            id=f"p{start}",
            status=ProposalStatus.ACCEPTED,
            boxes=[RedactionBox(page=0, x0=0, y0=0, x1=100, y1=20)],
            span=TextSpan(
                start=start,
                end=start + len(text),
                text=text,
                category=category,
                sources=[Source.STRUCTURE],
                subtype=subtype,
                entity_key=entity_key,
            ),
        )

    state = DocumentState(
        meta=DocumentMeta(
            id="abcdef123456",
            filename="test.pdf",
            page_count=1,
            page_sizes=[(612, 792)],
            sha256="0" * 64,
        ),
        proposals=[
            accepted("Margaret Ellison", 0, Category.PERSON, "attorney", "person:margaret ellison"),
            accepted("Baker & Cole", 20, Category.ORG, "organization", "org:baker & cole"),
            accepted("Baker & Cole LLP", 50, Category.ORG, "law_firm", "org:baker & cole"),
        ],
    )

    labels = service.build_alias_map(state)

    assert labels["Margaret Ellison"] == "Attorney 1"
    assert labels["Baker & Cole LLP"] == "Law Firm 1"
    assert labels["Baker & Cole"] == "Law Firm 1"
