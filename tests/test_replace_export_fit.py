"""Replace-mode stand-ins fit the original's box, and a full KO-EN export leaks nothing.

Before: "Acme Corp" drew "Martinez, Schwartz and Campbell" and "김 민 준" drew
"Eva Kate Hunter"; both were too long for their boxes, so replace export
refused for the whole document.
"""

import functools
import re
import time

import fitz
import pytest
from starlette.testclient import TestClient

from redactor.models import Category, RedactionBox
from redactor.pdf.redact import TextInsertionError, _text_anchor
from redactor.pseudonyms import PseudonymVault, _generate


@pytest.mark.parametrize(
    ("surface", "suffix"),
    [
        ("Acme Corp", " Corp"),
        ("Hanbit Software Co., Ltd.", " Co., Ltd."),
        ("Baker McKenzie LLP", " LLP"),
        ("Samsung C&T Corporation", " Corporation"),
    ],
)
def test_org_stand_in_keeps_the_legal_suffix(surface, suffix):
    for seed in range(5):
        fake = _generate(surface, "org", seed)
        assert fake.endswith(suffix), fake
        assert len(fake) <= len(surface) + 10, fake


def test_address_stand_in_matches_the_number_of_parts():
    assert _generate("123 Main St", "address", 7).count(",") == 0
    assert _generate("123 Main St, Springfield", "address", 7).count(",") == 1
    full = _generate("350 Fifth Avenue, Suite 4100, New York, NY 10118", "address", 7)
    assert full.count(",") == 2


def test_korean_org_stand_in_keeps_bank_and_hospital():
    assert _generate("국민은행", "org", 3).endswith("은행")
    assert _generate("서울대학교병원", "org", 3).endswith("병원")


def test_spaced_korean_name_shares_the_joined_names_stand_in(tmp_path):
    vault = PseudonymVault(tmp_path / "v.json")
    joined = vault.get_or_create("김민준", Category.PERSON)
    spaced = vault.get_or_create("김 민 준", Category.PERSON)
    assert spaced == " ".join(joined)
    # Seen spaced first, the joined form still agrees.
    spaced_first = vault.get_or_create("박 서 준", Category.PERSON)
    assert vault.get_or_create("박서준", Category.PERSON) == spaced_first.replace(" ", "")


def test_unfit_refusal_names_the_stand_in():
    with pytest.raises(TextInsertionError, match="Martinez, Schwartz and Campbell"):
        _text_anchor(
            [RedactionBox(page=0, x0=0, y0=0, x1=20, y1=6)],
            "Martinez, Schwartz and Campbell",
        )


_LINES = [
    ("This is a test contract with CLIENT NAME: Acme Corp and phone 555-1234 and amount $10000.",
     ["Acme Corp", "555-1234", "$10000"]),
    ("Signed on March 3, 2025 by Robert Kim, CEO of Hanbit Partners LLC, 350 Fifth Avenue, "
     "Suite 4100, New York, NY 10118.", ["Robert Kim", "Hanbit Partners LLC", "350 Fifth Avenue"]),
    ("갑: 주식회사 한빛상사 (대표이사 김민준), 주소: 서울특별시 강남구 테헤란로 152, 연락처 010-1234-5678",
     ["한빛상사", "김민준", "테헤란로 152", "010-1234-5678"]),
    ("갑 대표 김 민 준 (서명)", ["김민준"]),
    ("사업자등록번호 123-45-67890, 법인등록번호 110111-1234567", ["123-45-67890", "110111-1234567"]),
    ("The purchase price is KRW 1.2 billion (₩1,200,000,000).", ["1.2 billion", "1,200,000,000"]),
    ("입금계좌: 신한은행 110-123-456789 (예금주: 이지은)", ["110-123-456789", "이지은"]),
    ("사건번호 2024가합12345 손해배상(기)", ["2024가합12345"]),
]


@pytest.mark.parametrize("mode", ["box", "label", "replace"])
def test_hybrid_contract_exports_without_leaks(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("REDACTOR_PSEUDONYMS_PATH", str(tmp_path / "vault.json"))
    from redactor.config import get_settings

    get_settings.cache_clear()
    from redactor.api.app import create_app

    src = tmp_path / "hybrid.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page()
        font = fitz.Font("korea")
        for i, (line, _) in enumerate(_LINES):
            writer = fitz.TextWriter(page.rect)
            writer.append((36, 40 + i * 14), line, font=font, fontsize=8)
            writer.write_text(page)
        pdf.save(src)

    client = TestClient(
        create_app(sessions_dir=tmp_path / "sessions"),
        base_url="http://127.0.0.1:8000",
    )
    doc = client.post(
        "/api/v1/documents", files={"file": ("hybrid.pdf", src.read_bytes(), "application/pdf")}
    ).json()["meta"]["id"]
    client.post(f"/api/v1/documents/{doc}/detect", json={"level": "standard"})
    for _ in range(240):
        if client.get(f"/api/v1/jobs/{doc}").json()["status"] != "running":
            break
        time.sleep(0.25)
    ids = [p["id"] for p in client.get(f"/api/v1/documents/{doc}/proposals").json()["proposals"]]
    client.patch(f"/api/v1/documents/{doc}/proposals", json={"ids": ids, "status": "accepted"})

    response = client.post(f"/api/v1/documents/{doc}/export", json={"mode": mode})
    assert response.status_code == 200, response.text
    out = client.get(f"/api/v1/documents/{doc}/export/redacted.pdf").content
    text = re.sub(r"\s+", "", "".join(p.get_text() for p in fitz.open(stream=out, filetype="pdf")))
    leaks = [s for _, secrets in _LINES for s in secrets if re.sub(r"\s+", "", s) in text]
    assert leaks == []
    get_settings.cache_clear()
