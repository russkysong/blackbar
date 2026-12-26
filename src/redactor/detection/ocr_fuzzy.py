"""OCR-fuzzy recovery of checksummed identifiers on scanned documents.

When OCR misreads a single digit of an SSN / card / IBAN / routing / BTC
address, the checksum validator fails and the regex layer drops the match — a
recall loss on exactly the documents (scanned contracts) where redaction
matters most. This post-step re-scans the text for checksum-rule matches that
FAILED validation, and where the digit run is one OCR edit from valid AND falls
on OCR'd text, re-emits the span at low confidence for human review.

Gating on OCR text (the `is_ocr(start, end)` callable) is what keeps this safe:
in clean extracted text, a near-miss checksum is almost certainly a non-ID
number, so it stays dropped (e.g. the `000-12-3456` SSN negative).
"""

from __future__ import annotations

from collections.abc import Callable
import re

from redactor.detection import checksums
from redactor.detection.patterns import iter_regex_rules
from redactor.models import Category, Source, TextSpan

# True checksum validators (single-edit recovery is meaningful). Phone/
# ipv6 validators are shape checks, not checksums — fuzzy recovery there is
# noise, so they are excluded.
_CHECKSUM_VALIDATORS = frozenset(
    {checksums.luhn_ok, checksums.iban_ok, checksums.aba_ok,
     checksums.ssn_ok, checksums.itin_ok, checksums.btc_ok, checksums.ipv4_ok}
)


def recover_fuzzy_checksums(
    text: str, is_ocr: Callable[[int, int], bool]
) -> list[TextSpan]:
    """Re-emit checksummed IDs the regex layer dropped because OCR misread a
    digit. `is_ocr(start, end)` decides whether a candidate char range came
    from OCR'd image text (the gate that prevents false recovery on clean
    text). Recovered spans are low-confidence review candidates."""
    out: list[TextSpan] = []
    seen: set[tuple[int, int, Category]] = set()
    for rule in iter_regex_rules():
        if rule.validator not in _CHECKSUM_VALIDATORS:
            continue
        for m in rule.pattern.finditer(text):
            start, end = m.span(rule.group)
            if start >= end:
                continue
            raw = text[start:end]
            if rule.validator(raw):
                continue  # already valid -> detected normally upstream
            if not is_ocr(start, end):
                continue
            if not checksums.fuzzy_near_valid(raw, rule.validator):
                continue
            key = (start, end, rule.category)
            if key in seen:
                continue
            seen.add(key)
            out.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=raw,
                    category=rule.category,
                    confidence=0.5,
                    sources=[Source.REGEX, Source.OCR],
                )
            )
    out.extend(_recover_labeled_ocr_ssns(text, is_ocr, seen))
    out.extend(_recover_labeled_ocr_korean_ids(text, is_ocr, seen))
    return out


_LABELED_OCR_SSN_RE = re.compile(
    r"(?i:(?:S[SB8]N|ITIN|social[ \t]+security))[ \t]*(?:no\.?|number|#)?"
    r"[ \t]*[:#-]?[ \t]*(\d{3}[- .]?\d{2}[- .]?\d{4})"
)
_LABELED_OCR_KR_RRN_RE = re.compile(
    r"(?:주민등록번호)\s*[:：\-]?\s*((?:\d[ \t.\-]*){12,}\d)"
)
_LABELED_OCR_KR_FRN_RE = re.compile(
    r"(?:외국인등록번호)\s*[:：\-]?\s*((?:\d[ \t.\-]*){12,}\d)"
)
_LABELED_OCR_KR_BRN_RE = re.compile(
    r"(?:사업자등록번호|사업자번호|BRN)\s*[:：\-]?\s*"
    r"((?:\d[ \t.\-]*){9,}\d)"
)
_LABELED_OCR_KR_DL_RE = re.compile(
    r"(?:운전면허번호|운전면허|면허번호)\s*[:：]?\s*"
    r"(\d{2}[ \t.\-]\d{2}[ \t.\-]\d{6}[ \t.\-]\d{2})"
)


def _recover_labeled_ocr_ssns(
    text: str, is_ocr: Callable[[int, int], bool], seen: set[tuple[int, int, Category]]
) -> list[TextSpan]:
    """Recover a noisy SSN/ITIN only beside an explicit same-line label.

    Tesseract can join a label and value ("SSN545...") or turn a separator
    into punctuation ("545-12.0734"). An unrestricted document-wide digit
    window is unsafe: unrelated dates, page numbers, and amounts can combine
    into a valid-looking SSN across multiple lines.
    """
    out: list[TextSpan] = []
    for match in _LABELED_OCR_SSN_RE.finditer(text):
        start, end = match.span(1)
        raw = text[start:end]
        if not is_ocr(start, end):
            continue
        if "." not in raw:
            # Normal formatted/compact values are already handled by the
            # primary validated rules; this path exists only for OCR damage.
            continue
        if not (checksums.ssn_ok(raw) or checksums.itin_ok(raw)):
            continue
        key = (start, end, Category.SSN)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            TextSpan(
                start=start,
                end=end,
                text=raw,
                category=Category.SSN,
                confidence=0.5,
                sources=[Source.REGEX, Source.OCR],
            )
        )
    return out


def _recover_labeled_ocr_korean_ids(
    text: str, is_ocr: Callable[[int, int], bool], seen: set[tuple[int, int, Category]]
) -> list[TextSpan]:
    """Recover near-miss Korean RRN/BRN/DL only beside an explicit label."""
    out: list[TextSpan] = []
    candidates = (
        (_LABELED_OCR_KR_RRN_RE, checksums.korean_resident_id_ok),
        (_LABELED_OCR_KR_FRN_RE, checksums.korean_foreigner_id_ok),
        (_LABELED_OCR_KR_BRN_RE, checksums.korean_business_reg_ok),
        (_LABELED_OCR_KR_DL_RE, checksums.korean_driver_license_ok),
    )
    for pattern, validator in candidates:
        for match in pattern.finditer(text):
            start, end = match.span(1)
            raw = text[start:end]
            if not is_ocr(start, end):
                continue
            if validator(raw):
                continue  # clean labeled values are handled by KoreanDetector
            if not checksums.fuzzy_near_valid(raw, validator):
                continue
            key = (start, end, Category.GOV_ID)
            if key in seen:
                continue
            seen.add(key)
            out.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=raw,
                    category=Category.GOV_ID,
                    confidence=0.5,
                    sources=[Source.REGEX, Source.OCR],
                )
            )
    return out
