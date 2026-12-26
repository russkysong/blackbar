"""Irreversibility checks for Korean / hybrid documents.

Cosmetic black-box-over-text ("redact slop") must never pass: after export,
sensitive values must be absent from every independent extractor and from
raw PDF bytes for ASCII secrets. Detection quality is out of scope here —
this file only burns known surfaces and proves they cannot be recovered.
"""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest

from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import find_all_occurrences, locate
from redactor.pdf.redact import apply_redactions, verify_absent

_SENSITIVE = [
    "주식회사 한빛테크",
    "Helen Carter",
    "김민준",
    "900101-1234567",
    "02-123-4567",
    "h.carter@hanbit.example",
    "15,000,000원",
]

_BODY = (
    "용역계약서\n\n"
    "본 계약은 주식회사 한빛테크와 Helen Carter 간에 체결한다.\n"
    "담당 변호사 김민준이 검토했다.\n"
    "주민등록번호: 900101-1234567\n"
    "연락처: 02-123-4567\n"
    "이메일: h.carter@hanbit.example\n"
    "보수: 15,000,000원\n"
    "비밀유지 조항은 공개한다.\n"
)

_MAC_KO_FONTS = (
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
)


def _korean_fontfile() -> str | None:
    for path in _MAC_KO_FONTS:
        if Path(path).is_file():
            return path
    return None


@pytest.fixture
def hybrid_pdf(tmp_path: Path) -> Path:
    fontfile = _korean_fontfile()
    if fontfile is None:
        pytest.skip("no system Korean font available to embed Hangul in a test PDF")
    path = tmp_path / "ko_hybrid.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_font(fontname="ko", fontfile=fontfile)
    page.insert_text((50, 72), _BODY, fontsize=11, fontname="ko")
    doc.save(path)
    doc.close()
    return path


def test_hybrid_korean_pdf_redaction_is_irreversible(hybrid_pdf: Path, tmp_path: Path):
    out = tmp_path / "ko_hybrid_redacted.pdf"
    boxes = []
    present: list[str] = []
    with PdfDocument(hybrid_pdf) as doc:
        for value in _SENSITIVE:
            occurrences = find_all_occurrences(doc.text, value)
            assert occurrences, f"fixture missing expected surface {value!r}"
            present.append(value)
            for start, end in occurrences:
                boxes.extend(locate(doc, start, end))
    assert boxes
    apply_redactions(hybrid_pdf, boxes, out)

    result = verify_absent(out, present)
    assert result.safe, f"recoverable secrets after redaction: {result.leaks}"

    raw = out.read_bytes()
    for value in present:
        assert value.encode("utf-8") not in raw, f"UTF-8 remnant of {value!r}"
        assert value.encode("utf-16-be") not in raw, f"UTF-16 remnant of {value!r}"

    remaining = "".join(page.get_text() for page in fitz.open(out))
    for value in present:
        assert value not in remaining
    # Non-sensitive scaffolding must survive — not a carpet-bomb.
    assert "비밀유지" in remaining
    assert "용역계약서" in remaining


def test_paint_over_without_content_removal_is_caught_as_unsafe(hybrid_pdf: Path, tmp_path: Path):
    """Control: drawing a black rect WITHOUT apply_redactions leaves text
    extractable — the verifier must refuse that as unsafe slop."""
    out = tmp_path / "slop.pdf"
    doc = fitz.open(hybrid_pdf)
    try:
        page = doc[0]
        # Cover the whole page visually; leave the content stream intact.
        page.draw_rect(page.rect, color=(0, 0, 0), fill=(0, 0, 0))
        doc.save(out, garbage=4, deflate=True, clean=True)
    finally:
        doc.close()

    result = verify_absent(out, _SENSITIVE)
    assert not result.safe, "paint-over-only must fail extraction-safety"
    assert result.leaks, "expected concrete leak reports for intact text layer"
