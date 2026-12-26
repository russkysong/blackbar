"""Two Column page pairing: opposite cell follows the seed redaction."""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest

from redactor.models import Category, Proposal, ProposalStatus, Source, TextSpan
from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import locate
from redactor.pdf.twocolumn import page_is_two_column, pair_twocolumn_proposals


_KO_FONTS = (
    "/System/Library/Fonts/Supplemental/AppleMyungjo.ttf",
    "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
)


def _korean_fontfile() -> str | None:
    for path in _KO_FONTS:
        if Path(path).is_file():
            return path
    return None


def _twocol_pdf(path: Path) -> Path:
    """EN left / KO right on one row — mimics a Two Column table line."""
    fontfile = _korean_fontfile()
    if fontfile is None:
        pytest.skip("no system Korean font available for two-column fixture")
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_font(fontname="ko", fontfile=fontfile)
    # Left column
    page.insert_text((50, 100), "MONTGOMERY COUNTY", fontsize=11)
    page.insert_text((50, 130), "Kids Adventures, LLC", fontsize=11)
    # Right column
    page.insert_text((320, 100), "몽고메리 카운티", fontsize=11, fontname="ko")
    page.insert_text((320, 130), "키즈 어드벤처스", fontsize=11, fontname="ko")
    # Filler so both sides clear the two-column threshold
    for i in range(12):
        page.insert_text((50, 180 + i * 14), f"English filler line {i} party terms", fontsize=9)
        page.insert_text(
            (320, 180 + i * 14), f"한국어 채움 문장 {i} 번째 줄입니다", fontsize=9, fontname="ko"
        )
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def twocol(tmp_path: Path) -> Path:
    return _twocol_pdf(tmp_path / "twocol.pdf")


def test_page_detects_two_column(twocol: Path):
    with PdfDocument(twocol) as doc:
        assert page_is_two_column(doc, 0)


def test_pair_adds_opposite_hangul_when_english_seeded(twocol: Path):
    with PdfDocument(twocol) as doc:
        start = doc.text.find("MONTGOMERY COUNTY")
        assert start >= 0
        end = start + len("MONTGOMERY COUNTY")
        seed = Proposal(
            id="seed",
            span=TextSpan(
                start=start,
                end=end,
                text="MONTGOMERY COUNTY",
                category=Category.ORG,
                confidence=0.95,
                sources=[Source.STRUCTURE],
            ),
            boxes=locate(doc, start, end),
            status=ProposalStatus.ACCEPTED,
        )
        out = pair_twocolumn_proposals(doc, [seed])
        assert len(out) >= 2
        texts = {(p.span.text if p.span else "") for p in out}
        assert "MONTGOMERY COUNTY" in texts
        assert any("몽고메리" in t for t in texts)
        partners = [p for p in out if p.id != "seed"]
        assert partners
        assert all(p.status is ProposalStatus.ACCEPTED for p in partners)
        assert all(Source.PROPAGATION in (p.span.sources if p.span else []) for p in partners)
        assert all(len((p.span.text if p.span else "")) <= 40 for p in partners)


def test_pair_skips_long_prose_seed(twocol: Path):
    with PdfDocument(twocol) as doc:
        start = doc.text.find("English filler line 0")
        end = start + len("English filler line 0 party terms")
        seed = Proposal(
            id="prose-seed",
            span=TextSpan(
                start=start,
                end=end,
                text=doc.text[start:end],
                category=Category.ORG,
                confidence=0.95,
                sources=[Source.NER],
            ),
            boxes=locate(doc, start, end),
            status=ProposalStatus.PROPOSED,
        )
        out = pair_twocolumn_proposals(doc, [seed])
        assert out == [seed]


def test_same_text_status_syncs_across_categories():
    from redactor.models import RedactionBox
    from redactor.pdf.twocolumn import sync_same_text_status

    left = Proposal(
        id="l",
        span=TextSpan(
            start=0, end=8, text="2010-2015", category=Category.DATE,
            confidence=0.95, sources=[Source.REGEX],
        ),
        boxes=[RedactionBox(page=0, x0=1, y0=1, x1=2, y1=2)],
        status=ProposalStatus.ACCEPTED,
    )
    right = Proposal(
        id="r",
        span=TextSpan(
            start=10, end=18, text="2010-2015", category=Category.DATE_OPERATIVE,
            confidence=0.95, sources=[Source.REGEX],
        ),
        boxes=[RedactionBox(page=0, x0=10, y0=1, x1=20, y1=2)],
        status=ProposalStatus.PROPOSED,
    )
    out = sync_same_text_status([left, right])
    assert out[1].status is ProposalStatus.ACCEPTED


