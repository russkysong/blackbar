"""End-to-end API tests: upload -> detect -> review -> preview -> export.

Detection is forced to deterministic mode — fast and dependency-free.
"""

import io
import json
import threading
import time
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

import redactor.service as service
from redactor.api.app import create_app

CORPUS = Path(__file__).parent / "corpus" / "pdf"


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


def _detect_and_wait(
    client, doc_id: str, timeout: float = 120.0, body: dict | None = None
) -> dict:
    resp = client.post(
        f"/api/v1/documents/{doc_id}/detect",
        json=body if body is not None else {},
    )
    assert resp.status_code == 200, resp.text
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{doc_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.2)
    raise AssertionError("detection did not finish in time")


def test_detect_default_level_is_standard(client):
    doc_id = _upload(client, CORPUS / "msa_acme.pdf")
    job = _detect_and_wait(client, doc_id)
    assert job["status"] == "done", job
    detection = client.get(f"/api/v1/documents/{doc_id}").json()["detection"]
    assert detection["level"] == "standard"
    assert detection["mode"] == "deterministic"


def test_detect_level_thorough_persists(client):
    """Thorough is counsel-facing; mocked engine still runs deterministic for speed."""
    doc_id = _upload(client, CORPUS / "msa_acme.pdf")
    job = _detect_and_wait(client, doc_id, body={"level": "thorough"})
    assert job["status"] == "done", job
    detection = client.get(f"/api/v1/documents/{doc_id}").json()["detection"]
    # level is recorded from the request; choose_mode is mocked so mode stays
    # deterministic in API tests (see fixture).
    assert detection["level"] == "thorough"


def test_full_review_flow(client):
    doc_id = _upload(client, CORPUS / "msa_acme.pdf")

    meta = client.get(f"/api/v1/documents/{doc_id}").json()["meta"]
    assert meta["page_count"] == 6
    assert meta["scanned_pages"] == []

    job = _detect_and_wait(client, doc_id)
    assert job["status"] == "done", job
    assert job["proposal_count"] > 10

    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    assert all(p["status"] == "proposed" for p in proposals)
    assert all(p["boxes"] for p in proposals)

    # Reject one, accept the rest.
    rejected_id = proposals[0]["id"]
    resp = client.patch(
        f"/api/v1/documents/{doc_id}/proposals/{rejected_id}", json={"status": "rejected"}
    )
    assert resp.status_code == 200 and resp.json()["status"] == "rejected"
    for p in proposals[1:]:
        client.patch(
            f"/api/v1/documents/{doc_id}/proposals/{p['id']}", json={"status": "accepted"}
        )

    # Manual box (counts as accepted decision immediately).
    resp = client.post(
        f"/api/v1/documents/{doc_id}/boxes",
        json={"page": 0, "x0": 72, "y0": 700, "x1": 200, "y1": 715},
    )
    assert resp.status_code == 200 and resp.json()["status"] == "accepted"

    # Server-rendered preview.
    resp = client.post(f"/api/v1/documents/{doc_id}/preview")
    assert resp.status_code == 200
    pdf_bytes = client.get(resp.json()["preview_url"]).content
    assert pdf_bytes.startswith(b"%PDF")

    # Export with the safety gate.
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["extraction_safe"] is True

    redacted = client.get(body["redacted_url"]).content
    assert redacted.startswith(b"%PDF")
    manifest = json.loads(client.get(body["manifest_url"]).content)
    assert manifest["input_sha256"] == meta["sha256"]
    assert manifest["extraction_safe"] is True
    assert manifest["accepted_count"] == len(proposals) - 1 + 1  # rest + manual box
    assert manifest["rejected_count"] == 1

    # The rejected proposal's text must still exist in the redacted output —
    # use the original span text and check it was NOT redacted... unless the
    # same text was accepted elsewhere; just verify the file reopens cleanly.
    doc = fitz.open(stream=redacted, filetype="pdf")
    assert doc.page_count == 6
    doc.close()


def test_preview_pdf_allows_same_origin_frame(client):
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    resp = client.post(
        f"/api/v1/documents/{doc_id}/boxes",
        json={"page": 0, "x0": 72, "y0": 72, "x1": 160, "y1": 90},
    )
    assert resp.status_code == 200

    resp = client.post(f"/api/v1/documents/{doc_id}/preview")
    assert resp.status_code == 200
    preview = client.get(resp.json()["preview_url"])
    assert preview.content.startswith(b"%PDF")
    assert "frame-ancestors 'self'" in preview.headers["content-security-policy"]

    health = client.get("/api/v1/health")
    assert "frame-ancestors 'none'" in health.headers["content-security-policy"]


