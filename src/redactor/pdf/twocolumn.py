"""Two-column (Two Column style) pairing: redact the opposite *entity*, not the cell.

When a short person/org/address/contact hit sits on a clear two-column page,
propose the vertically aligned line in the other column. Dates, amounts, and
long prose seeds are left alone — pairing those was painting whole Two Column
cells black.
"""

from __future__ import annotations

import re
import uuid

from redactor.models import (
    Category,
    Proposal,
    ProposalStatus,
    RedactionBox,
    Sensitivity,
    Source,
    TextSpan,
)
from redactor.pdf.document import PdfDocument, Word
from redactor.pdf.twocolumn_patterns import (
    KO_PAIR_STOP,
    KO_PLACE,
    KO_SCHOOL,
    LATIN_STOP,
    SCHOOL_EN_RE,
    STATE_HANGUL_PREFIX,
    binding_surfaces,
    collect_defined_term_bindings,
    hangul_core,
    hangul_matches_latin,
    latin_seed_tokens,
    money_status_key,
    parse_money_amount,
    state_prefixes_in,
)
from redactor.pdf.locate import locate

# Two Column cells wrap EN/KO at different heights; ~2 line heights keeps
# opposite entities in band while sounds-alike matching blocks whole-cell grabs.
_Y_PAD_PT = 16.0
_CONTEXT_Y_PAD_PT = 18.0
_MIN_SIDE_WORDS = 8
_MIN_SIDE_FRACTION = 0.18
_MAX_SEED_CHARS = 48
_MAX_PARTNER_CHARS = 40
_SKIP_OPPOSITE = frozenset(".,;:!?\"'“”‘’()[]{}<>/\\|-+*=·•…—–")
_LATIN_STOP = LATIN_STOP
_STATE_HANGUL_PREFIX = STATE_HANGUL_PREFIX
_KO_PAIR_STOP = KO_PAIR_STOP
_KO_PLACE = KO_PLACE
_KO_SCHOOL = KO_SCHOOL

# Only pair categories where the opposite line is likely the same entity/value.
_PAIR_CATEGORIES = frozenset(
    {
        Category.PERSON,
        Category.ORG,
        Category.ADDRESS,
        Category.EMAIL,
        Category.PHONE,
        Category.SSN,
        Category.GOV_ID,
        Category.BANK,
        Category.CREDIT_CARD,
        Category.ID,
        Category.DATE,
        Category.DATE_OPERATIVE,
        Category.AMOUNT,
        Category.JURISDICTION,
    }
)

_MONTH_EN = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_EN_DATE_RE = re.compile(
    r"(?i)\b("
    r"(?P<m1>january|february|march|april|may|june|july|august|september|"
    r"october|november|december)\s+(?P<d1>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y1>\d{4})"
    r"|"
    r"(?P<m2>january|february|march|april|may|june|july|august|september|"
    r"october|november|december)\s+(?P<y2>\d{4})"
    r"|"
    r"(?P<y3>\d{4})\s*[-–—]\s*(?P<y4>\d{4})"
    r"|"
    r"(?P<y5>\d{4})-(?P<m5>\d{1,2})-(?P<d5>\d{1,2})"
    r")\b"
)
_KO_DATE_RE = re.compile(
    r"(?P<y>\d{4})\s*년(?:\s*(?P<m>\d{1,2})\s*월(?:\s*(?P<d>\d{1,2})\s*일)?)?"
)

_BOILERPLATE = re.compile(
    r"(?i)\b(whereas|hereinafter|pursuant|licensee|agreement|hereby|"
    r"라이선스|계약|이하|당사자|조항|규정)\b"
)


def page_is_two_column(doc: PdfDocument, page: int) -> bool:
    """True when both halves of the page carry a meaningful share of words."""
    if page < 0 or page >= len(doc.doc):
        return False
    mid = doc.doc[page].rect.width / 2.0
    left = right = 0
    for w in doc.words:
        if w.page != page:
            continue
        cx = (w.rect[0] + w.rect[2]) / 2.0
        if cx < mid:
            left += 1
        else:
            right += 1
    total = left + right
    if total < _MIN_SIDE_WORDS * 2:
        return False
    return (
        left >= _MIN_SIDE_WORDS
        and right >= _MIN_SIDE_WORDS
        and left / total >= _MIN_SIDE_FRACTION
        and right / total >= _MIN_SIDE_FRACTION
    )


def _seed_is_left(box: RedactionBox, mid: float) -> bool:
    return (box.x0 + box.x1) / 2.0 < mid


