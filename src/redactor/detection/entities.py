"""Conservative English entity metadata shared by export styles."""

from __future__ import annotations

import re

from redactor.models import Category, TextSpan


_LAW_FIRM_RE = re.compile(
    r"\b(?:law (?:firm|offices?)|attorneys? at law)\b|\bL\.?L\.?P\.?$",
    re.IGNORECASE,
)
_COMPANY_RE = re.compile(
    r"\b(?:incorporated|inc\.?|corporation|corp\.?|company|co\.?|"
    r"limited|ltd\.?|L\.?L\.?C\.?|P\.?L\.?C\.?)$",
    re.IGNORECASE,
)
_ORG_PREFIX_RE = re.compile(
    r"^(?:the\s+|law (?:firm|offices?) of\s+|"
    r"(?:주식회사|유한회사|합자회사|합명회사|법무법인(?:\s*\(유한\))?|"
    r"법률사무소|사단법인|재단법인)\s*)",
    re.IGNORECASE,
)
_ORG_SUFFIX_RE = re.compile(
    r"\s*,?\s+(?:L\.?L\.?P\.?|L\.?L\.?C\.?|P\.?L\.?C\.?|P\.?C\.?|"
    r"incorporated|inc\.?|corporation|corp\.?|company|co\.?|limited|ltd\.?)$",
    re.IGNORECASE,
)
_LATIN_NAME = r"[A-Z][A-Za-z.'\-]+(?:\s+[A-Z][A-Za-z.'\-]+)+"
_HANGUL_NAME = r"[가-힣]{2,5}(?:\s+[가-힣]{2,5}){0,2}"
_LATIN_HANGUL_PERSON_RE = re.compile(
    rf"(?<![A-Za-z가-힣])({_LATIN_NAME})\s*[（(]\s*({_HANGUL_NAME})\s*[）)]"
)
_HANGUL_LATIN_PERSON_RE = re.compile(
    rf"(?<![가-힣])({_HANGUL_NAME})\s*[（(]\s*({_LATIN_NAME})\s*[）)]"
)


def _nearby(text: str, span: TextSpan, before: int = 72) -> str:
    line_start = text.rfind("\n", 0, span.start) + 1
    return text[max(line_start, span.start - before) : span.end]


def _normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def _subtype(text: str, span: TextSpan) -> str | None:
    nearby = _nearby(text, span)
    lower = nearby.casefold()
    if span.category is Category.PERSON:
        if re.search(r"\b(?:attorney|counsel|lawyer|solicitor|barrister)\b", lower) or re.search(
            r"(?:변호사|법률대리인|법무사)", nearby
        ):
            return "attorney"
        if re.search(
            r"\b(?:chief (?:executive|financial|operating) officer|"
            r"president|director|executive)\b",
            lower,
        ) or re.search(r"(?:대표이사|대표|사장|임원)", nearby):
            return "executive"
        if re.search(r"\b(?:representative|authorized signatory|signatory)\b", lower) or re.search(
            r"(?:대리인|서명권자)", nearby
        ):
            return "representative"
        return "person"
    if span.category is Category.ORG:
        if (
            _LAW_FIRM_RE.search(span.text)
            or _LAW_FIRM_RE.search(nearby)
            or re.search(r"(?:법무법인|법률사무소)", span.text)
        ):
            return "law_firm"
        if _COMPANY_RE.search(span.text) or re.search(
            r"^(?:주식회사|유한회사|합자회사|합명회사)", span.text
        ):
            return "company"
        return "organization"
    if span.category is Category.ADDRESS:
        if re.search(r"\bregistered (?:office|address)\b", lower) or "등기주소" in nearby:
            return "registered_address"
        if re.search(r"\b(?:office|business) address\b", lower) or re.search(
            r"(?:사무소|사업장)\s*주소", nearby
        ):
            return "office_address"
        return "address"
    if span.category is Category.GOV_ID:
        if re.search(r"\bpassport\b", lower) or "여권" in nearby:
            return "passport"
        if re.search(r"\b(?:driver'?s? licen[cs]e|driving licen[cs]e)\b", lower) or "운전면허" in nearby:
            return "driver_license"
        if (
            re.search(r"\b(?:business registration|BRN)\b", lower)
            or re.search(r"(?:사업자등록번호|사업자번호)", nearby)
            or re.fullmatch(r"\d{3}-\d{2}-\d{5}", span.text.strip())
            or (
                re.fullmatch(r"\d{10}", span.text.strip())
                and re.search(r"(?:사업자|BRN)", nearby)
            )
        ):
            return "business_reg"
        digits = re.sub(r"\D", "", span.text)
        if (
            re.search(r"(?:외국인등록번호|외국인번호)", nearby)
            or re.search(r"\bFRN\b", nearby)
            or (len(digits) == 13 and digits[6] in "5678")
        ):
            return "foreigner_reg"
        if re.search(r"\b(?:national id|identity card)\b", lower) or re.search(
            r"(?:주민등록번호|신분증)", nearby
        ) or (len(digits) == 13 and digits[6] in "1234"):
            return "national_id"
        return "government_id"
    return None