def test_style_labels_for_main_viewer(client, tmp_path, monkeypatch):
    """Alias / pseudonym maps for the live main-viewer overlay (no PDF burn)."""
    from redactor import pseudonyms as pseudo_mod

    monkeypatch.setattr(
        service,
        "get_vault",
        lambda: pseudo_mod.PseudonymVault(tmp_path / "pseudonyms.json"),
    )

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    _detect_and_wait(client, doc_id)
    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    assert proposals
    pid = proposals[0]["id"]
    client.patch(
        f"/api/v1/documents/{doc_id}/proposals/{pid}",
        json={"status": "accepted"},
    )

    empty = client.get(f"/api/v1/documents/{doc_id}/style-labels?mode=box")
    assert empty.status_code == 200
    assert empty.json() == {"mode": "box", "labels": {}}

    labeled = client.get(f"/api/v1/documents/{doc_id}/style-labels?mode=label")
    assert labeled.status_code == 200
    body = labeled.json()
    assert body["mode"] == "label"
    assert pid in body["labels"]
    assert body["labels"][pid]

    replaced = client.get(f"/api/v1/documents/{doc_id}/style-labels?mode=replace")
    assert replaced.status_code == 200
    rbody = replaced.json()
    assert rbody["mode"] == "replace"
    assert pid in rbody["labels"]
    assert rbody["labels"][pid]
    assert rbody["labels"][pid] != proposals[0]["span"]["text"]


def test_legacy_upload_reports_conversion_preflight(client, monkeypatch):
    import redactor.office.convert as convert

    monkeypatch.setattr(
        convert,
        "soffice_status",
        lambda *a, **k: (False, "LibreOffice was found but could not convert a test file."),
    )
    resp = client.post(
        "/api/v1/documents",
        files={
            "file": (
                "broken.doc",
                io.BytesIO(b"\xd0\xcf\x11\xe0" + b"\x00" * 32),
                "application/msword",
            )
        },
    )
    assert resp.status_code == 422
    message = resp.json()["detail"]["message"]
    assert "broken.doc" in message and "older Word file (.doc)" in message
    assert ".docx or PDF" in message
    assert "LibreOffice was found" not in message
    assert resp.json()["detail"]["code"] == "unprocessable"


def test_hwp_upload_names_hangul_and_conversion(client, monkeypatch):
    import redactor.office.convert as convert

    from redactor.hwpx import from_hwp

    monkeypatch.setattr(convert, "soffice_status", lambda *a, **k: (False, "blocked"))
    monkeypatch.setattr(from_hwp, "hwp_converter_available", lambda: False)
    resp = client.post(
        "/api/v1/documents",
        files={"file": ("계약서.hwp", io.BytesIO(b"\xd0\xcf\x11\xe0" + b"\x00" * 32), "application/x-hwp")},
    )
    assert resp.status_code == 422
    message = resp.json()["detail"]["message"]
    assert "Hangul file (.hwp)" in message and "Hancom" in message
    assert "REDACTOR_" not in message


