"""Hybrid detection engine: run layers, merge spans, propagate entities.

Merge policy: union all layers; a span fully contained in another is absorbed
(sources merged, max confidence). Partially overlapping spans are both kept —
redaction covers their union, and dropping either could under-cover.

Entity propagation is the recall multiplier: once any layer confirms a
person/org surface form anywhere, every other occurrence of that name in the
document becomes a proposal too — including ALL-CAPS signature blocks and,
for persons, standalone surnames. Matching uses the same case-insensitive,
Unicode-folded term matcher as watchlist/search, because export verification
case-folds accepted surfaces.
"""

from __future__ import annotations

import bisect
from copy import deepcopy
import logging
import re

from redactor.detection.first_names import first_names
from redactor.detection.wrapped_lines import across_line_breaks
from redactor.detection.base import Detector
from redactor.detection.patterns import (
    _GIVEN_NAMES,
    _NAME_STOPWORDS,
    _ORG_BLANK_LINE_RE,
    _is_det_alias,
    _org_stem_is_distinctive,
    _PARTY_FIELD_ORG_RE,
    _end_name_at_line,
    _shrink_org,
    _shrink_person,
    _trailing_org_name,
)
from redactor.detection.sensitivity import assign_sensitivity
from redactor.detection.structure import (
    _ORG_SUFFIX_RE,
    _suffix_only_party,
    collect_defined_term_labels,
)
from redactor.models import Category, Source, TextSpan

# Last tokens of a place or a clause, not a person. "Montgomery" stays a
# given name so a real Montgomery still propagates; "Montgomery County"
# must not copy bare "County".
_GEO_CLAUSE_TOKENS = frozenset({"county", "code", "department"})

_CATEGORY_PRIORITY = [
    Category.EMAIL,
    # Checksummed/labeled identifiers above PHONE: the broad phone rule
    # co-fires on SSN/card/routing/account digit runs and must lose
    # equal-length merges to them.
    Category.SSN,
    Category.CREDIT_CARD,
    Category.BANK,
    Category.CRYPTO,
    Category.IP,
    Category.URL,
    Category.ID,
    Category.GOV_ID,
    Category.PHONE,
    Category.AMOUNT,
    Category.DATE,
    Category.DATE_OPERATIVE,
    # JURISDICTION above PERSON/ORG: a structure jurisdiction hit ("courts of
    # Tokyo District Court") beats NER's org label for the same span.
    Category.JURISDICTION,
    Category.PERSON,
    Category.ORG,
    Category.ADDRESS,
    Category.OTHER,
]


_BARE_LEGAL_FORM = re.compile(
    r"(?:주식회사|유한회사|합자회사|합명회사|유한책임회사|\(주\)|㈜|\(유\)|"
    r"(?i:inc|llc|ltd|corp|co|plc|gmbh|ag|l\.l\.c)\.?(?:,?\s*(?i:ltd)\.?)?)"
)

_KOREAN_SENTENCE = re.compile(
    r"(?:습니다|합니다|됩니다|입니다|하세요|해요|네요|까요|되면|하면|셔야|주세요|드릴게요|겠습)(?:[ .!?]|$)|^(?:성함|연락처|이름|번호|주소|계정|서류|자료)(?:이랑|하고|랑|좀)(?:[ ]|$)")

# Marked alone, these point to no particular organisation.
_ANY_COMPANY_HAS_ONE = re.compile(
    r"(?:우리|저희|다른|같은|어느|무슨|대학|종합|일반|전문|개인|대형|동네|인근|근처|해당|여자|남자|공립|사립|국립|요양|동물|타|본)?[ ]?(?:병원|의원|약국|학원|초등학교|중학교|고등학교|대학교|여자중학교|여자고등학교|유치원|어린이집)|"
    r"법무법인|종합병원|(?:행정복지|주민|고객|고객지원|건강검진|교육|콜)센터|[A-Z]업체|"
    r"CCTV|PPE|UTR|MRN|SNILS|TODO|NOK|CVC|CVV|PIN|SMS|TBD|TBC|EOD|ASAP|MTG|FYI|ETA|IPTV|SNS|ERP|CRM|DTI|LTV|DSR|HRIS|FDS|NHIS|API|VPN|OTP|(?:HRIS|ERP|CRM|사내|인사|전산)[ \t]?시스템"
)


_CELL_LABEL_WORDS = frozenset(
    "name address telephone phone number registration registrationnumber signature page "
    "private office seal by title date purchaser seller lessor lessee borrower lender "
    "guarantor ceo attn contact email fax tel".split()
)


def _is_label_line(line: str) -> bool:
    from redactor.detection.patterns import _NAME_STOPWORDS

    words = [w.strip(":.,()").lower() for w in line.split()]
    words = [w for w in words if w]
    return bool(words) and all(w in _CELL_LABEL_WORDS or w in _NAME_STOPWORDS for w in words)


