"""Run the Python regex layer over sample texts and dump what it found, for
crates/blackbar-core/tests/parity.rs to compare against.

Usage: .venv/bin/python scripts/dump_parity_fixture.py > crates/blackbar-core/tests/fixtures/parity.json
       (a JSON list of strings on argv[1] replaces the built-in samples)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "src")

from redactor.detection import dates, precision
from redactor.detection.patterns import PatternDetector

PACK = Path("src/redactor/data/pattern_pack.json")

# One per helper branch or `re` quirk; the pattern pack covers the rules.
SAMPLES = [
    "",
    # Names: trailing labels, brackets, titles, repeated given name, wrapped lines
    "Name: Margaret Ellison\nBy: ____\nDear Mr. K. Osei,\nMs. Harriet Vance, Esq. agreed.",
    "Signed by: Naji N. Khoury Naji\n/s/ Henrietta Boateng\nAttn: Ready",
    "Tessa Quill\nRecords were kept. Contact (Helen Carter) or [Laura Finch] or Emma Stone).",
    "Reviewer: Mason Reed\nMiles Porter signed the notice.\nCounsel Austin Grant\nMason Street Office",
    "forwarded the file to Chase Morgan\n\fJulian Frost\nNorthgate Analytics LLC\n",
    "Print Name Social Security Number\nAttn: Nam Min Woo\nMary Smith-Jones and Mary Smith-Agreement",
    "Contact: Legal Department\nAttention: Julian Department\nDear Logistics Desk",
    "Tanaka Hiroko (田中 寛子) and John Smith (존 스미스); 제11조 (수익증권의 양도)",
    "Kim, Minsoo; Lee, YoungJae; Park, Ji-woo; Park, Re-run; Kim, Busan\nCEO: Yuri, Inbum\n  Sinju Park  \n",
    "Kim Min-jun met Seo-yeon Lee and PARK SEO-JUN. Co-op Lee did not.",
    # Orgs: role lines, wraps, blank-line headings, aliases, template cells, states
    "General Counsel\nNimbus Ventures LP and Maritime\nLogistics Corporation; Heron Vale Group\nInvoices",
    "Credit Agreement\n\nManpowerGroup Inc. is the Borrower. The Company, The Boeing Company, Acquired Company.",
    "WARRANTIES OF THE COMPANY The Company shall. Customer Bank Inc. Licensor Northgate Analytics LLC.",
    "ING BANK N.V., Issuing Bank, N.A., a Wyoming corporation, Wyoming Corporation, P&G Company, Coca-Cola Co., Ltd.",
    "Copperline Holdings (Guernsey) Ltd\t[**]\nGrandview Mercantile Bank, N.A.\nLadies and Gentlemen: Vossberg Trust Fund",
    "Vendor: Thornwick Holdings LLC\tAddress: 5 Main Street, Springfield",
    # Dates: cue on either side, nearest cue, shape default, Korean and Russian cues
    "Date of Birth: March 4, 1981. Effective as of January 2, 2020. On May 5, 1999 he left.",
    "생년월일 1990-01-02\n작성일자: 2024-03-04\n발생일 2024.5.6\n2024-06-30 이내에 입금",
    "дата рождения 01.03.1985; не позднее 01.03.2025; 31.12.2024; 32.13.2024; 5/6/2024; 2019–2024; 4893-7712",
    "We met on June 7, 2021 and payment follows. Determined June 8, 2021.",
    # Addresses: side-by-side columns, premises, Korean romanized, abroad
    "Notices\n88 Kemuning Road,\t\t9 Temasek Boulevard #16-04,\nLevel 3, Springfield\t\tSuntec Tower, Singapore 038989\nend",
    "Unit 1407, Block C, Harbour Crest Estate, 9 Kingfisher Road, Hong Kong. 1320 Pearl Street\n\nSanta Monica, CA 90405",
    "7, Daerim-ro 31-gil, Yeongdeungpo-gu, Seoul 07422, Korea; Unit 7, Calder Business Park, Wakefield WF4 3FL",
    # Identifiers and money beside Hangul, footnote marks, full-width digits
    "user@daum.net로 192.168.1.1에서 전화 02-123-4567, tel 555-1234, $1.2 billion, ₩5,000, 3.5 mn USD",
    "Signed 2024-01-01² and Copperline Holdings Ltd¹ on May 5, 2020½. cafe\u0301 555-013-0199\u0301",
    "tel 415 555 012１, ０１０ １２３４ ５６７８, account no. １２３４５６, 1.2.20２４, ABA ０21000021",
    "a\x1cb Dr.\x1cSmith $\x1c5 \u00a0Name:\u00a0Ada\u00a0Quill 😀 Vera Lind 😀 $20",
    "SSN 123-45-6789, 900-70-1234, 4111 1111 1111 1111, GB82 WEST 1234 5698 7654 32, ABA 021000021",
    "BTC 1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa, corporate registration no. 110111-1234567",
    "ref 3" + "z" * 34 + " end",  # Base58 run too big for 25 bytes
    "2-4-9 Marunouchi, Chiyoda-ku, Tokyo 100-0005",
]

# (text, surface): called directly, since the detector reaches only some branches.
IN_CONTEXT = [
    ("담당자: 김민수 확인", "김민수"),
    ("김민수 변호사", "김민수"),
    ("보고 김민수는 서류", "김민수"),
    ("김민수는 서명하였다", "김민수"),
    ("성명\n\n1\n김민수\n", "김민수"),
    ("성명\n1\n김민수\n2\n이영희\n", "이영희"),
    ("Vossberg Holdings LLC — Mason Reed", "Mason Reed"),
    ("Mason Reed\nVossberg Holdings LLC", "Mason Reed"),
    ("The Purchase Order", "Purchase Order"),
    ("copies to Grant Field", "Grant Field"),
    ("Grant Field approved it", "Grant Field"),
]
SURFACES = [
    "Work Product", "DELIVERABLES", "Vossberg", "Secured Obligations", "Shipping Services",
    "Remaining Funding", "Keating", "Goldring", "Implied Warranties", "N.V.", "of to", "", "NDA",
    "Søren", "Reed", "Childcare", "\u212a", "Mary-Ann O'Neil", "J. Smith", "General Counsel",
    "Ada\nQuill", "Ada B. C. D. Quill",
]
DATE_CUES = ["born on 1990-01-02", "1990-01-02 생일", "생일1990-01-02", "발생일 1990-01-02", "due 1990-01-02"]


def main():
    if len(sys.argv) > 1:
        texts = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    else:
        entries = json.loads(PACK.read_text(encoding="utf-8"))["entries"]
        texts = SAMPLES + list(dict.fromkeys(e["value"] for e in entries))
    detector = PatternDetector()
    fixture = {
        "detect": [
            [t, [[s.start, s.end, s.text, s.category.value, s.confidence, s.rule_id]
                 for s in detector.detect(t)]]
            for t in texts
        ],
        "in_context": [
            [t, t.index(s), t.index(s) + len(s),
             precision.person_name_in_context(t, t.index(s), t.index(s) + len(s))]
            for t, s in IN_CONTEXT
        ],
        "surfaces": [
            [s, precision.looks_distinctive(s), precision.model_person_name(s)] for s in SURFACES
        ],
        "date_cues": [
            [t, t.index("1990"), dates.has_personal_date_cue(t, t.index("1990"))] for t in DATE_CUES
        ],
    }
    # One case per line keeps a changed span readable in a diff.
    sections = []
    for name, rows in fixture.items():
        lines = ",\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
        sections.append(f"{json.dumps(name)}: [\n{lines}\n]")
    print("{" + ",\n".join(sections) + "}")


if __name__ == "__main__":
    main()