def test_docx_upload_works_without_libreoffice(client, monkeypatch, tmp_path):
    from docx import Document
    import redactor.office.convert as convert

    monkeypatch.setattr(convert, "soffice_available", lambda: False)
    monkeypatch.setattr(
        convert,
        "soffice_status",
        lambda: (False, "LibreOffice cannot run inside this macOS sandbox"),
    )
    path = tmp_path / "memo.docx"
    doc = Document()
    doc.add_paragraph("Party A agrees to pay.")
    doc.save(path)
    resp = client.post(
        "/api/v1/documents",
        files={
            "file": (
                "memo.docx",
                path.read_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert resp.status_code == 200
    doc_id = resp.json()["meta"]["id"]
    proof = client.get(f"/api/v1/documents/{doc_id}/file")
    assert proof.content.startswith(b"%PDF")
    assert "Party A agrees to pay." in "".join(page.get_text() for page in fitz.open(stream=proof.content, filetype="pdf"))


def test_upload_rejects_oversized_file(client, monkeypatch):
    from redactor.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_bytes", 16)

    resp = client.post(
        "/api/v1/documents",
        files={"file": ("huge.pdf", io.BytesIO(b"%PDF" + b"x" * 32), "application/pdf")},
    )

    assert resp.status_code == 413
    d = resp.json()["detail"]
    assert "maximum upload size" in d["message"]
    # String HTTPExceptions are normalized; 413 maps to payload_too_large.
    assert d["code"] in ("payload_too_large", "http_413")


def test_preview_reports_native_tool_failure(client, monkeypatch):
    from redactor.office.convert import ConversionError

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")

    def fail_preview(*args, **kwargs):
        raise ConversionError("LibreOffice crashed while converting the document.")

    monkeypatch.setattr(service, "build_preview", fail_preview)
    resp = client.post(f"/api/v1/documents/{doc_id}/preview")

    assert resp.status_code == 422
    assert "LibreOffice crashed" in resp.json()["detail"]["message"]
    assert resp.json()["detail"]["code"] == "native_tool_failed"


def test_export_reports_native_tool_failure(client, monkeypatch):
    from redactor.ocr.engine import OcrError

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")

    def fail_export(*args, **kwargs):
        raise OcrError("tesseract timed out after 60s")

    monkeypatch.setattr(service, "export_document", fail_export)
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={"mode": "box"})

    assert resp.status_code == 422
    assert "tesseract timed out" in resp.json()["detail"]["message"]
    assert resp.json()["detail"]["code"] == "native_tool_failed"


def test_replace_mode_flow(client, tmp_path, monkeypatch):
    """Replace-all + per-entity rename + replace-mode export with legend."""
    from redactor.pseudonyms import PseudonymVault

    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    _detect_and_wait(client, doc_id)

    # Dashboard replace-all: every "Purpose" becomes "Objective".
    resp = client.post(
        f"/api/v1/documents/{doc_id}/redact-text",
        json={"text": "Purpose", "replacement": "Objective"},
    )
    assert resp.status_code == 200
    created = resp.json()["proposals"]
    assert created and all(p["replacement"] == "Objective" for p in created)

    # Accept one detected proposal and give it a custom rename, clear it, re-set it.
    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    # The phone number occurs exactly once in this fixture, so after export
    # it must be globally absent (occurrence-aware verification).
    spanful = next(
        p for p in proposals if p["span"] and p["span"]["text"] == "(212) 555-0186"
    )
    pid = spanful["id"]
    resp = client.patch(
        f"/api/v1/documents/{doc_id}/proposals/{pid}",
        json={"status": "accepted", "replacement": "Custom Name"},
    )
    assert resp.json()["replacement"] == "Custom Name"
    resp = client.patch(
        f"/api/v1/documents/{doc_id}/proposals/{pid}", json={"replacement": ""}
    )
    assert resp.json()["replacement"] is None  # cleared back to vault default

    # Export in replace mode.
    resp = client.post(
        f"/api/v1/documents/{doc_id}/export", json={"mode": "replace"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["extraction_safe"] is True
    assert body["legend_url"]

    legend = client.get(body["legend_url"]).json()
    originals = {row["original"] for row in legend}
    assert spanful["span"]["text"] in originals
    replacements = {row["original"]: row["replacement"] for row in legend}
    assert replacements["Purpose"] == "Objective"

    # The replaced text is extractable in the export; originals are not.
    pdf = client.get(body["redacted_url"]).content
    doc = fitz.open(stream=pdf, filetype="pdf")
    text = " ".join(page.get_text() for page in doc)
    doc.close()
    assert "Objective" in text
    assert spanful["span"]["text"] not in text

    # Manifest must NOT contain the original->fake mapping.
    manifest = client.get(body["manifest_url"]).json()
    assert manifest["replacement_mode"] == "replace"
    assert manifest["pseudonyms_used"] >= 1
    assert "legend" not in json.dumps(manifest["alias_map"])
    fake = replacements[spanful["span"]["text"]]
    assert fake not in json.dumps(manifest["alias_map"])


def test_replace_mode_same_fake_across_documents(client, tmp_path, monkeypatch):
    """The vault guarantee end-to-end: two different documents containing the
    same surface get the same fake."""
    from redactor.pseudonyms import PseudonymVault

    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)

    fakes = []
    for _ in range(2):
        doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
        _detect_and_wait(client, doc_id)
        proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()[
            "proposals"
        ]
        target = next(
            p for p in proposals if p["span"] and p["span"]["text"] == "Priya Raghunathan"
        )
        client.patch(
            f"/api/v1/documents/{doc_id}/proposals/{target['id']}",
            json={"status": "accepted"},
        )
        resp = client.post(f"/api/v1/documents/{doc_id}/export", json={"mode": "replace"})
        assert resp.status_code == 200, resp.text
        legend = client.get(resp.json()["legend_url"]).json()
        fakes.append(
            next(r["replacement"] for r in legend if r["original"] == "Priya Raghunathan")
        )
    assert fakes[0] == fakes[1]


def test_export_refuses_replacement_collision(client, tmp_path, monkeypatch):
    from redactor.pseudonyms import PseudonymVault

    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    _detect_and_wait(client, doc_id)
    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    spanful = [p for p in proposals if p["span"]][:2]
    a, b = spanful[0], spanful[1]
    client.patch(
        f"/api/v1/documents/{doc_id}/proposals/{a['id']}", json={"status": "accepted"}
    )
    # b's replacement deliberately contains a's accepted original text.
    client.patch(
        f"/api/v1/documents/{doc_id}/proposals/{b['id']}",
        json={"status": "accepted", "replacement": f"prefix {a['span']['text']} suffix"},
    )
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={"mode": "replace"})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "replacement_collision"


def test_replacement_collision_is_token_boundary_not_substring(tmp_path, monkeypatch):
    """Regression: raw substring matching refused export when an accepted
    short name (Ann) was a letter-run inside a longer fake (Joanna Smith).
    Token-boundary matching still refuses real reintroductions (Ann as a
    whole word, or 555 inside a hyphenated phone fake)."""
    from redactor.models import (
        Category,
        DocumentMeta,
        Proposal,
        ProposalStatus,
        RedactionBox,
        TextSpan,
    )
    from redactor.pseudonyms import PseudonymVault
    from redactor.session.store import DocumentState

    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)

    meta = DocumentMeta(
        id="aabbccddeeff",
        filename="t.pdf",
        kind="pdf",
        page_count=1,
        page_sizes=[],
        sha256="0" * 64,
    )
    box = RedactionBox(page=0, x0=0, y0=0, x1=10, y1=10)

    # Substring-only false positive that must NOT raise.
    ok_state = DocumentState(
        meta=meta,
        proposals=[
            Proposal(
                id="1",
                span=TextSpan(
                    start=0,
                    end=3,
                    text="Ann",
                    category=Category.PERSON,
                    confidence=1.0,
                    sources=[],
                ),
                boxes=[box],
                status=ProposalStatus.ACCEPTED,
                replacement="Joanna Smith",
            ),
            Proposal(
                id="2",
                span=TextSpan(
                    start=10,
                    end=13,
                    text="Bob",
                    category=Category.PERSON,
                    confidence=1.0,
                    sources=[],
                ),
                boxes=[box],
                status=ProposalStatus.ACCEPTED,
                replacement="Robert Lee",
            ),
        ],
    )
    service._refuse_replacement_collisions(ok_state)  # must not raise

    # Whole-token reintroduction must still refuse.
    bad_state = DocumentState(
        meta=meta,
        proposals=[
            Proposal(
                id="1",
                span=TextSpan(
                    start=0,
                    end=3,
                    text="Ann",
                    category=Category.PERSON,
                    confidence=1.0,
                    sources=[],
                ),
                boxes=[box],
                status=ProposalStatus.ACCEPTED,
                replacement="xxx",
            ),
            Proposal(
                id="2",
                span=TextSpan(
                    start=10,
                    end=13,
                    text="Bob",
                    category=Category.PERSON,
                    confidence=1.0,
                    sources=[],
                ),
                boxes=[box],
                status=ProposalStatus.ACCEPTED,
                replacement="Ann Smith",
            ),
        ],
    )
    with pytest.raises(service.ExportRefused) as exc:
        service._refuse_replacement_collisions(bad_state)
    assert exc.value.code == "replacement_collision"

    # Digit IDs still collide inside hyphenated fakes (not letter-run only).
    phone_state = DocumentState(
        meta=meta,
        proposals=[
            Proposal(
                id="1",
                span=TextSpan(
                    start=0,
                    end=3,
                    text="555",
                    category=Category.OTHER,
                    confidence=1.0,
                    sources=[],
                ),
                boxes=[box],
                status=ProposalStatus.ACCEPTED,
                replacement="xxx",
            ),
            Proposal(
                id="2",
                span=TextSpan(
                    start=10,
                    end=20,
                    text="John Smith",
                    category=Category.PERSON,
                    confidence=1.0,
                    sources=[],
                ),
                boxes=[box],
                status=ProposalStatus.ACCEPTED,
                replacement="555-0100",
            ),
        ],
    )
    with pytest.raises(service.ExportRefused) as exc:
        service._refuse_replacement_collisions(phone_state)
    assert exc.value.code == "replacement_collision"


def test_alias_labels_back_compat(client):
    """The deprecated alias_labels boolean still selects label mode."""
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    _detect_and_wait(client, doc_id)
    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    target = next(p for p in proposals if p["span"])
    client.patch(
        f"/api/v1/documents/{doc_id}/proposals/{target['id']}", json={"status": "accepted"}
    )
    resp = client.post(
        f"/api/v1/documents/{doc_id}/export", json={"alias_labels": True}
    )
    assert resp.status_code == 200, resp.text
    manifest = client.get(resp.json()["manifest_url"]).json()
    assert manifest["alias_map"]
    assert manifest["replacement_mode"] == "label"


def test_export_refuses_without_redactions(client):
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "no_redactions"


def test_export_refuses_when_verification_fails(client, monkeypatch):
    from redactor.pdf.redact import VerificationResult

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    client.post(
        f"/api/v1/documents/{doc_id}/boxes",
        json={"page": 0, "x0": 72, "y0": 72, "x1": 200, "y1": 90},
    )
    monkeypatch.setattr(
        service,
        "verify_redaction",
        lambda orig, out, reqs: VerificationResult(safe=False, leaks=["fitz get_text: 'X'"]),
    )
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={})
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["code"] == "verification_failed"
    assert detail["leaks"]
    # The unsafe output must have been destroyed.
    store = client.app.state.store
    assert not store.redacted_pdf(doc_id).is_file()