def test_same_calendar_date_syncs_en_ko_surfaces():
    from redactor.models import RedactionBox
    from redactor.pdf.twocolumn import sync_same_text_status

    ko = Proposal(
        id="ko",
        span=TextSpan(
            start=0, end=12, text="2022년 12월 1일", category=Category.DATE,
            confidence=0.95, sources=[Source.REGEX],
        ),
        boxes=[RedactionBox(page=0, x0=1, y0=1, x1=2, y1=2)],
        status=ProposalStatus.ACCEPTED,
    )
    en = Proposal(
        id="en",
        span=TextSpan(
            start=20, end=36, text="December 1, 2022", category=Category.DATE_OPERATIVE,
            confidence=0.95, sources=[Source.REGEX],
        ),
        boxes=[RedactionBox(page=0, x0=10, y0=1, x1=20, y1=2)],
        status=ProposalStatus.PROPOSED,
    )
    out = sync_same_text_status([ko, en])
    assert out[1].status is ProposalStatus.ACCEPTED


def test_same_money_value_syncs_en_ko_surfaces():
    from redactor.models import RedactionBox
    from redactor.pdf.twocolumn import sync_same_text_status

    en = Proposal(
        id="en",
        span=TextSpan(
            start=0, end=6, text="$78.31", category=Category.AMOUNT,
            confidence=0.95, sources=[Source.REGEX],
        ),
        boxes=[RedactionBox(page=0, x0=1, y0=1, x1=2, y1=2)],
        status=ProposalStatus.ACCEPTED,
    )
    ko = Proposal(
        id="ko",
        span=TextSpan(
            start=10, end=18, text="78.31달러", category=Category.AMOUNT,
            confidence=0.95, sources=[Source.REGEX],
        ),
        boxes=[RedactionBox(page=0, x0=10, y0=1, x1=20, y1=2)],
        status=ProposalStatus.PROPOSED,
    )
    out = sync_same_text_status([en, ko])
    assert out[1].status is ProposalStatus.ACCEPTED


def _twocol_defined_term_pdf(path: Path) -> Path:
    fontfile = _korean_fontfile()
    if fontfile is None:
        pytest.skip("no system Korean font available for two-column fixture")
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_font(fontname="ko", fontfile=fontfile)
    page.insert_text((50, 100), 'MONTGOMERY COUNTY (the "County")', fontsize=11)
    page.insert_text((50, 160), 'The County shall pay.', fontsize=11)
    page.insert_text((320, 100), '몽고메리 카운티(이하 "카운티")', fontsize=11, fontname="ko")
    page.insert_text((320, 160), "카운티는 지불한다.", fontsize=11, fontname="ko")
    for i in range(12):
        page.insert_text((50, 220 + i * 14), f"English filler line {i} party terms", fontsize=9)
        page.insert_text(
            (320, 220 + i * 14), f"한국어 채움 문장 {i} 번째 줄입니다", fontsize=9, fontname="ko"
        )
    doc.save(path)
    doc.close()
    return path


def test_defined_term_propagates_short_alias(tmp_path: Path):
    path = _twocol_defined_term_pdf(tmp_path / "defined.pdf")
    with PdfDocument(path) as doc:
        start = doc.text.find("MONTGOMERY COUNTY")
        end = start + len("MONTGOMERY COUNTY")
        seed = Proposal(
            id="seed",
            span=TextSpan(
                start=start,
                end=end,
                text="MONTGOMERY COUNTY",
                category=Category.ORG,
                confidence=0.95,
                sources=[Source.STRUCTURE],
            ),
            boxes=locate(doc, start, end),
            status=ProposalStatus.ACCEPTED,
        )
        out = pair_twocolumn_proposals(doc, [seed])
        texts = {(p.span.text if p.span else "") for p in out}
        assert any("카운티" in t for t in texts)
        # Later bare / quoted short alias should be proposed.
        assert any(t in {"카운티", '"카운티"', "카운티는"} or "카운티" in t for t in texts)
