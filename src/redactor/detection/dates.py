"""Context-aware DATE classification: personal vs operative.

Split policy (locked): a calendar date is `DATE` (personal, auto-redacted) or
`DATE_OPERATIVE` (effective/term/maturity/expiration/commencement/termination —
detected but routed to human review, NOT auto-redacted). Ambiguous dates
default by shape: unlabeled ISO/numeric and unlabeled Korean calendar forms
are treated as document/admin dates (operative) so they are not auto-redacted
as DOB; English prose dates without cues still default to personal.

The classifier scans ±40 chars around each regex date hit for operative cues
(contract-effective language) vs personal cues (date-of-birth). Personal cues
take precedence (a DOB near "effective" language is still personal).

Korean admin-date cues (시행일자, 감사기간, …) follow Marker-Inc-Korea/ko-pii
birth-date non-birth denylist policy (MIT): those dates are operative, not DOB.
"""

from __future__ import annotations

import re

from redactor.models import Category

_WINDOW = 40

# Operative stems: leading Latin word boundary so "term" does not fire inside
# "determine". Prefix stems (matur/expir/…) may continue with letters
# ("maturity", "expires").
_OPERATIVE_PREFIX_STEMS = (
    "commenc", "expir", "matur", "execut", "terminat",
)
_OPERATIVE_WORD_STEMS = (
    "effective", "as of", "entered into", "dated", "term",
    "closing", "close date", "start date", "end date", "renewal",
    "commences", "expires",
)
_OPERATIVE_STEM_RE = re.compile(
    r"(?<![a-z])(?:"
    + "|".join(
        re.escape(s) + r"[a-z]*"
        for s in sorted(_OPERATIVE_PREFIX_STEMS, key=len, reverse=True)
    )
    + "|"
    + "|".join(
        re.escape(s) + r"(?![a-z])"
        for s in sorted(_OPERATIVE_WORD_STEMS, key=len, reverse=True)
    )
    + r")"
)

# Korean / admin operative cues (substring match on original window casing).
_KO_OPERATIVE_CUES = (
    "선고일자", "선고일", "심사일자", "심사일", "처리일자", "처리일",
    "회의일자", "회의일", "시행일자", "시행일", "공포일자", "공포일",
    "배포일자", "배포일", "발령일자", "발령일", "접수일자", "접수일",
    "회신일자", "회신일", "통보일자", "통보일", "처분일자", "처분일",
    "발급일자", "발급일", "유효기간", "평가기간",     "계약기간",
    "임대기간", "임대일", "임차기간",
    "감사기간", "출동일자", "종결일자", "작성일자", "발생일시",
    "발생일", "발효일", "효력 발생일", "결재일자", "결재일",
    "회계기간", "회계연도", "기준일",
    "사용기한", "유통기한", "제조일자", "제조일", "제조연월일", "소비기한",
    "유효일자", "유효일", "포장일자", "포장일", "출고일자", "출고일",
    "계약일", "개시일", "종료일", "만료일", "체결일", "제기일", "제소일",
)

# Payment/deadline language that must appear *after* the date
# ("2024-06-30 이내에 입금") — not elsewhere in the ±40 window, or DOBs
# near "출산 예정" / later "입금" lines get stolen as operative.
_KO_DEADLINE_SUFFIX_CUES = ("이내", "입금", "지급", "마감", "이체", "송금", "납기")
_EN_DEADLINE_SUFFIX_STEMS = ("within", "due", "deposit", "payment")

# A bare "Date:" label (the document/letter date) — operative. Does NOT match
# "Date of Birth:" (the char after "date" is a space then "of", not ":").
_DATE_LABEL_RE = re.compile(r"\bdate\s*:", re.IGNORECASE)

# Personal cues — a date of birth. Takes precedence over operative cues.
# Hangul cues use token boundaries so "생일" does not fire inside "발생일".
_PERSONAL_CUES = ("date of birth", "dob", "born on", "birthday", "birth date")
# Russian cues: date of birth vs contract timing (signing, term, termination,
# "no later than", "by the end of").
_RU_PERSONAL_CUE_RE = re.compile(r"(?i)(?:дата\s+рождени|родил|рожд[её]н|г\.\s*р\.)")
_RU_OPERATIVE_CUE_RE = re.compile(
    r"(?i)(?:растор|вступ|срок|не\s+позднее|до\s+конца|в\s+конце|заключ|действ|"
    r"подписан|начал|оконч|истеч|с\s+даты|от\s+даты|прекращ)"
)
_KO_PERSONAL_CUE_RE = re.compile(
    r"(?<![가-힣])(?:생년월일|출생일|출생연월일|탄생일|생일|출생|탄생|"
    r"태어난|태어났|태어나신|태어나|년생)(?![가-힣])"
)