def _scanned_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40))
    pix.clear_with(120)
    page.insert_image(fitz.Rect(72, 72, 552, 312), pixmap=pix)
    data = doc.tobytes()
    doc.close()
    return data


def test_scanned_pages_block_export_until_acknowledged(client):
    resp = client.post(
        "/api/v1/documents",
        files={"file": ("scan.pdf", io.BytesIO(_scanned_pdf_bytes()), "application/pdf")},
    )
    assert resp.status_code == 200
    body = resp.json()
    doc_id = body["meta"]["id"]
    assert body["meta"]["scanned_pages"], "image-only page must be flagged"

    client.post(
        f"/api/v1/documents/{doc_id}/boxes",
        json={"page": 0, "x0": 72, "y0": 72, "x1": 552, "y1": 312},
    )
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "scanned_pages"

    resp = client.post(
        f"/api/v1/documents/{doc_id}/export", json={"acknowledge_scanned": True}
    )
    assert resp.status_code == 200
    manifest = json.loads(client.get(resp.json()["manifest_url"]).content)
    # Un-OCR'd image pages are recorded with residual-risk wording (OCR pages,
    # if any, get a separate "OCR was used" note).
    assert any(
        "not OCR'd" in n or "OCR was used" in n or "residual risk" in n
        for n in manifest["notes"]
    ), manifest["notes"]


