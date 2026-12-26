"""Contact, amount and name gaps found probing EN / KO / KO-EN contract lines.

Each case was a miss or a mislabel before: the target text must be found in
full, under its own category.
"""

from functools import lru_cache

import pytest

from redactor.detection.engine import build_engine
from redactor.models import Category


@lru_cache(maxsize=1)
def _engine():
    return build_engine("deterministic")


def _found(text: str) -> list[tuple[str, Category]]:
    return [(s.text, s.category) for s in _engine().detect(text)]


@pytest.mark.parametrize(
    ("text", "target", "category"),
    [
        # 7-digit local numbers count only beside a phone label.
        ("phone 555-1234 and amount $10000.", "555-1234", Category.PHONE),
        ("Tel: 555-1234", "555-1234", Category.PHONE),
        ("연락처 555-1234", "555-1234", Category.PHONE),
        # "Tel" used to be read as a person and swallow the number.
        ("Tel +82-2-2145-2114.", "+82-2-2145-2114", Category.PHONE),
        # Won and KRW amounts.
        ("금액은 ₩50,000,000 으로 한다.", "₩50,000,000", Category.AMOUNT),
        ("KRW 50,000,000 is payable.", "KRW 50,000,000", Category.AMOUNT),
        ("50,000,000 KRW is payable.", "50,000,000 KRW", Category.AMOUNT),
        ("본 계약 금액은 금 오천만원(₩50,000,000)으로 한다.", "오천만원", Category.AMOUNT),
        ("금 일억 이천만원정을 지급한다.", "일억 이천만원정", Category.AMOUNT),
        # Romanized Korean given names keep their lowercase second syllable.
        ("Ms. Min-ji Choi signed.", "Min-ji Choi", Category.PERSON),
        ("Mr. Seo-yeon Lee attended.", "Seo-yeon Lee", Category.PERSON),
        # ...and are found with no title, in either order.
        ("Kim Min-jun signed the agreement.", "Kim Min-jun", Category.PERSON),
        ("Seo-yeon Lee attended.", "Seo-yeon Lee", Category.PERSON),
        ("Choi Hye-jin, Jung Woo-sung", "Jung Woo-sung", Category.PERSON),
        # Given name + middle initial + surname.
        ("Contact Robert Q. Doe today.", "Robert Q. Doe", Category.PERSON),
        # Hyphenated account numbers after an account label.
        ("wired to account no. 123-456-789012 at Chase Bank", "123-456-789012", Category.ID),
        # An inner ampersand stays inside the company name.
        ("The Seller, Samsung C&T Corporation, agrees.", "Samsung C&T Corporation", Category.ORG),
        # A full stop ends a phone: the next line's list number is not part of it.
        ("Call 212 555 0187.\n3. Notices", "212 555 0187", Category.PHONE),
        # Decimals and scale words stay with the amount.
        ("The price is $1.2 billion.", "$1.2 billion", Category.AMOUNT),
        ("USD 3.5 million is due", "USD 3.5 million", Category.AMOUNT),
        ("KRW 1.2 billion (₩1,200,000,000).", "KRW 1.2 billion", Category.AMOUNT),
        ("a fee of $250 thousand", "$250 thousand", Category.AMOUNT),
        # Stacked company suffixes.
        ("주식회사 에이비씨(ABC Co., Ltd.)의 대표이사", "ABC Co., Ltd.", Category.ORG),
        ("Acme Corp., Inc. agrees", "Acme Corp., Inc.", Category.ORG),
        # Korean bank accounts after a bank name, and four-group numbers.
        ("입금계좌: 신한은행 110-123-456789 (예금주: 이지은)", "110-123-456789", Category.BANK),
        ("농협은행 302-1234-5678-91", "302-1234-5678-91", Category.BANK),
        # Professional titles before a Korean name.
        ("담당 변호사 정우성 (법무법인 세종)", "정우성", Category.PERSON),
        ("회계사 김지현이 검토하였다.", "김지현", Category.PERSON),
        # Spaced signature-block names.
        ("갑 대표 김 민 준 (서명)", "김 민 준", Category.PERSON),
        ("대표이사 박 서 준 (인)", "박 서 준", Category.PERSON),
        # A copula after the name ends the word.
        ("본인은 대표이사 최현우입니다.", "최현우", Category.PERSON),
        ("성명: 김지은입니다", "김지은", Category.PERSON),
        # Ampersand-initial brands.
        ("AT&T Inc. and P&G Company", "P&G Company", Category.ORG),
        # US and Korean registration numbers with hyphens.
        ("Employer Identification Number (EIN): 12-3456789", "12-3456789", Category.GOV_ID),
        ("Tax ID: 98-7654321", "98-7654321", Category.GOV_ID),
        ("Korean Business Registration No. 220-81-62856", "220-81-62856", Category.ID),
        # "Ave." before a directional, and a line-wrapped city.
        (
            "Address: 1200 Pennsylvania Ave. NW,\nWashington, DC 20004",
            "1200 Pennsylvania Ave. NW,\nWashington, DC 20004",
            Category.ADDRESS,
        ),
        # Emails wrapped across a line.
        ("Email: john.smith@acme-\ncorp.com", "john.smith@acme-\ncorp.com", Category.EMAIL),
        ("write to legal@hanbit\n.co.kr today", "legal@hanbit\n.co.kr", Category.EMAIL),
        # Capitalised romanized Korean names are people, not companies.
        ("LANDLORD: PARK SEO-JUN", "PARK SEO-JUN", Category.PERSON),
        # The firm before a title is an org; the title holder is the person.
        ("(갑) 주식회사 한빛 대표이사 홍길동 (인)", "주식회사 한빛", Category.ORG),
        ("한빛상사 대표 홍길동", "한빛상사", Category.ORG),
        ("한빛상사 대표 홍길동", "홍길동", Category.PERSON),
        # A role label before a title gives way to the real name.
        ("대리인 변호사 이현우, 법무법인 한빛 소속", "이현우", Category.PERSON),
        # Korean court case numbers, plates, messenger and insurance IDs.
        ("사건번호 2024가합12345 손해배상(기)", "2024가합12345", Category.ID),
        ("서울중앙지방법원 2023다98765 판결", "2023다98765", Category.ID),
        ("차량번호 12가 3456", "12가 3456", Category.ID),
        ("카카오톡 ID: hanbit_ceo", "hanbit_ceo", Category.ID),
        ("건강보험증번호 1-2345678901", "1-2345678901", Category.GOV_ID),
        # Spaced Korean dotted dates and day-first dotted dates.
        ("계약기간: 2025. 3. 1. ~ 2026. 2. 28.", "2026. 2. 28.", Category.DATE_OPERATIVE),
        ("Effective as of 01.03.2025 (the \"Effective Date\")", "01.03.2025", Category.DATE_OPERATIVE),
        # UK and US identifiers after their labels.
        ("UK National Insurance No. AB 12 34 56 C", "AB 12 34 56 C", Category.GOV_ID),
        ("Medicare ID 1EG4-TE5-MK73", "1EG4-TE5-MK73", Category.GOV_ID),
    ],
)
def test_gap_is_found_whole(text, target, category):
    assert (target, category) in _found(text)