# Unlabeled ISO / slash forms are almost always document or deadline dates.
# Korean 년·월·일 and English month names keep the personal default so
# unlabeled DOBs remain auto-redacted.
_DOCUMENT_DATE_SHAPE_RE = re.compile(
    r"^(?:"
    r"\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}/\d{1,2}/\d{2,4}"
    r")$"
)


def _rightmost(matches: list[re.Match[str]]) -> int:
    return matches[-1].start() if matches else -1


def classify_date(text: str, start: int, end: int) -> Category:
    """Return DATE (personal) or DATE_OPERATIVE for a date span at [start, end)."""
    lo = max(0, start - _WINDOW)
    hi = min(len(text), end + _WINDOW)
    # Prefer the closest preceding cue so a DOB line above an admin date
    # ("생년월일 …\\n작성일자: …") does not steal the lower date.
    prefix = text[lo:start]
    prefix_lower = prefix.lower()
    nearest: tuple[int, Category] | None = None

    def _consider(pos: int, category: Category) -> None:
        nonlocal nearest
        if pos < 0:
            return
        if nearest is None or pos > nearest[0]:
            nearest = (pos, category)

    for cue in _PERSONAL_CUES:
        _consider(prefix_lower.rfind(cue), Category.DATE)
    for match in _KO_PERSONAL_CUE_RE.finditer(prefix):
        _consider(match.start(), Category.DATE)
    for match in _RU_PERSONAL_CUE_RE.finditer(prefix):
        _consider(match.start(), Category.DATE)
    for match in _RU_OPERATIVE_CUE_RE.finditer(prefix):
        _consider(match.start(), Category.DATE_OPERATIVE)
    _consider(_rightmost(list(_OPERATIVE_STEM_RE.finditer(prefix_lower))), Category.DATE_OPERATIVE)
    for cue in _KO_OPERATIVE_CUES:
        _consider(prefix.rfind(cue), Category.DATE_OPERATIVE)
    if nearest is not None:
        return nearest[1]

    suffix = text[end:hi]
    suffix_lower = suffix.lower()
    if any(cue in suffix for cue in _KO_DEADLINE_SUFFIX_CUES):
        return Category.DATE_OPERATIVE
    if any(stem in suffix_lower for stem in _EN_DEADLINE_SUFFIX_STEMS):
        return Category.DATE_OPERATIVE

    ctx = text[lo:hi]
    ctx_lower = ctx.lower()
    if _OPERATIVE_STEM_RE.search(ctx_lower):
        return Category.DATE_OPERATIVE
    for cue in _KO_OPERATIVE_CUES:
        if cue in ctx:
            return Category.DATE_OPERATIVE
    if _DATE_LABEL_RE.search(ctx):
        return Category.DATE_OPERATIVE

    surface = " ".join(text[start:end].split())
    if _DOCUMENT_DATE_SHAPE_RE.fullmatch(surface):
        return Category.DATE_OPERATIVE
    return Category.DATE  # English prose dates without cues → personal


def has_personal_date_cue(text: str, start: int, end: int | None = None) -> bool:
    """True when a DOB-style cue appears near the date (prefix preferred)."""
    del end  # reserved for symmetric windows if needed later
    lo = max(0, start - _WINDOW)
    hi = min(len(text), start + _WINDOW)
    prefix = text[lo:start]
    prefix_lower = prefix.lower()
    window = text[lo:hi]
    window_lower = window.lower()
    if any(cue in prefix_lower for cue in _PERSONAL_CUES):
        return True
    if _KO_PERSONAL_CUE_RE.search(prefix):
        return True
    if any(cue in window_lower for cue in _PERSONAL_CUES):
        return True
    return bool(_KO_PERSONAL_CUE_RE.search(window))
