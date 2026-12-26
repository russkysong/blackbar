"""Shapes found in real public filings (SEC EDGAR exhibits from Korean companies,
DART disclosures), with made-up values. Each was a miss, a false hit, or a
crash on the real document before the fix.
"""

import time
from functools import lru_cache

import pytest
from starlette.testclient import TestClient

from redactor.detection.engine import build_engine
from redactor.models import Category
from redactor.pseudonyms import _generate


@lru_cache(maxsize=1)
def _engine():
    return build_engine("deterministic")


def _found(text):
    return [(" ".join(s.text.split()), s.category) for s in _engine().detect(text)]


@pytest.mark.parametrize(
    ("text", "target", "category"),
    [
        # Korean IDs inside English text (no Hangul anywhere).
        ("Resident registration number\n900101-1000006\nTelephone number", "900101-1000006", Category.GOV_ID),
        ("Lessor ID 900101-1000006 (Signature)", "900101-1000006", Category.GOV_ID),
        ("Corporate registration number\n10111-1234567", "10111-1234567", Category.GOV_ID),
        ("(business license number: 220-81-62856)", "220-81-62856", Category.ID),
        ("Renter's account number: Shinhan Bank 110-123-456789 Jiwoo Han", "110-123-456789", Category.BANK),
        # Surname-first with a comma, and a name alone in a table cell.
        ("Sellers\nPark, Jiwoo\nHyun, Nayoung\n", "Park, Jiwoo", Category.PERSON),
        ("Sellers\nPark, Jiwoo\nHyun, Nayoung\n", "Hyun, Nayoung", Category.PERSON),
        ("Name of CEO\nSignature or seal\nMinho Park\n", "Minho Park", Category.PERSON),
        # Romanized Korean addresses with units, buildings, lots, line breaks.
        ("an address at 101-202, 12, Banpo-daero, Seocho-gu, Seoul, Korea (“Seller 1”);",
         "101-202, 12, Banpo-daero, Seocho-gu, Seoul, Korea", Category.ADDRESS),
        ("an address at 303-ho, Hana Villa, 45-2, Bangbae-dong, Seocho-gu, Seoul, Korea",
         "303-ho, Hana Villa, 45-2, Bangbae-dong, Seocho-gu, Seoul, Korea", Category.ADDRESS),
        ("Address: B-dong, Room 1201 at Teheran-ro 10-gil, Gangnam-gu, Seoul, Korea (Yeoksam-dong)",
         "B-dong, Room 1201 at Teheran-ro 10-gil, Gangnam-gu, Seoul, Korea (Yeoksam-dong)", Category.ADDRESS),
        ("c/o Acme Korea Ltd.\n\n\n12, Teheran-ro, Gangnam-gu\n\n\nSeoul 06100, Korea\n\n\nOffice",
         "12, Teheran-ro, Gangnam-gu Seoul 06100, Korea", Category.ADDRESS),
        ("its principal place of business at 7th Fl., Hanbit Hall, 20, Yeoksam-ro, Gangnam-gu, Seoul, Korea",
         "7th Fl., Hanbit Hall, 20, Yeoksam-ro, Gangnam-gu, Seoul, Korea", Category.ADDRESS),
        # DART tables: the holder sits in the cell after the role.
        ("구분\n성명\n대표이사\n\n홍길동\n0", "홍길동", Category.PERSON),
        ("성명\n이사\n\n김케빈민수\n최대주주", "김케빈민수", Category.PERSON),
        ("성명\n생년월일\n\n850315\n성별", "850315", Category.DATE),
        ("본 건의 총 계약금액은 3,289억원(부가세포함)이며", "3,289억원", Category.AMOUNT),
        ("주소(본점소재지)\n생년월일(사업자등록번호 등)\n한빛홀딩스 유한회사\n서울특별시 종로구 청운동\n110111-0012345",
         "서울특별시 종로구 청운동", Category.ADDRESS),
        ("주소(본점소재지)\n생년월일(사업자등록번호 등)\n한빛홀딩스 유한회사\n서울특별시 종로구 청운동\n110111-0012345",
         "110111-0012345", Category.GOV_ID),
        # Second batch: litigation, loans, cover pages, shareholder tables.
        ("Mary Roe (I.D. No. 012345678) an individual residing at", "012345678", Category.GOV_ID),
        ("Address: 2290 N. First St. Ste 201, San Jose, CA 95131, USA",
         "2290 N. First St. Ste 201, San Jose, CA 95131, USA", Category.ADDRESS),
        ("Address: 7F, Hanbit-Mark2 Data Center, 61, Digital-ro 31-gil, Guro-gu, Seoul (08375), Korea",
         "7F, Hanbit-Mark2 Data Center, 61, Digital-ro 31-gil, Guro-gu, Seoul (08375), Korea", Category.ADDRESS),
        ("청주지방법원 충주지원 2026비합1013 임시총회소집허가", "2026비합1013", Category.ID),
        ("대  표   이  사  :\n홍길동\n본 점  소 재 지 :", "홍길동", Category.PERSON),
        ("(직  책) COO\n(성  명) 따이주푸\n(전  화) 02-123-4567", "따이주푸", Category.PERSON),
        ("최대주주인 주식회사 한빛과 블루오션 투자조합은 합의서를 체결하였다.", "블루오션 투자조합", Category.ORG),
        ("성명\n삼영엔지니어링\n사업자등록번호\n220-81-62856", "삼영엔지니어링", Category.ORG),
    ],
)
def test_real_shape_is_found(text, target, category):
    assert (target, category) in _found(text)