def test_korean_address_stops_before_contact_field():
    text = "주소: 서울특별시 강남구 테헤란로 152, 연락처 010-1234-5678"
    found = _found(text)
    assert ("서울특별시 강남구 테헤란로 152", Category.ADDRESS) in found
    assert ("010-1234-5678", Category.PHONE) in found


def test_korean_address_keeps_trailing_dong():
    text = "주소: 서울특별시 강남구 테헤란로 152 (역삼동)\n대표: 김민준"
    assert ("서울특별시 강남구 테헤란로 152 (역삼동)", Category.ADDRESS) in _found(text)


@pytest.mark.parametrize(
    "text",
    [
        "ZIP 10118-1234 and section 555-1234 here",  # no phone label
        "금 이원",  # no 만/억/조 unit
        "자금 조달은 만원 단위로",  # 금 inside a word
        "account 12-34 was closed",  # too few digits for an account
        "Re-run Kim",  # English prefix, not a given name
        "Oh Re-entry clause",
        "Co-op Lee",
        "Son In-law",
        "변호사 비용은 각자 부담한다.",  # a title before a noun, not a name
        "세무사 사무소",
        "대표 이 사 회 결의",  # a spaced-out heading
        "대표 주 주 총 회",
        "Terms & Conditions Company",  # boilerplate heading, not a firm
        "Section 12-3456789 refers",  # no EIN label
        "SON IN-LAW CLAUSE",
        "2024개 1234",  # not a plate syllable
        "version 1.13.2020 here",  # month 13
        "Section 3.1.2 applies",
        "건강보험 가입",
    ],
)
def test_no_new_false_positives(text):
    assert _found(text) == []


def test_contact_label_is_not_a_person():
    assert not any(c is Category.PERSON for _, c in _found("Tel: +82-2-2145-2114"))


def test_id_acronym_is_not_an_org():
    found = _found("Employee SSN: 123-45-6789")
    assert ("123-45-6789", Category.SSN) in found
    assert not any(c is Category.ORG for _, c in found)


def test_korean_year_month_is_a_date_not_a_case_number():
    found = _found("2024년12월 31일")
    assert not any(c is Category.ID for _, c in found)


def test_id_labels_are_not_orgs():
    for text in ("NINO: AB123456C", "Medicare ID 1EG4-TE5-MK73"):
        assert not any(c is Category.ORG for _, c in _found(text)), text


def test_year_after_bank_name_is_not_an_account():
    assert not any(c is Category.BANK for _, c in _found("하나은행 2024년 실적"))


def test_iban_tail_is_not_a_phone():
    found = _found("are payable to IBAN NL91 ABNA 0417 1643 00.\n3. Notices to the Client:")
    assert ("NL91 ABNA 0417 1643 00", Category.BANK) in found
    assert not any(c is Category.PHONE for _, c in found)


def test_self_reference_before_title_is_not_a_person():
    found = _found("본인은 대표이사 최현우입니다.")
    assert not any(t.startswith("본인") for t, _ in found)