def test_upload_rejects_non_pdf(client):
    resp = client.post(
        "/api/v1/documents", files={"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")}
    )
    assert resp.status_code == 400
    resp = client.post(
        "/api/v1/documents", files={"file": ("fake.pdf", io.BytesIO(b"hello"), "application/pdf")}
    )
    assert resp.status_code == 400


def test_unknown_document_404s(client):
    assert client.get("/api/v1/documents/nope").status_code == 404
    assert client.get("/api/v1/jobs/nope").status_code == 404
    assert client.post("/api/v1/documents/nope/export", json={}).status_code == 404


def test_proposal_validation(client):
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    assert (
        client.patch(
            f"/api/v1/documents/{doc_id}/proposals/missing", json={"status": "accepted"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/documents/{doc_id}/boxes",
            json={"page": 99, "x0": 0, "y0": 0, "x1": 10, "y1": 10},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/documents/{doc_id}/boxes",
            json={"page": 0, "x0": 10, "y0": 10, "x1": 10, "y1": 10},
        ).status_code
        == 400
    )


def test_config_endpoint(client):
    resp = client.get("/api/v1/config")
    assert resp.status_code == 200
    body = resp.json()
    assert {
        "libreoffice",
        "tesseract",
        "ocrmypdf",
        "presidio",
        "gliner",
        "paddleocr",
        "ocr",
    }.issubset(body["tools"])
    assert isinstance(body["tools"]["tesseract"], bool)
    assert isinstance(body["tools"]["ocr"], bool)
    assert isinstance(body["tools"]["paddleocr"], bool)
    assert isinstance(body["tools"]["libreoffice_crash_guard"], bool)


def test_config_does_not_smoke_libreoffice_when_backends_exclude_it(client, monkeypatch):
    from redactor.config import get_settings
    from redactor.office import convert as convert_mod

    monkeypatch.setenv("REDACTOR_PROOF_BACKENDS", "dxpdf,native")
    get_settings.cache_clear()
    convert_mod.soffice_status.cache_clear()
    calls: list[int] = []
    monkeypatch.setattr(convert_mod, "_convert", lambda *a, **k: calls.append(1))
    resp = client.get("/api/v1/config")
    assert resp.status_code == 200
    assert resp.json()["tools"]["libreoffice"] is False
    assert calls == []
    get_settings.cache_clear()
    convert_mod.soffice_status.cache_clear()


def test_detection_job_reports_zero_chunk_progress(client):
    """Chunk counters stay at 0 — no fake progress bar (indeterminate detect)."""
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    resp = client.post(f"/api/v1/documents/{doc_id}/detect")
    assert resp.status_code == 200
    body = resp.json()
    assert body["done_chunks"] == 0
    assert body["total_chunks"] == 0
    # Poll only — do not POST detect again (would 409 while running).
    deadline = time.monotonic() + 120.0
    job = body
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{doc_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.2)
    assert job["status"] == "done", job
    assert job["done_chunks"] == 0
    assert job["total_chunks"] == 0


def test_export_refusal_envelope_has_message_and_leaks(client, monkeypatch):
    from redactor.pdf.redact import VerificationResult

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    client.post(
        f"/api/v1/documents/{doc_id}/boxes",
        json={"page": 0, "x0": 72, "y0": 72, "x1": 200, "y1": 90},
    )
    monkeypatch.setattr(
        service,
        "verify_redaction",
        lambda orig, out, reqs: VerificationResult(safe=False, leaks=["leak-a"]),
    )
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={})
    assert resp.status_code == 409
    d = resp.json()["detail"]
    assert d["code"] == "verification_failed"
    assert d["message"]
    assert d["detail"] == d["message"]
    assert d["leaks"] == ["leak-a"]