@pytest.mark.parametrize(
    ("text", "not_person"),
    [
        ("at 45-2 Seocho-dong, Seocho-gu, Seoul, Korea", "Seocho-gu"),
        ("Room 3, Jung-gu office", "Jung-gu"),
        ("구분\n성명\n주식수\n지분율(%)", "주식수"),
        ("성명\n채무자와의 관계\n이사", "채무자와의 관계"),
    ],
)
def test_districts_and_headers_are_not_people(text, not_person):
    assert (not_person, Category.PERSON) not in _found(text)


@pytest.mark.parametrize(
    "text",
    [
        "주식회사 EKK파트너스\n0.5\n주식회사 EKK파트너스",  # number cell before a company
        "종류\n주식회사 한빛",
        "-사외이사 참석여부\n참석(명)\n3",
    ],
)
def test_table_cells_do_not_make_companies(text):
    names = [t for t, c in _found(text) if c is Category.ORG]
    assert all(not t.startswith(("0.5", "종류", "참석")) for t in names), names


def test_cover_page_address_drops_the_next_field_label():
    found = _found("본 점  소 재 지 :\n경기도 안양시 동안구 부림로170번길 41-13\n(전  화) 031-345-5152")
    assert ("경기도 안양시 동안구 부림로170번길 41-13", Category.ADDRESS) in found


def test_role_word_after_ceo_label_is_not_a_name():
    assert not any(c is Category.PERSON for _, c in _found("대표이사 선임 안건"))


def test_share_unit_header_is_not_a_company():
    found = _found("누적 담보제공 주식 총수(주)\n16,840,000\n담보제공주식수(주)")
    assert not any(c is Category.ORG for _, c in found)


def test_copula_is_trimmed_from_an_org():
    assert ("주식회사 하나은행", Category.ORG) in _found("채권자 주식회사 하나은행이며, 추후")


def test_place_names_are_not_comma_names():
    assert not any(c is Category.PERSON for _, c in _found("Park, Seoul"))


@pytest.mark.parametrize("surface", ["630207", "19630207", "1987.04.12", "2025. 3. 1."])
def test_fake_dates_differ_and_have_valid_months(surface):
    import re

    for seed in range(20):
        fake = _generate(surface, "date", seed)
        assert fake != surface
        parts = [int(p) for p in re.findall(r"\d+", fake) if len(p) <= 2]
        assert all(1 <= p <= 12 for p in parts), fake


def test_replace_fake_never_contains_another_original(tmp_path):
    from redactor.pseudonyms import PseudonymVault

    vault = PseudonymVault(tmp_path / "v.json")
    vault.protect(["2026년 07월", "2026년 07월 09일"])
    for surface in ["2026년 07월 09일", "2026년 11월 27일", "2027년 01월 08일"]:
        fake = vault.get_or_create(surface, Category.DATE)
        assert "2026년 07월" not in fake, fake


def test_xhtml_with_xml_declaration_parses(tmp_path):
    from redactor.web.html_doc import read_html_text

    page = tmp_path / "x.html"
    page.write_bytes('<?xml version="1.0" encoding="utf-8"?>\n<html><body><p>대표이사 홍길동</p></body></html>'.encode())
    assert "대표이사 홍길동" in read_html_text(page)


def test_utf8_korean_page_with_stray_c1_stays_utf8(tmp_path):
    from redactor.web.html_doc import read_html_text

    page = tmp_path / "k.html"
    page.write_bytes('<html><meta charset="utf-8"><body><p>주식회사 피노\u0085 대표</p></body></html>'.encode())
    assert "주식회사 피노" in read_html_text(page)


def test_euc_kr_html_uploads_and_detects(tmp_path, monkeypatch):
    """DART pages are EUC-KR. Saving them as UTF-8 kept <meta charset=euc-kr>,
    the next read produced mojibake, and every upload failed the proof check."""
    monkeypatch.setenv("REDACTOR_PSEUDONYMS_PATH", str(tmp_path / "vault.json"))
    from redactor.config import get_settings

    get_settings.cache_clear()
    from redactor.api.app import create_app

    html = (
        '<html><head><meta content="text/html; charset=euc-kr" http-equiv="Content-Type"></head>'
        "<body><table><tr><td>대표이사</td></tr><tr><td>홍길동</td></tr>"
        "<tr><td>연락처 010-1234-5678</td></tr></table></body></html>"
    ).encode("euc-kr")
    client = TestClient(create_app(sessions_dir=tmp_path / "s"), base_url="http://127.0.0.1:8000")
    response = client.post("/api/v1/documents", files={"file": ("dart.html", html, "text/html")})
    assert response.status_code == 200, response.text
    doc = response.json()["meta"]["id"]
    client.post(f"/api/v1/documents/{doc}/detect", json={"level": "standard"})
    for _ in range(240):
        if client.get(f"/api/v1/jobs/{doc}").json()["status"] != "running":
            break
        time.sleep(0.25)
    texts = {p["span"]["text"] for p in client.get(f"/api/v1/documents/{doc}/proposals").json()["proposals"]}
    assert {"홍길동", "010-1234-5678"} <= texts
    get_settings.cache_clear()