def _y_overlap(a0: float, a1: float, b0: float, b1: float) -> bool:
    return not (a1 < b0 or b1 < a0)


def opposite_column_words(doc: PdfDocument, box: RedactionBox) -> list[Word]:
    """Opposite-column words with tight vertical overlap (no cell-wide expand)."""
    if box.page < 0 or box.page >= len(doc.doc):
        return []
    if not page_is_two_column(doc, box.page):
        return []
    mid = doc.doc[box.page].rect.width / 2.0
    seed_left = _seed_is_left(box, mid)
    y0 = box.y0 - _Y_PAD_PT
    y1 = box.y1 + _Y_PAD_PT
    out: list[Word] = []
    for w in doc.words:
        if w.page != box.page:
            continue
        w_left = (w.rect[0] + w.rect[2]) / 2.0 < mid
        if w_left == seed_left:
            continue
        if _y_overlap(y0, y1, w.rect[1], w.rect[3]):
            out.append(w)
    return out


def _meaningful(text: str) -> bool:
    stripped = "".join(ch for ch in text if not ch.isspace())
    if len(stripped) < 2:
        return False
    return any(ch not in _SKIP_OPPOSITE for ch in stripped)


def _covered(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(s <= start and e >= end for s, e in spans)


def _surface_key(text: str) -> str:
    return " ".join(text.split()).casefold()


def _seed_eligible(span: TextSpan) -> bool:
    if span.category not in _PAIR_CATEGORIES:
        return False
    # Review-tier seeds still pair so EN/KO show the same pending box; they
    # are not auto-accepted unless same-text sync promotes them.
    if span.sensitivity is Sensitivity.LOW:
        return False
    text = " ".join(span.text.split())
    if not text or len(text) > _MAX_SEED_CHARS:
        return False
    # Already a prose clause — pairing would mirror a paragraph.
    if _BOILERPLATE.search(text) and len(text) > 24:
        return False
    return True


def _looks_like_entity(text: str) -> bool:
    """Reject sentence fragments mirrored from Two Column table lines."""
    compact = " ".join(text.split())
    if re.search(r"[가-힣]{2,}", compact):
        # Hangul partner: short noun phrases only — not finished clauses.
        if re.search(
            r"(다|요)\.?$|에게|하고자|위하여|또는|및\s|위원회|프로그램|에는|[)”\"]",
            compact,
        ):
            return False
        return compact.count(" ") <= 3 and len(compact) <= _MAX_PARTNER_CHARS
    tokens = re.findall(r"[A-Za-z0-9'&.-]+", compact)
    if not tokens:
        return False
    lower_noise = sum(1 for tok in tokens if tok.casefold() in _LATIN_STOP)
    content = [tok for tok in tokens if tok.casefold() not in _LATIN_STOP]
    if not content:
        return False
    # Prefer Title/ALL-CAPS content tokens; reject lowercase-heavy prose.
    strong = sum(1 for tok in content if tok[:1].isupper() or any(ch.isdigit() for ch in tok))
    return lower_noise <= 1 and strong >= max(1, (len(content) + 1) // 2)


def _partner_eligible(seed: TextSpan, text: str) -> bool:
    compact = " ".join(text.split())
    if not _meaningful(compact):
        return False
    if len(compact) > _MAX_PARTNER_CHARS:
        return False
    if len(compact) > max(len(" ".join(seed.text.split())) * 3 + 8, 24):
        return False
    if _BOILERPLATE.search(compact) and len(compact) > 20:
        return False
    if seed.category in (Category.DATE, Category.DATE_OPERATIVE):
        return bool(re.search(r"\d", compact)) and len(compact) <= 28
    if seed.category is Category.AMOUNT:
        return bool(re.search(r"[\d$€£¥원]", compact)) and len(compact) <= 28
    return _looks_like_entity(compact)


def _date_parts(text: str) -> list[tuple[int | None, int | None, int | None]]:
    """Calendar keys for EN/KO date surfaces (year required)."""
    compact = " ".join(text.split())
    out: list[tuple[int | None, int | None, int | None]] = []
    for m in _EN_DATE_RE.finditer(compact):
        if m.group("y3") and m.group("y4"):
            out.append((int(m.group("y3")), None, None))
            out.append((int(m.group("y4")), None, None))
        elif m.group("y1"):
            out.append(
                (
                    int(m.group("y1")),
                    _MONTH_EN[m.group("m1").casefold()],
                    int(m.group("d1")),
                )
            )
        elif m.group("y2"):
            out.append((int(m.group("y2")), _MONTH_EN[m.group("m2").casefold()], None))
        elif m.group("y5"):
            out.append((int(m.group("y5")), int(m.group("m5")), int(m.group("d5"))))
    for m in _KO_DATE_RE.finditer(compact):
        out.append(
            (
                int(m.group("y")),
                int(m.group("m")) if m.group("m") else None,
                int(m.group("d")) if m.group("d") else None,
            )
        )
    return out


def _date_keys_compatible(
    a: tuple[int | None, int | None, int | None],
    b: tuple[int | None, int | None, int | None],
) -> bool:
    if a[0] is None or b[0] is None or a[0] != b[0]:
        return False
    if a[1] is not None and b[1] is not None and a[1] != b[1]:
        return False
    if a[2] is not None and b[2] is not None and a[2] != b[2]:
        return False
    # Year-only range tokens (2010 / 2015) must not absorb every date in 2010.
    if a[1] is None and a[2] is None and (b[1] is not None or b[2] is not None):
        return False
    if b[1] is None and b[2] is None and (a[1] is not None or a[2] is not None):
        return False
    return True


def _date_status_keys(text: str) -> set[str]:
    keys: set[str] = set()
    for y, m, d in _date_parts(text):
        if y is None:
            continue
        if m is None:
            keys.add(f"y:{y}")
        elif d is None:
            keys.add(f"ym:{y}-{m:02d}")
        else:
            keys.add(f"ymd:{y}-{m:02d}-{d:02d}")
            keys.add(f"ym:{y}-{m:02d}")
    return keys


def sync_same_text_status(proposals: list[Proposal]) -> list[Proposal]:
    """EN/KO copies of the same surface, calendar date, or money value share one decision.

    Fixes Two Column cases like ``2010-2015`` accepted as ``date`` on the left
    while still pending as ``date_operative`` on the right, English
    ``December 1, 2022`` left pending while ``2022년 12월 1일`` is already accepted,
    and ``$78.31`` accepted while ``78.31달러`` is still pending.
    """
    accepted: set[str] = set()
    rejected: set[str] = set()
    accepted_dates: set[str] = set()
    rejected_dates: set[str] = set()
    accepted_money: set[str] = set()
    rejected_money: set[str] = set()
    for p in proposals:
        if p.span is None:
            continue
        key = _surface_key(p.span.text)
        date_keys = _date_status_keys(p.span.text) if p.span.category in (
            Category.DATE,
            Category.DATE_OPERATIVE,
        ) else set()
        money_key = (
            money_status_key(p.span.text)
            if p.span.category is Category.AMOUNT
            else None
        )
        if p.status is ProposalStatus.ACCEPTED:
            accepted.add(key)
            accepted_dates |= date_keys
            if money_key:
                accepted_money.add(money_key)
        elif p.status is ProposalStatus.REJECTED:
            rejected.add(key)
            rejected_dates |= date_keys
            if money_key:
                rejected_money.add(money_key)
    if (
        not accepted
        and not rejected
        and not accepted_dates
        and not rejected_dates
        and not accepted_money
        and not rejected_money
    ):
        return proposals
    out: list[Proposal] = []
    for p in proposals:
        if p.span is None or p.status is not ProposalStatus.PROPOSED:
            out.append(p)
            continue
        key = _surface_key(p.span.text)
        date_keys = _date_status_keys(p.span.text) if p.span.category in (
            Category.DATE,
            Category.DATE_OPERATIVE,
        ) else set()
        money_key = (
            money_status_key(p.span.text)
            if p.span.category is Category.AMOUNT
            else None
        )
        if key in accepted or (date_keys & accepted_dates) or (
            money_key is not None and money_key in accepted_money
        ):
            out.append(p.model_copy(update={"status": ProposalStatus.ACCEPTED}))
        elif key in rejected or (date_keys & rejected_dates) or (
            money_key is not None and money_key in rejected_money
        ):
            out.append(p.model_copy(update={"status": ProposalStatus.REJECTED}))
        else:
            out.append(p)
    return out


def _latin_seed_tokens(text: str) -> list[str]:
    return latin_seed_tokens(text)


def _alike(hangul: str, latin: str, *, min_ratio: float = 0.70) -> bool:
    return hangul_matches_latin(hangul, latin, min_ratio=min_ratio)


def _hangul_core(token: str) -> str:
    return hangul_core(token)


def _same_column_latin(doc: PdfDocument, box: RedactionBox) -> list[str]:
    """Latin tokens from nearby same-column words (next-line 'Maryland', etc.)."""
    if box.page < 0 or box.page >= len(doc.doc):
        return []
    mid = doc.doc[box.page].rect.width / 2.0
    seed_left = _seed_is_left(box, mid)
    y0 = box.y0 - _CONTEXT_Y_PAD_PT
    y1 = box.y1 + _CONTEXT_Y_PAD_PT
    seen: set[str] = set()
    out: list[str] = []
    for w in doc.words:
        if w.page != box.page:
            continue
        w_left = (w.rect[0] + w.rect[2]) / 2.0 < mid
        if w_left != seed_left:
            continue
        if not _y_overlap(y0, y1, w.rect[1], w.rect[3]):
            continue
        for tok in _latin_seed_tokens(doc.text[w.start : w.end]):
            key = tok.casefold()
            if key not in seen:
                seen.add(key)
                out.append(tok)
    return out


def _digit_partner_ranges(
    doc: PdfDocument, words: list[Word], seed: TextSpan
) -> list[tuple[int, int]]:
    """Pair shared street numbers / ZIPs that Two Column leaves in Latin on both sides."""
    needles = [n for n in re.findall(r"\d{3,}", seed.text) if len(n) >= 3]
    if not words or not needles:
        return []
    out: list[tuple[int, int]] = []
    for needle in needles:
        out.extend(_exact_surface_ranges(doc, words, needle))
    return out


def _pagewide_state_ranges(
    doc: PdfDocument,
    seed: TextSpan,
    *,
    pages: set[int],
) -> list[tuple[int, int]]:
    """Catch Two Column state-name Hangul when vertical alignment drifts.

    Uses known Hangul prefixes from the Two Column pattern harness
    (Maryland→메릴랜드), not fuzzy consonant matching.
    """
    prefixes = state_prefixes_in(seed.text)
    if not prefixes:
        return []
    out: list[tuple[int, int]] = []
    for w in doc.words:
        if w.page not in pages:
            continue
        hangul = _hangul_core(doc.text[w.start : w.end])
        if len(hangul) < 2 or hangul in _KO_PAIR_STOP:
            continue
        if not any(hangul.startswith(prefix) for prefix in prefixes):
            continue
        idx = doc.text.find(hangul, w.start, w.end + 1)
        if idx >= 0:
            out.append((idx, idx + len(hangul)))
        else:
            out.append((w.start, w.end))
    return out


def _band_items(doc: PdfDocument, words: list[Word]) -> list[tuple[Word, str]]:
    return [
        (w, re.sub(r"^[^\w가-힣]+|[^\w가-힣]+$", "", doc.text[w.start:w.end]))
        for w in sorted(words, key=lambda w: w.start)
    ]


def _exact_surface_ranges(
    doc: PdfDocument, words: list[Word], needle: str
) -> list[tuple[int, int]]:
    """Match needle inside opposite words, allowing PDF newlines as spaces."""
    if not words or not needle:
        return []
    items = _band_items(doc, words)
    tokens = [t for _w, t in items if t]
    if not tokens:
        return []
    needle_toks = [t for t in re.findall(r"[A-Za-z0-9가-힣]+", needle)]
    if not needle_toks:
        return []
    needle_fold = [t.casefold() for t in needle_toks]
    out: list[tuple[int, int]] = []
    n = len(needle_fold)
    for i in range(len(items) - n + 1):
        window = [re.sub(r"[^A-Za-z0-9가-힣]", "", items[i + j][1]).casefold() for j in range(n)]
        if window == needle_fold:
            start = items[i][0].start
            end = items[i + n - 1][0].end
            out.append((start, end))
    # Contiguous substring fallback when the band is a single text run.
    band_start, band_end = items[0][0].start, items[-1][0].end
    pattern = re.compile(
        r"\s+".join(re.escape(t) for t in needle_toks),
        re.IGNORECASE,
    )
    for m in pattern.finditer(doc.text, band_start, band_end):
        span = (m.start(), m.end())
        if span not in out:
            out.append(span)
    return out


def _date_partner_ranges(
    doc: PdfDocument, words: list[Word], seed: TextSpan
) -> list[tuple[int, int]]:
    exact = _exact_surface_ranges(doc, words, " ".join(seed.text.split()))
    seed_parts = _date_parts(seed.text)
    if not words or not seed_parts:
        return exact
    items = _band_items(doc, words)
    band_start = items[0][0].start
    band_end = items[-1][0].end
    band = doc.text[band_start:band_end]
    out = list(exact)
    seen = set(exact)

    def _add(abs_start: int, abs_end: int) -> None:
        key = (abs_start, abs_end)
        if key in seen or abs_end <= abs_start:
            return
        if not _partner_eligible(seed, doc.text[abs_start:abs_end]):
            return
        seen.add(key)
        out.append(key)

    for m in _KO_DATE_RE.finditer(band):
        parts = (
            int(m.group("y")),
            int(m.group("m")) if m.group("m") else None,
            int(m.group("d")) if m.group("d") else None,
        )
        if any(_date_keys_compatible(parts, sp) for sp in seed_parts):
            _add(band_start + m.start(), band_start + m.end())
    for m in _EN_DATE_RE.finditer(band):
        for sp in _date_parts(m.group(0)):
            if any(_date_keys_compatible(sp, seed_sp) for seed_sp in seed_parts):
                _add(band_start + m.start(), band_start + m.end())
                break
    return out


def _amount_partner_ranges(
    doc: PdfDocument, words: list[Word], seed: TextSpan
) -> list[tuple[int, int]]:
    """Pair opposite-band money by canonical value ($78.31 ↔ 78.31달러)."""
    exact = _exact_surface_ranges(doc, words, " ".join(seed.text.split()))
    seed_money = parse_money_amount(seed.text)
    if not words or seed_money is None:
        return exact
    seed_key = money_status_key(seed.text)
    items = _band_items(doc, words)
    band_start = items[0][0].start
    band_end = items[-1][0].end
    band = doc.text[band_start:band_end]
    out = list(exact)
    seen = set(exact)
    # Slide a window over digit-bearing chunks in the band.
    for m in re.finditer(
        r"[\d$€£¥₩][\d,]*(?:\.\d+)?(?:\s*(?:USD|KRW|원|달러|불|euros?|dollars?))?"
        r"|\d+(?:\.\d+)?\s*[억만천](?:\s*\d+(?:\.\d+)?\s*[억만천])*(?:\s*원)?",
        band,
        flags=re.IGNORECASE,
    ):
        chunk = band[m.start() : m.end()]
        if money_status_key(chunk) != seed_key:
            continue
        abs_start, abs_end = band_start + m.start(), band_start + m.end()
        if (abs_start, abs_end) in seen:
            continue
        if not _partner_eligible(seed, doc.text[abs_start:abs_end]):
            continue
        seen.add((abs_start, abs_end))
        out.append((abs_start, abs_end))
    return out


def _cross_script_phrase_ranges(
    doc: PdfDocument,
    words: list[Word],
    seed: TextSpan,
    *,
    extra_latin: list[str] | None = None,
) -> list[tuple[int, int]]:
    """Inside an opposite band, pick short phrases that sound like the seed."""
    if not words:
        return []
    if seed.category in (Category.DATE, Category.DATE_OPERATIVE):
        return _date_partner_ranges(doc, words, seed)
    if seed.category is Category.AMOUNT:
        return _amount_partner_ranges(doc, words, seed)
    # Contact identifiers: exact surface / digits only — never Hangul prose.
    if seed.category in (
        Category.PHONE,
        Category.EMAIL,
        Category.SSN,
        Category.GOV_ID,
        Category.BANK,
        Category.CREDIT_CARD,
    ):
        return _exact_surface_ranges(doc, words, " ".join(seed.text.split()))

    items = _band_items(doc, words)
    latin = _latin_seed_tokens(seed.text)
    for tok in extra_latin or []:
        if tok.casefold() not in {t.casefold() for t in latin}:
            latin.append(tok)
    hangul_seed = [h for h in re.findall(r"[가-힣]{2,}", seed.text) if h not in _KO_PAIR_STOP]
    # Prefer longer Latin tokens — short ones false-friend Hangul (Kids≈카운티).
    latin_for_match = [tok for tok in latin if len(tok) >= 5] or latin
    # county/city are in _LATIN_STOP; read them from the seed span only — not
    # nearby-line context (Maryland next to County must not absorb 카운티).
    seed_has_place = bool(re.search(r"(?i)\b(county|city|town|township)\b", seed.text))
    seed_has_school = bool(SCHOOL_EN_RE.search(seed.text))
    hit_idx: set[int] = set()

    for i, (_w, token) in enumerate(items):
        hangul = _hangul_core(token)
        latin_tok = re.sub(r"[^A-Za-z]", "", token)
        if hangul and latin and hangul not in _KO_PAIR_STOP:
            if hangul in _KO_PLACE:
                if seed_has_place:
                    hit_idx.add(i)
            elif hangul in _KO_SCHOOL:
                if seed_has_school:
                    hit_idx.add(i)
            elif any(_alike(hangul, tok) for tok in latin_for_match):
                hit_idx.add(i)
        if (
            latin_tok
            and hangul_seed
            and any(_alike(h, latin_tok) for h in hangul_seed)
        ):
            hit_idx.add(i)

    if not hit_idx:
        return []

    def _hangul_ok(token: str, *, neighbor: bool) -> bool:
        # Refuse Two Column quote/paren glue ("카운티”)와").
        if re.search(r"[”\"')]|와$|는$", token or ""):
            hangul = _hangul_core(token)
            if hangul in _KO_PLACE or hangul in _KO_PAIR_STOP:
                return False
        hangul = _hangul_core(token)
        if len(hangul) < 2 or hangul in _KO_PAIR_STOP:
            return False
        if hangul in _KO_PLACE:
            return seed_has_place
        if hangul in _KO_SCHOOL:
            return seed_has_school
        if any(_alike(hangul, tok) for tok in latin_for_match):
            return True
        # Short proper-name neighbor (키즈↔Kids, 우즈↔Woods) beside a strong hit.
        return neighbor and 2 <= len(hangul) <= 3

    def _latin_ok(token: str) -> bool:
        latin_tok = re.sub(r"[^A-Za-z]", "", token or "")
        if len(latin_tok) < 3:
            return False
        return any(_alike(h, latin_tok) for h in hangul_seed)

    ranges: list[tuple[int, int]] = []
    used: set[int] = set()
    for i in sorted(hit_idx):
        if i in used:
            continue
        lo = hi = i
        seed_is_latin_side = bool(latin) and not hangul_seed

        def _place_count(a: int, b: int) -> int:
            return sum(
                1
                for j in range(a, b + 1)
                if _hangul_core(items[j][1]) in _KO_PLACE
            )

        if seed_is_latin_side:
            while lo - 1 >= 0 and _hangul_ok(items[lo - 1][1], neighbor=True):
                nxt = _hangul_core(items[lo - 1][1])
                if nxt in _KO_PLACE and _place_count(lo, hi) >= 1:
                    break
                lo -= 1
                if hi - lo + 1 >= 4:
                    break
            while hi + 1 < len(items) and _hangul_ok(items[hi + 1][1], neighbor=True):
                nxt = _hangul_core(items[hi + 1][1])
                if nxt in _KO_PLACE and _place_count(lo, hi) >= 1:
                    break
                hi += 1
                if hi - lo + 1 >= 4:
                    break
        else:
            while lo - 1 >= 0 and _latin_ok(items[lo - 1][1]):
                lo -= 1
                if hi - lo + 1 >= 5:
                    break
            while hi + 1 < len(items) and _latin_ok(items[hi + 1][1]):
                hi += 1
                if hi - lo + 1 >= 5:
                    break
        start = items[lo][0].start
        end = items[hi][0].end
        # Trim trailing Two Column punctuation glued onto the last word.
        while end > start and doc.text[end - 1] in _SKIP_OPPOSITE:
            end -= 1
        # Prefer the Hangul core of the first/last tokens (drop quotes/particles).
        first_core = _hangul_core(items[lo][1])
        last_core = _hangul_core(items[hi][1])
        if first_core:
            idx = doc.text.find(
                first_core, items[lo][0].start, items[lo][0].end + 1
            )
            if idx >= 0:
                start = idx
        if last_core:
            idx = doc.text.find(
                last_core, items[hi][0].start, items[hi][0].end + 1
            )
            if idx >= 0:
                end = idx + len(last_core)
        text = doc.text[start:end]
        if not _partner_eligible(seed, text):
            start = items[i][0].start
            end = items[i][0].end
            while end > start and doc.text[end - 1] in _SKIP_OPPOSITE:
                end -= 1
            core = _hangul_core(items[i][1])
            if core:
                idx = doc.text.find(core, start, end + 8)
                if idx >= 0:
                    start, end = idx, idx + len(core)
            text = doc.text[start:end]
            if not _partner_eligible(seed, text):
                continue
        ranges.append((start, end))
        used.update(range(lo, hi + 1))
    return ranges


def _promote_overlapping(
    proposals: list[Proposal],
    start: int,
    end: int,
    status: ProposalStatus,
) -> list[Proposal]:
    """Align status of an existing opposite hit that already covers the partner."""
    if status not in (ProposalStatus.ACCEPTED, ProposalStatus.REJECTED):
        return proposals
    out: list[Proposal] = []
    for p in proposals:
        if (
            p.span is not None
            and p.status is ProposalStatus.PROPOSED
            and p.span.start <= start
            and p.span.end >= end
        ):
            out.append(p.model_copy(update={"status": status}))
        else:
            out.append(p)
    return out


def _seed_triggers_binding(seed: Proposal, en_alias: str, ko_alias: str) -> bool:
    """Accepted party/org seed that owns this defined-term binding."""
    if seed.span is None or seed.status is not ProposalStatus.ACCEPTED:
        return False
    if seed.span.category not in (
        Category.PERSON,
        Category.ORG,
        Category.ADDRESS,
        Category.JURISDICTION,
    ):
        return False
    surface = " ".join(seed.span.text.split())
    en_key = en_alias.casefold()
    if surface.casefold() == en_key or en_key in surface.casefold():
        return True
    if hangul_core(surface) == hangul_core(ko_alias):
        return True
    # Referent like "MONTGOMERY COUNTY" owns alias "County".
    if en_key in {"county", "board", "company", "licensee", "licensor"}:
        if hangul_matches_latin(ko_alias, seed.span.text) or any(
            hangul_matches_latin(ko_alias, tok)
            for tok in re.findall(r"[A-Za-z]+", seed.span.text)
        ):
            return True
        if re.search(rf"(?i)\b{re.escape(en_alias)}\b", seed.span.text):
            return True
    return False


def _defined_term_alias_ranges(
    doc: PdfDocument, alias: str, *, pages: set[int]
) -> list[tuple[int, int]]:
    """Document occurrences of a defined-term alias (quoted or bare token)."""
    if not alias:
        return []
    ranges: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    alias_fold = alias.casefold()
    alias_core = hangul_core(alias)

    # Quoted forms: "County" / "카운티" (include the quotes in the span).
    for m in re.finditer(
        rf'["“”\']\s*{re.escape(alias)}\s*["“”\']',
        doc.text,
        flags=re.IGNORECASE,
    ):
        key = (m.start(), m.end())
        if key not in seen:
            seen.add(key)
            ranges.append(key)

    if re.search(r"[A-Za-z]", alias):
        for m in re.finditer(rf"(?i)\b{re.escape(alias)}\b", doc.text):
            key = (m.start(), m.end())
            if key not in seen:
                seen.add(key)
                ranges.append(key)
    elif alias_core:
        for w in doc.words:
            if w.page not in pages:
                continue
            if hangul_core(doc.text[w.start : w.end]) != alias_core:
                continue
            key = (w.start, w.end)
            if key not in seen:
                seen.add(key)
                ranges.append(key)
    # Drop the Latin scan's casefold unused warning path.
    _ = alias_fold
    return ranges


def _append_partner(
    *,
    doc: PdfDocument,
    seed: Proposal,
    start: int,
    end: int,
    covered: list[tuple[int, int]],
    seen_ranges: set[tuple[int, int]],
    working: list[Proposal],
    extras: list[Proposal],
    require_entity_shape: bool = True,
) -> tuple[list[Proposal], list[Proposal]]:
    if (start, end) in seen_ranges:
        return working, extras
    text = doc.text[start:end]
    if seed.span is None:
        return working, extras
    # A "partner" inside the seed's own text ("152," at the end of "…테헤란로
    # 152") is the seed again, not a second mention.
    if start < seed.span.end and seed.span.start < end:
        return working, extras
    # A common word ("에서", "개요") is never a person or company partner. A
    # company is never one or two characters either; a person can be ("김구").
    if seed.span.category in (Category.PERSON, Category.ORG):
        from redactor.detection.korean import _KOREAN_PERSON_COMMON_WORDS

        compact = "".join(text.split())
        if compact in _KOREAN_PERSON_COMMON_WORDS or (
                seed.span.category is Category.ORG and len(compact) <= 2):
            return working, extras
    if require_entity_shape:
        if not _partner_eligible(seed.span, text):
            return working, extras
    else:
        # Defined-term short aliases ("County", 카운티) are stop-listed as
        # prose tokens — still redact them when the binding says so.
        compact = " ".join(text.split())
        if not _meaningful(compact) or len(compact) > _MAX_PARTNER_CHARS:
            return working, extras
    if _covered(covered, start, end) or _covered(list(seen_ranges), start, end):
        working = _promote_overlapping(working, start, end, seed.status)
        seen_ranges.add((start, end))
        return working, extras
    boxes = locate(doc, start, end)
    if not boxes:
        return working, extras
    seen_ranges.add((start, end))
    covered.append((start, end))
    extras.append(
        Proposal(
            id=uuid.uuid4().hex[:10],
            span=TextSpan(
                start=start,
                end=end,
                text=text,
                category=seed.span.category,
                confidence=min(0.8, seed.span.confidence),
                sources=[Source.PROPAGATION],
                sensitivity=seed.span.sensitivity,
                subtype=seed.span.subtype,
                entity_key=seed.span.entity_key,
            ),
            boxes=boxes,
            status=seed.status,
            replacement=seed.replacement,
        )
    )
    return working, extras


def _propagate_defined_terms(
    doc: PdfDocument,
    working: list[Proposal],
    extras: list[Proposal],
    covered: list[tuple[int, int]],
    seen_ranges: set[tuple[int, int]],
    two_col_pages: set[int],
) -> tuple[list[Proposal], list[Proposal]]:
    """When a party is accepted, redact its Two Column defined-term short names.

    Example: MONTGOMERY COUNTY accepted → also redact later ``"County"`` /
    ``"카운티"`` / bare ``카운티`` tokens bound by ``(the "County")`` /
    ``(이하 "카운티")``.
    """
    bindings = collect_defined_term_bindings(doc.text)
    if not bindings:
        return working, extras
    for binding in bindings:
        triggers = [
            p
            for p in working + extras
            if _seed_triggers_binding(p, binding.en_alias, binding.ko_alias)
        ]
        if not triggers:
            continue
        seed = triggers[0]
        for surface in binding_surfaces(binding):
            for start, end in _defined_term_alias_ranges(
                doc, surface, pages=two_col_pages
            ):
                working, extras = _append_partner(
                    doc=doc,
                    seed=seed,
                    start=start,
                    end=end,
                    covered=covered,
                    seen_ranges=seen_ranges,
                    working=working,
                    extras=extras,
                    require_entity_shape=False,
                )
    return working, extras


def pair_twocolumn_proposals(doc: PdfDocument, proposals: list[Proposal]) -> list[Proposal]:
    """Add conservative opposite-column entity partners on two-column pages."""
    two_col_pages = {
        page for page in range(len(doc.doc)) if page_is_two_column(doc, page)
    }
    if not two_col_pages:
        return proposals

    covered = [
        (p.span.start, p.span.end) for p in proposals if p.span is not None
    ]
    extras: list[Proposal] = []
    seen_ranges: set[tuple[int, int]] = set()
    working = list(proposals)

    for seed in list(working):
        if seed.span is None or seed.status is ProposalStatus.REJECTED:
            continue
        if not _seed_eligible(seed.span):
            continue
        # Re-read status from working — may have been promoted earlier in the loop.
        seed = next((p for p in working if p.id == seed.id), seed)
        for box in seed.boxes:
            if box.page not in two_col_pages:
                continue
            opp = opposite_column_words(doc, box)
            extra_latin = _same_column_latin(doc, box)
            candidates = _cross_script_phrase_ranges(
                doc, opp, seed.span, extra_latin=extra_latin
            )
            # Same-script short exact surface still pairs (e.g. shared "2010-2015").
            if not candidates:
                candidates = _exact_surface_ranges(
                    doc, opp, " ".join(seed.span.text.split())
                )
            if seed.span.category is Category.ADDRESS:
                for rng in _digit_partner_ranges(doc, opp, seed.span):
                    if rng not in candidates:
                        candidates.append(rng)
            # State names: Two Column often shifts the KO line vertically.
            if seed.span.category is Category.JURISDICTION or state_prefixes_in(
                seed.span.text
            ):
                for rng in _pagewide_state_ranges(
                    doc, seed.span, pages=two_col_pages
                ):
                    if rng not in candidates:
                        candidates.append(rng)
            for start, end in candidates:
                working, extras = _append_partner(
                    doc=doc,
                    seed=seed,
                    start=start,
                    end=end,
                    covered=covered,
                    seen_ranges=seen_ranges,
                    working=working,
                    extras=extras,
                )
    working, extras = _propagate_defined_terms(
        doc, working, extras, covered, seen_ranges, two_col_pages
    )
    return working + extras