def _trim_cell_label_lines(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """Word table cells are joined by single line breaks, so a name or company
    reached into the next cell: "Name⏎Hanryu Bank Co., Ltd.", "Sungmin
    Hong⏎Private", "Minsoo⏎Purchaser⏎K Enter Holdings Inc." (the first line
    ends the person listed above). Drop such edge lines; keep wrapped names."""
    people = [s for s in spans if s.category is Category.PERSON]
    out: list[TextSpan] = []
    for s in spans:
        if s.category not in (Category.PERSON, Category.ORG) or "\n" not in s.text:
            out.append(s)
            continue
        start, end = s.start, s.end
        while "\n" in text[start:end]:
            cut = text.index("\n", start)
            first = text[start:cut]
            tail_of_person = any(p is not s and p.start < start < p.end <= cut + 1 for p in people)
            if not (_is_label_line(first) or tail_of_person):
                break
            start = cut + 1
        while "\n" in text[start:end]:
            cut = text.rindex("\n", start, end)
            if not _is_label_line(text[cut + 1:end]):
                break
            end = cut
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if (start, end) == (s.start, s.end):
            out.append(s)
        elif end - start >= 2 and not _is_label_line(text[start:end]):
            update = {"start": start, "end": end, "text": text[start:end]}
            if s.category is Category.ORG and _reads_as_person(text[start:end]):
                update["category"] = Category.PERSON
            out.append(s.model_copy(update=update))
    return out


_KOREAN_ROLE_PREFIXES = ("대표이사", "사내이사", "사외이사", "독립이사", "이사", "감사", "위원장", "위원")


def _trim_leading_korean_role(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """"감사 백창현" -> "백창현": the role word in front is a label, not the name,
    and the bare name is what spreads to the document's other mentions."""
    from redactor.detection.korean import _korean_full_name_shape

    out: list[TextSpan] = []
    for s in spans:
        words = s.text.split()
        if (s.category is Category.PERSON and len(words) == 2 and words[0] in _KOREAN_ROLE_PREFIXES
                and _korean_full_name_shape(words[1])):
            start = s.start + text[s.start:s.end].index(words[1])
            s = s.model_copy(update={"start": start, "end": start + len(words[1]), "text": words[1]})
        out.append(s)
    return out


def _reads_as_person(surface: str) -> bool:
    """"Minho Park" left after trimming "⏎Private": a name, not a company."""
    from redactor.detection.patterns import (
        _GIVEN_NAMES, _KO_ROMAN_SURNAME, _ORG_SUFFIX_WORDS, _korean_two_syllables,
    )

    words = surface.split()
    if len(words) != 2 or not all(re.fullmatch(r"[A-Z][a-z]+", w) for w in words):
        return False
    if words[-1].lower().rstrip(".") in _ORG_SUFFIX_WORDS:
        return False
    surname = re.fullmatch(_KO_ROMAN_SURNAME, words[1]) is not None
    return (surname and _korean_two_syllables(words[0])) or words[0].lower() in _GIVEN_NAMES


def merge_spans(spans: list[TextSpan]) -> list[TextSpan]:
    """Absorb contained spans into their containers; keep partial overlaps.

    Longest-first, then start-ordered kept list with bisect so containment
    checks are O(log n + k) instead of rescanning all kept each time.
    """
    if len(spans) <= 1:
        return list(spans)
    ordered = sorted(
        spans,
        key=lambda s: (-(s.end - s.start), _CATEGORY_PRIORITY.index(s.category), s.start),
    )
    kept: list[TextSpan] = []
    kept_starts: list[int] = []  # parallel to kept, ascending
    for span in ordered:
        # Only intervals that start at or before span.start can contain it.
        hi = bisect.bisect_right(kept_starts, span.start)
        container_i = None
        best_key = None  # prefer longest / same order as longest-first insert
        for i in range(hi):
            k = kept[i]
            if k.end < span.end:
                continue
            key = (
                k.end - k.start,
                -_CATEGORY_PRIORITY.index(k.category),
                -k.start,
            )
            if best_key is None or key > best_key:
                best_key = key
                container_i = i
        if container_i is not None:
            container = kept[container_i]
            if (container.category != span.category
                    and not (span.category is Category.OTHER
                             and _TRUSTED_SOURCES.intersection(span.sources))):
                # Explicit name context beats a conflicting model type, not identifier priorities.
                if (container.start == span.start and container.end == span.end
                        and {container.category, span.category} == {Category.PERSON, Category.ORG}
                        and _TRUSTED_SOURCES.intersection(span.sources)
                        and not _TRUSTED_SOURCES.intersection(container.sources)):
                    kept[container_i] = span
                continue
            merged_sources = list(dict.fromkeys(container.sources + span.sources))
            if merged_sources != container.sources or span.confidence > container.confidence:
                kept[container_i] = container.model_copy(
                    update={
                        "sources": merged_sources,
                        "confidence": max(container.confidence, span.confidence),
                    }
                )
            continue
        insert_at = bisect.bisect_left(kept_starts, span.start)
        kept_starts.insert(insert_at, span.start)
        kept.insert(insert_at, span)
    return kept  # already start-ordered


def _covered(spans: list[TextSpan], start: int, end: int) -> bool:
    return any(s.start <= start and s.end >= end for s in spans)


# What OCR glues onto the end of a short name: "최천및 감사", "최천위원".
_KO_NAME_FOLLOWERS = "및|등|이사|대표|위원|감사|씨|님|께서|에게|으로|은|는|이|가|을|를|의|과|와|도|만"


def spread_spaced_addresses(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """Copies of a found address that differ only in OCR spacing
    ("인 천광 역시 … 아카데미로 79 번길 38" vs "인 천 광역시 … 아카데미 로 79 번길 38")."""
    out: list[TextSpan] = []
    seen: set[str] = set()
    for s in spans:
        if s.category is not Category.ADDRESS:
            continue
        chars = re.sub(r"\s+", "", s.text)
        if len(chars) < 10 or chars in seen:
            continue
        seen.add(chars)
        pattern = r"\s*".join(re.escape(c) for c in chars)
        for m in re.finditer(rf"(?<![\w]){pattern}(?![\d])", text):
            if not _covered(spans, m.start(), m.end()) and not _covered(out, m.start(), m.end()):
                out.append(TextSpan(start=m.start(), end=m.end(), text=m.group(0), category=Category.ADDRESS,
                                    confidence=0.7, sources=[Source.PROPAGATION]))
    return out


def _korean_name_copies(text: str, surface: str) -> list[tuple[int, int]]:
    """Other copies of a confirmed Korean name, spaced or glued by OCR.

    A three-syllable name is distinctive enough to find anywhere, even inside
    a glued run ("당사대표이사백성진은소멸회사"). Two- and four-syllable names
    need a word start and a particle, title or non-Hangul after them.
    """
    if not re.fullmatch(r"[가-힣]{2,4}", surface):
        return []
    body = r"[ \t]?".join(surface)
    if len(surface) != 3:
        body = rf"(?<![가-힣]){body}(?=$|[^가-힣]|{_KO_NAME_FOLLOWERS})"
    whole = re.compile(rf"(?:$|[^가-힣]|{_KO_NAME_FOLLOWERS})")
    # "확인 요청", "일하준 아냐": letters of the words around it, not a spaced name.
    return [(m.start(), m.end()) for m in re.finditer(body, text)
            if not re.search(r"\s", m.group()) or not re.match("[가-힣]", text[m.start() - 1:m.start()]) and whole.match(text, m.end())]


_NUMBERED = frozenset({Category.ID, Category.GOV_ID, Category.BANK, Category.CREDIT_CARD, Category.PHONE})


_BESIDE_A_PERSON = re.compile(
    r"[ \t]?(?:[-–—:,#][ \t]?|[(（][ \t]?)#?(\d{6,12})(?![\d%]|[.,-]\d|[ \t]?(?:원|円|руб|USD|KRW|EUR))")


def numbers_after_people(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """"Chidi Eze - 12078573": a long number written straight after a person is theirs."""
    out: list[TextSpan] = []
    for s in spans:
        m = _BESIDE_A_PERSON.match(text, s.end) if s.category is Category.PERSON else None
        if m and not any(o.start < m.end(1) and m.start(1) < o.end for o in spans):
            out.append(TextSpan(start=m.start(1), end=m.end(1), text=m.group(1), category=Category.ID, confidence=0.8, sources=[Source.STRUCTURE]))
    return out


def repeated_numbers(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """A number found beside its label is the same number where it stands alone or is spaced differently."""
    out: list[TextSpan] = []
    for value, category in {s.text.strip(): s.category for s in spans if s.category in _NUMBERED}.items():
        code = re.search(r"[A-Za-zА-Яа-я가-힣一-龯ぁ-ん0-9][^\n:：#№]*$", value)
        value = code.group() if code else value
        solid = re.sub(r"[ .-]", "", value)
        # "handle: oak.jay50" stands alone further down as well.
        account = re.fullmatch(r"(?=.{6,30}$)(?=.*[a-z])[a-z][a-z_.-]*\d+[a-z0-9_.-]*", value) and re.search(r"[_.-]|\d\d", value)
        if not account and (len(solid) < 6 or sum(c.isdigit() for c in solid) < 4) or len(value) > 40:
            continue
        form = r"[ .-]?".join(map(re.escape, solid)) if solid.isdigit() and len(solid) >= 8 else re.escape(value)
        for m in re.finditer(rf"(?<![\w.-]){form}(?![A-Za-zА-Яа-я0-9]|[-.]\d)", text):
            if not _covered(spans, m.start(), m.end()) and not _covered(out, m.start(), m.end()):
                out.append(TextSpan(start=m.start(), end=m.end(), text=m.group(), category=category, confidence=0.7, sources=[Source.PROPAGATION]))
    return out


def propagate(text: str, spans: list[TextSpan], *, validated_people: set[str] | None = None) -> list[TextSpan]:
    from redactor.detection.korean import is_korean_entity_candidate
    from redactor.detection.precision import looks_distinctive, person_name_in_context
    from redactor.detection.broken import find_every_form

    # Context/deliberate sources are trustworthy even for common-word surfaces
    # (a structure-defined party alias "Acme", a watchlist/search term); a
    # free-text seed must look distinctive to propagate.
    _trusted = {Source.STRUCTURE, Source.WATCHLIST, Source.SEARCH}

    out: list[TextSpan] = []
    surfaces: dict[tuple[str, Category], None] = {}
    for s in spans:
        if s.category not in (Category.PERSON, Category.ORG):
            continue
        trusted = bool(_trusted.intersection(s.sources))
        # A multi-word name from a context rule (a "/s/" signature, a title, a
        # Name: label) is a confirmed person even when every word is ordinary
        # English ("Young Joon Kim"): its other occurrences must be covered too.
        if (s.category is Category.PERSON and Source.REGEX in s.sources
                and len(s.text.split()) >= 2 and "\n" not in s.text):
            trusted = True
        validated = s.category is Category.PERSON and s.text in (validated_people or ())
        # Trusted seeds are deliberate (a structure-defined alias, a watchlist
        # term) and must be redacted at every occurrence — including short
        # abbreviations like a defined party "(\"KLP\")" that the len>=4 noise
        # gate would otherwise leave behind. Free-text seeds keep the higher bar.
        korean_name = (s.category is Category.PERSON and re.fullmatch(r"[가-힣]{3}", s.text)
                       and (validated or is_korean_entity_candidate(s.text, Category.PERSON)))
        # A two-syllable name a structural rule found ("독립이사 성상현·최천")
        # is named again elsewhere ("안보·행정(최천)").
        from redactor.detection.korean import _KOREAN_SURNAMES, _KOREAN_PERSON_COMMON_WORDS

        short_name = (s.category is Category.PERSON and Source.STRUCTURE in s.sources
                      and re.fullmatch(r"[가-힣]{2}", s.text) and s.text[0] in _KOREAN_SURNAMES
                      and s.text not in _KOREAN_PERSON_COMMON_WORDS)
        if len(s.text) < (2 if short_name else 3 if trusted or korean_name else 4):
            continue
        # A dictionary phrase is not a party just because NER said so twice.
        # "Northwind Institute" still propagates: the coined token is distinctive,
        # which is what covers a later occurrence inside Korean grammar.
        if (looks_distinctive(s.text) or trusted or validated or
                (s.category is Category.PERSON and person_name_in_context(text, s.start, s.end))):
            surfaces.setdefault((s.text, s.category), None)

    for (surface, category), _ in surfaces.items():
        for start, end in find_every_form(text, surface):
            if not _covered(spans, start, end) and not _covered(out, start, end):
                out.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=text[start:end],
                        category=category,
                        confidence=0.7,
                        sources=[Source.PROPAGATION],
                    )
                )
        # The bare name of a company found with its legal form ("휴림건설 ( 주 )")
        # names it elsewhere too, even glued by OCR into "…인휴림건설주 식회사".
        if category is Category.ORG:
            stem = re.sub(r"\s*(?:\(\s*주\s*\)|㈜|주식\s*회사|유한\s*회사)\s*$", "", surface)
            stem = re.sub(r"^\s*(?:\(\s*주\s*\)|㈜|주식\s*회사|유한\s*회사)\s*", "", stem).strip()
            if stem != surface.strip() and re.fullmatch(r"[가-힣]{4,}", stem):
                for m in re.finditer(re.escape(stem), text):
                    if not _covered(spans, m.start(), m.end()) and not _covered(out, m.start(), m.end()):
                        out.append(TextSpan(start=m.start(), end=m.end(), text=stem, category=category,
                                            confidence=0.7, sources=[Source.PROPAGATION]))
        # A Korean name OCR'd with spaces between syllables ("백 창현", "성 상 현")
        # or glued to the words around it ("이사백성진은", "최천및") is the same person.
        if category is Category.PERSON:
            for start, end in _korean_name_copies(text, surface):
                if not _covered(spans, start, end) and not _covered(out, start, end):
                    out.append(TextSpan(start=start, end=end, text=text[start:end], category=category,
                                        confidence=0.7, sources=[Source.PROPAGATION]))
        # Surname-only propagation: "Vance" after "Theodore Vance" is confirmed.
        if category is Category.PERSON:
            tokens = surface.split()
            if len(tokens) < 2:
                continue
            surname = tokens[-1].strip(".,")
            if len(surname) < 4 or surname.lower() in _NAME_STOPWORDS:
                continue
            if any(t.strip(".,'").lower() in _GEO_CLAUSE_TOKENS for t in tokens):
                continue
            # Defined-term last tokens ("Amount", "Shares") are not surnames.
            # A real name has a given-name token ("Theodore Vance").
            if not any(t.strip(".,").lower() in _GIVEN_NAMES for t in tokens):
                continue
            particles = "에게서|으로|에게|에서|은|는|이|가|을|를|의|과|와|로|에"
            surname_pattern = (
                rf"(?<!\w){re.escape(surname)}"
                rf"(?=$|[^\w]|(?:{particles})(?=$|[\s.,;:!?()\[\]{{}}'\"]))"
            )
            for m in re.finditer(surname_pattern, text, flags=re.IGNORECASE):
                matched = text[m.start() : m.end()]
                if not matched[:1].isupper():
                    continue
                if not _covered(spans, m.start(), m.end()) and not _covered(
                    out, m.start(), m.end()
                ):
                    out.append(
                        TextSpan(
                            start=m.start(),
                            end=m.end(),
                            text=text[m.start() : m.end()],
                            category=Category.PERSON,
                            confidence=0.65,
                            sources=[Source.PROPAGATION],
                        )
                    )
    return out


def _ner_org_before_field_label(text: str, s: TextSpan) -> TextSpan:
    """An NER-only organization that ran onto the next line's field label
    ("Julian Banks\nOrganisation: ...") ends at its line break."""
    if s.category is not Category.ORG or set(s.sources) != {Source.NER} or "\n" not in s.text:
        return s
    head, _, tail = s.text.partition("\n")
    if not re.fullmatch(r"[A-Za-z]+", tail.strip()) or not re.match(r"[ \t]*[:|]", text[s.end:]):
        return s
    end = s.start + len(head.rstrip(" \t\r"))
    return s.model_copy(update={"end": end, "text": text[s.start:end]})


def split_people_at_breaks(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """A signature table puts two names on one row ("Joseph Visconti⇥ ⇥Michael
    Dickerson") or a label under a name ("Trecia Canty\nTelecopy No"). A person
    crossing a tab or line break is split there. Every part stays except one
    holding a field label or stopword ("Telecopy No"), so a name that appears
    only in such a row is never dropped."""
    from redactor.detection.patterns import _NAME_CUES, _NAME_STOPWORDS

    labels = _NAME_STOPWORDS | set(_NAME_CUES) | {
        "telecopy", "telecopier", "facsimile", "fax", "phone", "telephone",
        "tel", "email", "e-mail", "no", "number", "address", "date"}
    out: list[TextSpan] = []
    for s in spans:
        if s.category is not Category.PERSON or not re.search(r"[\t\n]", s.text):
            out.append(s)
            continue
        parts = [(s.start + m.start(), s.start + m.end()) for m in re.finditer(r"[^\t\n]+", s.text)]
        parts = [(a + len(text[a:b]) - len(text[a:b].lstrip()), b - (len(text[a:b]) - len(text[a:b].rstrip())))
                 for a, b in parts if text[a:b].strip()]
        # A wrapped name ("Gita\r\nGi") stays whole: a line break splits only
        # when every part is itself a full name.
        if "\t" not in s.text and any(len(text[a:b].split()) < 2 for a, b in parts):
            out.append(s)
            continue
        for i, (a, b) in enumerate(parts):
            if i == 0 or not any(t.lower().strip(".,:") in labels for t in text[a:b].split()):
                out.append(s.model_copy(update={"start": a, "end": b, "text": text[a:b]}))
    return out


_STREET_OR_PLACE_TAILS = frozenset(
    "street st avenue ave road rd boulevard blvd drive dr lane ln way parkway pkwy "
    "place pl court ct circle cir terrace plaza highway hwy circuit parish county township".split()
)


# Citation abbreviations NER reads as a surname ("Treas. Reg. §1.409A").
_CITATION_ABBREVIATIONS = frozenset(
    "treas reg regs sec stat fed rev proc supp ann civ crim cal del app ch cl para vol".split()
)
_STATUTE_TAILS = frozenset({"Act", "Code", "Directive", "Regulation", "Regulations", "Statute", "Treaty",
                            "Convention", "Ordinance"})
_ROLE_DETERMINERS = frozenset("the each any such every all no said its their a an another".split())


def drop_role_noun_people(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """An automatic "person" that is only role or label words ("Client",
    "Attention"), a citation abbreviation ("Treas"), or a role noun the
    contract uses after a determiner and never after another English word
    ("the Securityholder", "each Securityholder Releasor", "Each Change
    Order" beside "변경 명령(Change Order)") is not a name. Reviewer-chosen
    spans (watchlist, search, manual) are never dropped."""
    from redactor.detection.korean import is_korean_role_word
    from redactor.detection.latin_names import starts_with_a_first_name
    from redactor.detection.patterns import _NAME_CUES, _NAME_STOPWORDS

    label_words = _NAME_STOPWORDS | set(_NAME_CUES)
    explicit = {Source.WATCHLIST, Source.SEARCH, Source.MANUAL}
    out = []
    for s in spans:
        tokens = s.text.split()
        if s.category is not Category.PERSON or explicit.intersection(s.sources) or not tokens:
            out.append(s)
            continue
        # A label split off a signature row ("Attention") must not live on
        # through propagation once its seed is gone.
        if all(re.fullmatch(r"[A-Za-z.,:]+", t) and t.lower().strip(".,:") in label_words for t in tokens):
            continue
        if not set(s.sources) <= {Source.NER, Source.PROPAGATION, Source.STRUCTURE}:
            out.append(s)
            continue
        if (len(tokens) == 1 and tokens[0].lower().strip(".") in _CITATION_ABBREVIATIONS
                and Source.STRUCTURE not in s.sources):
            continue
        # "고위 대표자" (a senior representative): a Korean phrase ending in a
        # role word names the role.
        if len(tokens) >= 2 and set(s.sources) <= {Source.NER, Source.PROPAGATION} and is_korean_role_word(tokens[-1]):
            continue
        # "Federal Food, Drug, and Cosmetic Act": a statute, not a person.
        if len(tokens) >= 2 and tokens[-1].strip(".,") in _STATUTE_TAILS:
            continue
        words = r"\s+".join(re.escape(t) for t in tokens)
        led_by = [re.search(r"([A-Za-z]+)[\s\u201c\"(]*$", text[max(0, m.start() - 30):m.start()])
                  for m in re.finditer(rf"(?<![\w-]){words}", text)]
        # "… her," said Pemberton: after a quotation "said" is the verb, not "the said".
        led_by = ["" if re.search(r"[\"”’][ \t]+said[ \t]*$", m.string[:m.end()]) else m.group(1).lower() for m in led_by if m]
        if led_by and all(w in _ROLE_DETERMINERS for w in led_by) and not starts_with_a_first_name(tokens):
            continue
        out.append(s)
    return out


def drop_place_people(spans: list[TextSpan]) -> list[TextSpan]:
    """A model or propagated "person" ending in a street or place word is a
    place ("Peterson Way", "Saint Bernard Parish", "Cir")."""
    out = []
    for s in spans:
        if (s.category is Category.PERSON
                and set(s.sources) <= {Source.NER, Source.PROPAGATION}
                and s.text.split()
                and s.text.split()[-1].lower().strip(".,") in _STREET_OR_PLACE_TAILS):
            continue
        out.append(s)
    return out


_QUOTED_ALIAS_RE = re.compile(r"\(\s*(?:the\s+)?[“\"]([^”\"\n]{2,40})[”\"]\s*\)")
# A name used as a company's description ("a Syneos Health™ group company").
# Folded text carries the trademark sign as a plain "T".
_COMPANY_DESCRIPTOR_RE = re.compile(
    r"(?:[™®]|TM?(?=[ \t]))?[ \t]+(?:[Gg]roup[ \t]+)?(?:[Cc]ompany|[Cc]orporation)\b")


def retype_organization_aliases(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """A short name a company defines for itself ("Raymond James & Associates,
    Inc. (\"Raymond James\")", "Securities and Exchange Commission (the \"SEC\")")
    is that organization wherever it appears, not a person."""
    aliases: set[str] = set()
    for m in _QUOTED_ALIAS_RE.finditer(text):
        alias = m.group(1).strip()
        before = [s for s in spans if s.end <= m.start() and m.start() - s.end <= 150
                  and s.category in (Category.PERSON, Category.ORG)]
        nearest = max(before, key=lambda s: s.end, default=None)
        words = re.findall(r"[A-Z][a-z]+", text[max(0, m.start() - 80):m.start()])
        initials = "".join(w[0] for w in words)
        if (nearest is not None and (nearest.category is Category.ORG
                                     or _COMPANY_DESCRIPTOR_RE.match(text, nearest.end))) or (
                re.fullmatch(r"[A-Z]{2,6}", alias) and alias in initials):
            aliases.add(alias)
    if not aliases:
        return spans
    # The first word(s) of a multi-word company alias ("Syneos" for "Syneos Health").
    heads = {" ".join(a.split()[:n]) for a in aliases for n in range(1, len(a.split()))}
    # A Hangul rendering glossed with the alias ("시네오스 헬스(Syneos Health)")
    # is that company too, wherever it appears.
    for s in spans:
        gloss = re.match(r"[ \t]*[（(][ \t]*([^()（）\n]{2,40}?)[ \t]*[）)]", text[s.end:s.end + 50])
        if (s.category is Category.PERSON and gloss and gloss.group(1) in aliases
                and re.fullmatch(r"[가-힣]+(?:[ \t]+[가-힣]+)*", s.text)):
            aliases.add(s.text)
    # A signature block or heading spells the alias in capitals ("SYNEOS HEALTH").
    upper_aliases = {a.upper() for a in aliases}
    out = []
    for s in spans:
        if s.category is Category.PERSON and (s.text in aliases or s.text.rstrip("s") in aliases
                                              or (s.text.isupper() and s.text in upper_aliases)
                                              or (s.text in heads and " " not in s.text
                                                  and set(s.sources) <= {Source.NER, Source.PROPAGATION})):
            s = s.model_copy(update={"category": Category.ORG})
        out.append(s)
    return out


def retype_named_people(spans: list[TextSpan]) -> list[TextSpan]:
    """One surface, one type: an NER-only ORG whose exact text is a PERSON
    elsewhere in the same document, with no corporate word in it, is that person."""
    from redactor.detection.patterns import _INSTITUTION_STEM_TAILS, _ORG_SUFFIX_WORDS

    people = {s.text for s in spans if s.category is Category.PERSON and not re.search(r"\s[&+]\s", s.text)}
    # A model ORG whose exact text is a jurisdiction elsewhere ("EEA" beside
    # "유럽 경제 지역(EEA)") is that place.
    places = {s.text for s in spans if s.category is Category.JURISDICTION}
    org_words = _ORG_SUFFIX_WORDS | _INSTITUTION_STEM_TAILS
    out = []
    for s in spans:
        if s.category is Category.ORG and s.text in places and set(s.sources) == {Source.NER}:
            s = s.model_copy(update={"category": Category.JURISDICTION})
        # Names joined by "&" or "+" are a firm ("Estopinal & Associates").
        if s.category is Category.PERSON and re.search(r"\s[&+]\s", s.text):
            s = s.model_copy(update={"category": Category.ORG})
        if (s.category is Category.ORG and s.text in people and set(s.sources) == {Source.NER}
                and not any(t.lower().strip(".,") in org_words for t in s.text.split())):
            s = s.model_copy(update={"category": Category.PERSON})
        out.append(s)
    return out


# A person listed right beside another person ("Julian Banks / Martin Brook",
# "강지유 | Miles Shaw", "[Robin Chase] [Miles Shaw]"). Only first names held
# back for needing context (_CONTEXT_GIVEN_NAMES) are taken this way.
_LIST_GAP = r"[ \t]*(?:[/;|,&]|\][ \t]*\[|\band\b|\bbeside\b)[ \t]*"
_LATIN_PAIR = r"([A-Z][a-z]+[ \t]+[A-Z][a-z]+)(?![ \t]*[A-Za-z])"


_NAME_CELL = re.compile(r"[A-Z][A-Za-z'’-]+(?:[ \t]+[A-Z]\.?)?(?:[ \t]+[A-Z][A-Za-z'’-]+){1,2}")


_CELL_NOUNS = frozenset(
    "total amount phone name date address email number note notes balance due subtotal quantity price unit item description status "
    "title department employer witness signature account office report review page".split())


def split_name_cell_from_company(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """"Wendell Tsukamoto⏎Larkspur Freight, Inc." is two cells: a person and a firm."""
    out: list[TextSpan] = []
    for s in spans:
        *headings, first, rest = ["", *s.text.split("\n")] if "\n" in s.text else ["", "", ""]
        if (s.category is not Category.ORG or not _NAME_CELL.fullmatch(first.strip())
                or any(h.strip().lower() not in _CELL_NOUNS | {""} for h in headings)
                or len(rest.split()) < 3 or not _BARE_LEGAL_FORM.fullmatch(rest.split()[-1])
                or s.start and text[s.start - 1] != "\n"):
            out.append(s)
            continue
        firm = s.end - len(rest)
        name = firm - 1 - len(first)
        out.append(s.model_copy(update={"start": name, "end": firm - 1, "text": text[name:firm - 1],
                                        "category": Category.PERSON, "confidence": 0.6}))
        out.append(s.model_copy(update={"start": firm, "text": text[firm:s.end]}))
    return out


def same_column_as_person(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """Names in the rows above and below a person, in a table written one cell per line.

    A column is only trusted where the cells beside it also line up, number under number.
    """
    from redactor.detection.patterns import _NAME_STOPWORDS, _ORG_SUFFIX_WORDS

    lines, at = [], 0
    for line in text.split("\n"):
        lines.append((at, line))
        at += len(line) + 1
    starts = {start + len(line) - len(line.lstrip()): i for i, (start, line) in enumerate(lines)}

    def is_number(i: int) -> bool:
        cell = lines[i][1]
        return sum(c.isdigit() for c in cell) >= max(3, len(cell) / 3)

    out: list[TextSpan] = []
    for s in spans:
        row = starts.get(s.start)
        if s.category is not Category.PERSON or row is None or lines[row][1].strip() != s.text.strip():
            continue
        for width in range(2, 9):
            for other in (row - width, row + width):
                first = min(row, other)
                if first < 0 or first + 2 * width > len(lines):
                    continue
                beside = [(is_number(first + k), is_number(first + width + k)) for k in range(1, width)]
                cell = lines[other][1].strip()
                words = {w.lower().strip(".,") for w in cell.split()}
                if (any(a for a, _ in beside) and all(a == b for a, b in beside) and _NAME_CELL.fullmatch(cell)
                        and all(lines[first + k][1].strip() for k in range(2 * width))
                        and not words & (_NAME_STOPWORDS | _ORG_SUFFIX_WORDS | _CELL_NOUNS)):
                    start = lines[other][0] + lines[other][1].index(cell)
                    if not _covered(spans, start, start + len(cell)) and not _covered(out, start, start + len(cell)):
                        out.append(TextSpan(start=start, end=start + len(cell), text=cell, category=Category.PERSON,
                                            confidence=0.6, sources=[Source.STRUCTURE]))
    return out


def listed_beside_person(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    from redactor.detection.patterns import (
        _CONTEXT_GIVEN_NAMES, _INSTITUTION_STEM_TAILS, _NAME_STOPWORDS, _ORG_SUFFIX_WORDS, _STREET,
    )

    place_or_org = re.compile(rf"(?:{_STREET})", re.IGNORECASE)

    out: list[TextSpan] = []
    for s in spans:
        if s.category is not Category.PERSON:
            continue
        hits = [re.match(_LIST_GAP + _LATIN_PAIR, text[s.end:s.end + 60])]
        left = re.search(r"(?<![A-Za-z])" + _LATIN_PAIR.replace("(?![ \\t]*[A-Za-z])", "") + _LIST_GAP + r"$",
                         text[max(0, s.start - 60):s.start])
        for m, base in ((hits[0], s.end), (left, max(0, s.start - 60))):
            if m is None:
                continue
            start, end = base + m.start(1), base + m.end(1)
            tokens = text[start:end].split()
            if (tokens[0].lower() not in _CONTEXT_GIVEN_NAMES
                    or any(t.lower() in _NAME_STOPWORDS for t in tokens)
                    or tokens[-1].lower() in _ORG_SUFFIX_WORDS | _INSTITUTION_STEM_TAILS
                    or place_or_org.fullmatch(tokens[-1])
                    or _covered(spans, start, end) or _covered(out, start, end)):
                continue
            out.append(TextSpan(start=start, end=end, text=text[start:end], category=Category.PERSON,
                                confidence=0.6, sources=[Source.REGEX]))
    return out


_TRUSTED_SOURCES = frozenset({Source.STRUCTURE, Source.WATCHLIST, Source.SEARCH})


def calibrate_confidence(spans: list[TextSpan]) -> list[TextSpan]:
    """Cross-layer voting: ≥2 distinct sources agreeing boosts confidence to
    at least 0.9 (agreement is strong evidence). Single-source spans keep
    their layer's confidence — low values route them to human review via
    sensitivity."""
    out: list[TextSpan] = []
    for s in spans:
        if len(set(s.sources)) >= 2 and s.confidence < 0.9:
            out.append(s.model_copy(update={"confidence": 0.9}))
        else:
            out.append(s)
    return out


def _d9_label_key(text: str) -> str:
    """Whitespace-folded lowercase key so a wrapped NER span matches the label."""
    key = " ".join(text.split()).lower()
    return re.sub(r"(?<=[가-힣]) (?=[가-힣])", "", key)


def suppress_d9_defined_labels(
    spans: list[TextSpan], labels: frozenset[str], *, text: str = ""
) -> list[TextSpan]:
    """Drop spans whose text is a defined-term label (D9 policy)."""
    if not labels:
        return spans
    from redactor.detection.watchlist import watchlist_spans

    keys = {_d9_label_key(label) for label in labels}
    verified_names = {(_d9_label_key(span.text), span.category) for span in spans
                      if _TRUSTED_SOURCES.intersection(span.sources)}
    label_ranges = []
    if text:
        label_terms = set()
        for label in labels:
            variants = {label, label + "s", label[:-1] if label.casefold().endswith("s") else label}
            label_terms.update(variants)
        label_ranges = [(hit.start, hit.end) for hit in watchlist_spans(text, sorted(label_terms))]
    kept: list[TextSpan] = []
    for span in spans:
        if span.category not in {Category.PERSON, Category.ORG, Category.OTHER}:
            kept.append(span)
            continue
        if (_TRUSTED_SOURCES.intersection(span.sources)
                or (Source.PROPAGATION in span.sources
                    and (_d9_label_key(span.text), span.category) in verified_names)):
            kept.append(span)
            continue
        # A legal-form org or a given-name person is a named party even when
        # the same words appear in a definitions section. Suffix-only aliases
        # ("Company") and jargon without a legal form ("Benchmark") stay
        # suppressible.
        if (
            span.category is Category.ORG
            and not _is_det_alias(span.text, 0, len(span.text))
            and not _suffix_only_party(span.text)
            and _ORG_SUFFIX_RE.search(span.text.strip().rstrip(",."))
            and _org_stem_is_distinctive(span.text)
        ):
            kept.append(span)
            continue
        if span.category is Category.PERSON:
            tokens = [t.strip(".,'") for t in span.text.split() if t.strip(".,'")]
            if any(t.lower() in _GIVEN_NAMES for t in tokens):
                kept.append(span)
                continue
        key = _d9_label_key(span.text)
        if key in keys or (key.endswith("s") and key[:-1] in keys) or (key + "s") in keys:
            continue
        if (span.category in {Category.PERSON, Category.ORG, Category.OTHER}
                and any(start <= span.start and span.end <= end for start, end in label_ranges)):
            continue
        kept.append(span)
    return kept


# A row of column headings after "성명" ("연락처  환자번호").
_HEADING_WORDS = re.compile(r"[가-힣]*(?:번호|연락처|주소|계좌|금액|일자|이메일)(?:\s+[가-힣]*(?:번호|연락처|주소|계좌|금액|일자|이메일))*")


class HybridDetector:
    """Union of detection layers + merge + propagation."""

    def __init__(self, detectors: list[Detector]):
        self.detectors = detectors
        self.configuration: dict = {}
        self.skipped_detectors: list[str] = []

    def profile_info(self) -> dict:
        profile = deepcopy(self.configuration)
        profile["registered_detectors"] = [d.name for d in self.detectors]
        profile["skipped_optional_detectors"] = sorted(set(self.skipped_detectors + [
            d.name for d in self.detectors if getattr(d, "_load_failed", False)
        ]))
        for detector in self.detectors:
            if detector.name == "gliner":
                profile["gliner"] = detector.profile_info()
        return profile

    def detect(self, text: str) -> list[TextSpan]:
        from redactor.detection.unicode_fold import fold_for_detection, remap_spans

        folded, offset_map = fold_for_detection(text)
        labels = collect_defined_term_labels(folded)
        spans: list[TextSpan] = []
        validated_people: set[str] = set()
        for detector in self.detectors:
            found = detector.detect(folded)
            spans.extend(found)
            if getattr(detector, "name", None) == "gliner" and getattr(detector, "profile", None) == "entities":
                validated_people.update(s.text for s in found if s.category is Category.PERSON)
        # A separate person hit plus a layout delimiter proves a glued company boundary.
        companies = [s for s in spans if s.category is Category.ORG and _trailing_org_name(s.text)]
        from redactor.detection.precision import looks_distinctive

        for i, s in enumerate(spans):
            if s.category is Category.PERSON:
                for company in companies:
                    if (s.start < company.start < s.end
                            and re.search(r"\n[ \t]*$", folded[s.start:company.start])):
                        end = s.start + len(folded[s.start:company.start].rstrip())
                        spans[i] = s.model_copy(update={"end": end, "text": folded[s.start:end]})
                        break
        people = [s for s in spans if s.category is Category.PERSON]
        for i, s in enumerate(spans):
            if s.category is not Category.ORG:
                continue
            for person in people:
                if not s.start <= person.start < person.end <= s.end:
                    continue
                before = folded[s.start:person.start]
                after = folded[person.end:s.end]
                if re.search(r"(?:\n| [—–-])[ \t]*$", before):
                    company = before.rstrip(" \t\r\n—–-")
                    if _trailing_org_name(company):
                        spans[i] = s.model_copy(update={"end": s.start + len(company), "text": company})
                        break
                    known = next((c for c in companies if c.start < s.start and c.end == s.start + len(company)), None)
                    if known is not None:
                        spans[i] = s.model_copy(update={"start": known.start, "end": known.end, "text": known.text})
                        break
                if person.start == s.start and re.match(r"[ \t]*\n", after):
                    ns, ne = _shrink_person(folded, s.start, s.end)
                    if (ns, ne) == (person.start, person.end) and ne < s.end:
                        spans[i] = s.model_copy(update={"start": ns, "end": ne, "text": person.text})
                        break
                    company = after.lstrip()
                    # Preserve wrapped eponym firms such as Name\nConsulting Services LLC.
                    if _trailing_org_name(company) and looks_distinctive(company.rsplit(None, 1)[0]):
                        start = s.end - len(company)
                        spans[i] = s.model_copy(update={"start": start, "text": company})
                        break
        # NER (unlike the regex path) does not drop trailing form/role labels a
        # cross-line grab swallowed ("Soren Mikkelsen\nName",
        # "Beatrice Mwangi\nPrincipal"). Shrink every PERSON span before merge so
        # those labels never become seeds — and never propagate as standalone
        # persons. Idempotent on already-shrunk regex spans. Same idea for ORG
        # spans that swallowed a signature role ("General Counsel\nAcme LLC").
        from redactor.detection.korean import is_generic_korean_person_reference

        field_orgs = {m.group(1) for m in _PARTY_FIELD_ORG_RE.finditer(folded)}
        shrunk: list[TextSpan] = []
        for s in spans:
            if s.category in (Category.PERSON, Category.ORG):
                from redactor.detection.korean import trim_korean_entity

                ns, ne = trim_korean_entity(folded, s.start, s.end, s.category)
                if (ns, ne) != (s.start, s.end) and ns < ne:
                    s = s.model_copy(
                        update={"start": ns, "end": ne, "text": folded[ns:ne]}
                    )
            if s.category is Category.PERSON:
                ns, ne = _shrink_person(folded, s.start, s.end)
                ns, ne = _end_name_at_line(folded, ns, ne)
                if ns >= ne:
                    continue
                if (ns, ne) != (s.start, s.end) and ns < ne:
                    s = s.model_copy(
                        update={"start": ns, "end": ne, "text": folded[ns:ne]}
                    )
                from redactor.detection.korean import person_span_cuts_hangul_token

                if (s.subtype != "glued"
                        and person_span_cuts_hangul_token(folded, s.start, s.end, s.text)):
                    continue
                # A "person" ending in a corporate suffix is an org NER
                # mislabeled ("Meridian Fastening Solutions LLC" -> PERSON) —
                # the suffix is the stronger signal, whichever layer fired.
                if _ORG_SUFFIX_RE.search(s.text):
                    s = s.model_copy(update={"category": Category.ORG})
                # A one-word value of a party field ("Vendor: Thornwick") names
                # the business, as does every other mention of that word.
                elif s.text in field_orgs:
                    s = s.model_copy(update={"category": Category.ORG})
            if s.category is Category.ORG:
                explicit = {Source.WATCHLIST, Source.SEARCH, Source.MANUAL}.intersection(s.sources)
                ns, ne = _shrink_org(folded, s.start, s.end, trim_template_cell=not explicit)
                changed = (ns, ne) != (s.start, s.end)
                if changed and ns >= ne:
                    continue
                if changed:
                    s = s.model_copy(
                        update={"start": ns, "end": ne, "text": folded[ns:ne]}
                    )
                trusted = bool(_TRUSTED_SOURCES.intersection(s.sources))
                # Heading cleanup must not leave a determiner+suffix seed, a
                # suffix-only token NER shaved down to, or a blank-line blob.
                if not trusted and (
                    _is_det_alias(folded, s.start, s.end)
                    or _suffix_only_party(s.text)
                    or _ORG_BLANK_LINE_RE.search(s.text)
                    or (changed and not _org_stem_is_distinctive(s.text))
                ):
                    continue
            shrunk.append(s)
        named_people = {"".join(s.text.split()) for s in shrunk if s.category is Category.PERSON
                        and not is_generic_korean_person_reference(folded, s.start, s.end)}
        shrunk = [s for s in shrunk if s.category is not Category.PERSON
                  or not is_generic_korean_person_reference(folded, s.start, s.end)
                  or "".join(s.text.split()) in named_people
                  or {Source.WATCHLIST, Source.SEARCH, Source.MANUAL}.intersection(s.sources)]
        shrunk = [_ner_org_before_field_label(folded, s) for s in shrunk]
        merged = merge_spans(shrunk)
        merged = suppress_d9_defined_labels(merged, labels, text=folded)
        # Trim "감사 백창현" to the name before propagation, so the bare name
        # is the seed that spreads.
        merged = _trim_leading_korean_role(folded, merged)
        merged.extend(listed_beside_person(folded, merged))
        merged = split_name_cell_from_company(folded, merged)
        merged.extend(same_column_as_person(folded, merged))
        merged.extend(propagate(folded, merged, validated_people=validated_people))
        merged.extend(numbers_after_people(folded, merged))
        merged.extend(repeated_numbers(folded, merged))
        merged.extend(first_names(folded, merged))
        merged.extend(spread_spaced_addresses(folded, merged))
        merged = suppress_d9_defined_labels(merged, labels, text=folded)
        merged = merge_spans(split_people_at_breaks(folded, merged))
        merged = retype_named_people(merged)
        merged = retype_organization_aliases(folded, merged)
        merged = drop_place_people(merged)
        merged = drop_role_noun_people(folded, merged)
        merged = _trim_cell_label_lines(folded, merged)
        merged = _trim_leading_korean_role(folded, merged)
        # Any rule, OCR'd or not, that names a common word ("에서", "개요",
        # "당기") a person or company is wrong; watchlist and search terms stay.
        from redactor.detection.korean import _FOOD_AND_PLANTS, _KOREAN_PERSON_COMMON_WORDS

        merged = [s for s in merged if not (
            s.category is Category.PERSON and (_HEADING_WORDS.fullmatch(s.text.strip()) or _FOOD_AND_PLANTS.fullmatch(s.text.strip()))
            and not {Source.WATCHLIST, Source.SEARCH, Source.MANUAL}.intersection(s.sources)
        )]
        merged = [s for s in merged if not (
            s.category in (Category.PERSON, Category.ORG)
            and "".join(s.text.split()) in _KOREAN_PERSON_COMMON_WORDS
            and not {Source.WATCHLIST, Source.SEARCH, Source.MANUAL}.intersection(s.sources)
        )]
        # "담당자: 확인했습니다": a role that answers in a chat, not a name.
        merged = [s for s in merged if not (
            s.category is Category.PERSON and _KOREAN_SENTENCE.search(s.text)
            and not {Source.WATCHLIST, Source.SEARCH, Source.MANUAL}.intersection(s.sources)
        )]
        # "IP 추적 및 우리은행": the model stopped at the "and".
        merged = [s for s in merged if not (s.category is Category.ORG and set(s.sources) == {Source.NER} and re.search(r"[ ](?:및|또는)$", s.text))]
        # A legal form alone ("주식회사" split from its name by an OCR line
        # break, a bare "Inc.") names no one.
        merged = [s for s in merged if not (
            s.category is Category.ORG and (_BARE_LEGAL_FORM.fullmatch(s.text.strip())
                                            or _ANY_COMPANY_HAS_ONE.fullmatch(s.text.strip()))
            and not {Source.WATCHLIST, Source.SEARCH, Source.MANUAL}.intersection(s.sources)
        )]
        wrapped = across_line_breaks(folded, self.detectors, merged)
        merged = [s for s in merged if not any(w.start <= s.start and s.end <= w.end for w in wrapped)] + wrapped
        merged.sort(key=lambda s: s.start)
        merged = calibrate_confidence(merged)
        from redactor.detection.entities import enrich_entities
        from redactor.detection.sensitivity import apply_combined_risk

        enriched = enrich_entities(folded, assign_sensitivity(merged))
        return remap_spans(apply_combined_risk(enriched), offset_map, text)


def build_engine(mode: str = "deterministic", settings=None) -> HybridDetector:
    """mode: 'regex' (patterns+structure) | 'deterministic' (+NER, the default
    "Detect") | 'enhanced' (+optional local PII/zero-shot NER, "Deep Scan")."""
    from redactor.config import get_settings
    from redactor.detection.korean import KoreanDetector
    from redactor.detection.patterns import PatternDetector
    from redactor.detection.structure import StructureDetector

    settings = settings or get_settings()
    skipped: list[str] = []
    from redactor.detection.birthdays import BirthdayDetector
    from redactor.detection.case_papers import CasePaperDetector
    from redactor.detection.exported_data import ExportedDataDetector
    from redactor.detection.formal_papers import FormalPaperDetector
    from redactor.detection.lone_first_names import LoneFirstNameDetector
    from redactor.detection.quick_notes import QuickNoteDetector
    from redactor.detection.daily_papers import DailyPaperDetector
    from redactor.detection.relatives import RelativeDetector
    from redactor.detection.russian import RussianDetector

    from redactor.detection.casual_addresses import CasualAddressDetector
    from redactor.detection.contacts import ContactDetector
    from redactor.detection.european import EuropeanDetector
    from redactor.detection.glued import GluedValueDetector
    from redactor.detection.latin_names import LatinNameDetector
    from redactor.detection.japanese import JapaneseDetector
    from redactor.detection.english_records import EnglishRecordDetector
    from redactor.detection.name_columns import NameColumnDetector
    from redactor.detection.org_names import OrgNameDetector
    from redactor.detection.mixed_names import MixedNameDetector
    from redactor.detection.name_lists import NameListDetector
    from redactor.detection.labelled_values import LabelledValueDetector

    detectors: list[Detector] = [PatternDetector(), StructureDetector(), RussianDetector(), JapaneseDetector(),
                                 LabelledValueDetector(), EnglishRecordDetector(), NameColumnDetector(), NameListDetector(), MixedNameDetector(), CasualAddressDetector(), OrgNameDetector(), EuropeanDetector(), LatinNameDetector(), ContactDetector(), RelativeDetector(), BirthdayDetector(), DailyPaperDetector(), CasePaperDetector(), QuickNoteDetector(), ExportedDataDetector(), FormalPaperDetector(), LoneFirstNameDetector()]
    if mode in ("deterministic", "enhanced"):
        detectors.append(KoreanDetector())
        from redactor.detection.ner import NerDetector

        ner = NerDetector(settings.spacy_model)
        detectors.append(ner)
        detectors.append(GluedValueDetector([detectors[0], ner]))
        try:
            import spacy.util
            from redactor.detection.korean_ner import KoreanNerDetector

            # Register without loading weights; Hangul text triggers the load.
            if not spacy.util.is_package(settings.korean_spacy_model):
                raise OSError(f"model {settings.korean_spacy_model!r} not installed")
            detectors.append(KoreanNerDetector(settings.korean_spacy_model))
        except Exception:
            skipped.append("korean_ner")
            logging.getLogger(__name__).info(
                "Korean NER model %r unavailable; deterministic Korean rules remain active",
                settings.korean_spacy_model,
            )
        # Supplementary non-English NER (B-010). Optional, like tesseract:
        # if the model is not installed, skip it and stay English-only.
        if settings.multilingual_ner:
            try:
                import spacy.util
                from redactor.detection.multilingual import MultilingualNerDetector

                # Register without loading; ASCII-only EN never loads XX.
                if not spacy.util.is_package(settings.multilingual_model):
                    raise OSError(f"model {settings.multilingual_model!r} not installed")
                detectors.append(MultilingualNerDetector(settings.multilingual_model))
            except Exception:  # model not installed / load failure -> graceful
                skipped.append("multilingual_ner")
                logging.getLogger(__name__).info(
                    "multilingual NER model %r unavailable; non-English name "
                    "detection disabled (install: python -m spacy download %s)",
                    settings.multilingual_model,
                    settings.multilingual_model,
                )
    if mode == "regex":
        detectors.append(GluedValueDetector([detectors[0]]))
    if mode == "enhanced":
        log = logging.getLogger(__name__)
        if settings.presidio_enabled:
            try:
                from redactor.detection.presidio import PresidioDetector

                detectors.append(
                    PresidioDetector(
                        settings.presidio_language,
                        settings.presidio_score_threshold,
                        settings.spacy_model,
                    )
                )
            except Exception:
                skipped.append("presidio")
                log.info("Presidio unavailable; skipping optional Deep Scan detector")
        if settings.gliner_enabled:
            try:
                from redactor.detection.gliner import GlinerDetector

                detectors.append(
                    GlinerDetector(settings.gliner_model, settings.gliner_score_threshold,
                                   profile=settings.gliner_profile)
                )
            except Exception:
                if settings.gliner_profile == "entities":
                    raise
                skipped.append("gliner")
                log.info("GLiNER unavailable; skipping optional Deep Scan detector")
    engine = HybridDetector(detectors)
    engine.skipped_detectors = skipped
    # Construction-time settings belong to this cached engine, not a later export.
    engine.configuration = {"configured_models": {
        "ner": settings.spacy_model, "korean_ner": settings.korean_spacy_model,
        "multilingual_ner": settings.multilingual_model,
    }}
    return engine