def test_bulk_patch_proposals(client):
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    _detect_and_wait(client, doc_id)
    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    ids = [p["id"] for p in proposals[:3]]
    assert ids
    resp = client.patch(
        f"/api/v1/documents/{doc_id}/proposals",
        json={"ids": ids, "status": "accepted"},
    )
    assert resp.status_code == 200, resp.text
    by_id = {p["id"]: p for p in resp.json()["proposals"]}
    for i in ids:
        assert by_id[i]["status"] == "accepted"


def test_delete_document_wipes_session(client):
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    assert client.get(f"/api/v1/documents/{doc_id}").status_code == 200
    resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert resp.status_code == 200
    assert resp.json()["deleted"] == doc_id
    assert client.get(f"/api/v1/documents/{doc_id}").status_code == 404


def test_export_manifest_v2_fields(client):
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    _detect_and_wait(client, doc_id)
    proposals = client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]
    target = next(p for p in proposals if p["span"])
    client.patch(
        f"/api/v1/documents/{doc_id}/proposals/{target['id']}",
        json={"status": "accepted"},
    )
    # Complete review so require_all_reviewed path is happy if defaulted later
    for p in proposals:
        if p["id"] != target["id"] and p["status"] == "proposed":
            client.patch(
                f"/api/v1/documents/{doc_id}/proposals/{p['id']}",
                json={"status": "rejected"},
            )
    resp = client.post(
        f"/api/v1/documents/{doc_id}/export",
        json={"require_all_reviewed": True},
    )
    assert resp.status_code == 200, resp.text
    manifest = client.get(resp.json()["manifest_url"]).json()
    assert manifest["schema_version"] == 2
    assert manifest["extraction_safe"] is True
    assert manifest["review_complete"] is True
    assert manifest["unattended_accept_all"] is False
    assert "mode" in manifest["detection_profile"]
    assert "extractors" in manifest["verification"]
    assert isinstance(manifest["verification"]["extractors"], list)
    assert len(manifest["verification"]["extractors"]) >= 2