def _entity_key(span: TextSpan) -> str | None:
    if span.category is Category.PERSON:
        from redactor.detection.korean_names import person_canonical_key

        return person_canonical_key(span.text)
    if span.category is Category.ORG:
        surface = _ORG_PREFIX_RE.sub("", _normalized(span.text))
        surface = _ORG_SUFFIX_RE.sub("", surface).strip(" ,.-")
        return f"org:{surface}"
    if span.category in (Category.ADDRESS, Category.GOV_ID):
        return f"{span.category.value}:{_normalized(span.text)}"
    return None


def _bilingual_person_key_map(text: str) -> dict[str, str]:
    """Map Latin/Hangul paren-pair surfaces to one Hangul-canonical person key."""
    from redactor.detection.korean_names import person_canonical_key

    linked: dict[str, str] = {}

    def _remember(latin: str, hangul: str) -> None:
        hangul_compact = re.sub(r"\s+", "", hangul)
        key = person_canonical_key(
            hangul_compact if re.fullmatch(r"[가-힣]{2,4}", hangul_compact) else hangul
        )
        for surface in (latin, hangul, hangul_compact):
            linked[_normalized(surface)] = key

    for match in _LATIN_HANGUL_PERSON_RE.finditer(text):
        _remember(match.group(1), match.group(2))
    for match in _HANGUL_LATIN_PERSON_RE.finditer(text):
        _remember(match.group(2), match.group(1))
    return linked


def enrich_entities(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """Add metadata without creating, removing, or moving detection spans."""
    out: list[TextSpan] = []
    bilingual = _bilingual_person_key_map(text)
    for span in spans:
        subtype = _subtype(text, span)
        entity_key = _entity_key(span)
        if (
            span.category is Category.PERSON
            and (linked := bilingual.get(_normalized(span.text)))
        ):
            entity_key = linked
        if subtype != span.subtype or entity_key != span.entity_key:
            span = span.model_copy(
                update={"subtype": subtype, "entity_key": entity_key}
            )
        out.append(span)

    # Link a surname-only reference only when exactly one detected full person
    # owns that surname. Shared surnames stay separate rather than guessing.
    surname_keys: dict[str, set[str]] = {}
    for span in out:
        tokens = _normalized(span.text).split()
        if span.category is Category.PERSON and len(tokens) > 1 and span.entity_key:
            surname_keys.setdefault(tokens[-1], set()).add(span.entity_key)
    unique_surnames = {
        surname: next(iter(keys))
        for surname, keys in surname_keys.items()
        if len(keys) == 1
    }
    out = [
        span.model_copy(update={"entity_key": unique_surnames[_normalized(span.text)]})
        if span.category is Category.PERSON
        and " " not in _normalized(span.text)
        and _normalized(span.text) in unique_surnames
        else span
        for span in out
    ]
    return out