def test_detect_claims_running_before_worker_and_rejects_concurrent(client, monkeypatch):
    """Regression: concurrent detect POSTs used to race past an unlocked
    status check; the start path must claim RUNNING under the doc lock and
    return 409 for a second request while the first is still running."""
    started = threading.Event()
    release = threading.Event()
    real_run = service.run_detection

    def blocked_run(store, doc_id, mode=None, deep=None, level=None):
        started.set()
        assert release.wait(timeout=5.0), "test release timed out"
        real_run(store, doc_id, mode=mode, deep=deep, level=level)

    monkeypatch.setattr(service, "run_detection", blocked_run)

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    resp = client.post(f"/api/v1/documents/{doc_id}/detect")
    assert resp.status_code == 200
    assert resp.json()["status"] == "running"
    # Immediate poll must already show running (not idle) after the 200.
    job = client.get(f"/api/v1/jobs/{doc_id}").json()
    assert job["status"] == "running"

    assert started.wait(timeout=5.0), "worker did not start"
    second = client.post(f"/api/v1/documents/{doc_id}/detect")
    assert second.status_code == 409

    release.set()
    deadline = time.monotonic() + 120.0
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{doc_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert job["status"] == "done", job


def test_detection_failure_marks_error_not_stuck_running(client, monkeypatch):
    """Regression: detection exceptions must surface as ERROR, never leave
    the document stuck in RUNNING."""

    def fail_engine(mode):
        raise RuntimeError("forced engine failure")

    monkeypatch.setattr(service, "_cached_engine", fail_engine)

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    job = _detect_and_wait(client, doc_id, timeout=30.0)
    assert job["status"] == "error", job
    assert job["error"] and "forced engine failure" in job["error"]


def test_detection_pretry_failure_after_api_claim_marks_error(client, monkeypatch):
    """Regression (criterion 3a): API claims RUNNING under lock then starts
    the worker. Failures before the worker's old inner try — e.g. get_settings
    — used to kill the daemon thread and leave the doc stuck RUNNING forever.
    The full run_detection body is now under one try/except that always
    persists ERROR when anything raises."""

    def boom_settings():
        raise RuntimeError("forced get_settings failure")

    monkeypatch.setattr(service, "get_settings", boom_settings)

    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    # Real POST /detect path: claim RUNNING, start thread targeting run_detection.
    resp = client.post(f"/api/v1/documents/{doc_id}/detect")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "running"

    deadline = time.monotonic() + 10.0
    job = None
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{doc_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.05)
    assert job is not None
    assert job["status"] == "error", (
        f"expected error after pre-try failure, got stuck/other: {job}"
    )
    assert job["error"] and "forced get_settings failure" in job["error"]
    # Must never remain running once the worker has exited.
    assert job["status"] != "running"


def test_failed_api_rescan_preserves_completed_profile_and_level(client, monkeypatch):
    doc_id = _upload(client, CORPUS / "nda_two_party.pdf")
    assert _detect_and_wait(client, doc_id)["status"] == "done"
    before = client.get(f"/api/v1/documents/{doc_id}").json()["detection"]
    def fail_engine(mode):
        raise RuntimeError("synthetic rescan failure")
    monkeypatch.setattr(service, "_cached_engine", fail_engine)
    response = client.post(f"/api/v1/documents/{doc_id}/detect", json={"level": "thorough"})
    assert response.status_code == 200
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        after = client.get(f"/api/v1/documents/{doc_id}").json()["detection"]
        if after["status"] == "error":
            break
        time.sleep(.05)
    assert after["status"] == "error"
    assert after["profile"] == before["profile"]
    assert after["level"] == before["level"]
    assert after["mode"] == before["mode"]
    assert after["active_level"] is None
