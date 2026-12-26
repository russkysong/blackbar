"""Contract-structure extraction: a deterministic layer that exploits how
legal documents are actually written.

Lawyers put the sensitive names in predictable places:

- the preamble: "... by and between {Party A}, a Delaware corporation, and
  {Party B} ..." — parties appear here even when they lack an org suffix
  (individuals, funds, estates) that the regex layer keys on;
- defined-term parentheticals: '{Acme Holdings LLC} ("Acme")' — the alias is
  then used throughout the document and must be redacted everywhere. Role
  aliases ('(the "Tenant")') are boilerplate and ignored via the stopword
  list.

Spans found here feed the same merge + propagation pipeline as every other
layer, so one preamble hit covers the whole document.
"""

from __future__ import annotations

import re

from redactor.detection.patterns import (
    _CREDENTIAL,
    _GIVEN_NAMES,
    _NAME_STOPWORDS,
    _ORG_SUFFIX,
    _ORG_SUFFIX_WORDS,
    _ORG_GAP,
    _ORG_TOKEN,
    _ORG_WEAK_SUFFIX,
    _US_STATE_NAMES,
    _is_stopword_name,
)
from redactor.detection.precision import _DOC_ACRONYMS, looks_distinctive
from redactor.models import Category, Source, TextSpan

_WS = r"[ \t\n]"

# A party name: 1-6 tokens, each capitalized (or &), allowing lowercase
# connectors (of, de, van, der, und) inside.
_PARTY_TOKEN = r"(?:[A-Z][A-Za-z0-9.\'-]*|&|of|de|van|der|und)"
_PARTY = (
    rf"[A-Z][A-Za-z0-9.\'-]*(?:{_WS}+{_PARTY_TOKEN}){{0,5}}"
    rf"(?:,{_WS}*{_CREDENTIAL})?"
)

# Preamble: "between X ... and Y" where each party ends at a comma, an open
# parenthesis (defined-term or description) or the connector.
_PREAMBLE_RE = re.compile(
    rf"\bbetween{_WS}+({_PARTY})\s*[,(]"  # first party
    rf"|\bbetween{_WS}+({_PARTY}){_WS}+and\b"  # "between X and Y" (no comma)
    rf"|[,)]{_WS}*and{_WS}+({_PARTY})\s*[,(]"  # second party after ", and"
)

# Second party when a d/b/a and a street sit between the name and the alias:
# ", and Harbor Works S.R.L. doing business as Northwind Labs with an
# address at 9 Harbor Road ("Contractor")".
_DBA = rf"(?:doing{_WS}+business{_WS}+as|d/b/a)"
_PREAMBLE_ADDRESS_RE = re.compile(
    rf"[,)]{_WS}*and{_WS}+({_PARTY})"
    rf"(?:{_WS}+{_DBA}{_WS}+({_PARTY}))?"
    rf"{_WS}+with{_WS}+an{_WS}+address{_WS}+at{_WS}+"
    rf"(.{{1,120}}?)"
    rf"{_WS}+\(\s*(?:the\s+)?[\"“]"
)

# Defined-term alias: Name ("Alias") / (the "Alias") / curly quotes.
_ALIAS_RE = re.compile(
    # "(hereinafter called as the “B”)" is the same alias in translated Korean contracts.
    rf"({_PARTY})\s*\(\s*(?:hereinafter(?:\s+(?:called|referred\s+to))?(?:\s+as)?\s+)?(?:the\s+)?"
    rf"[\"“]([A-Z][A-Za-z0-9 .\'-]{{0,40}}?)[\"”]\s*\)"
)

_ORG_SUFFIX_RE = re.compile(rf"(?:{_ORG_SUFFIX}|{_ORG_WEAK_SUFFIX})\.?$")

# Case caption: "Delgado-Marsh v. Quarry Bend Development LLC" — both sides
# are parties (the caption names the client/adversary, not public law).
# "v." opens a caption only on the same line: at a line start it is a
# roman-numeral list item ("…are all Final.\nv. No attorneys …").
_CAPTION_RE = re.compile(rf"\b({_PARTY})[ \t]+vs?\.{_WS}+({_PARTY})")

# A quoted ALL-CAPS defined initialism ('("KLP")') is a coined party name even
# when an address between the entity and the parenthetical keeps _ALIAS_RE
# from seeing the entity. Kept only when it is the initials or stem of a
# party already found. A statute quote ('("FCPA")') is not a party.
_ACRONYM_ALIAS_RE = re.compile(r'\(\s*(?:the\s+)?["“]([A-Z]{2,6})["”]\s*\)')

# Roman numerals — article/section references ("Articles IV, V and VI"), not parties.
_ROMAN_RE = re.compile(r"[IVXLCDM]{2,}\Z")

# Jurisdiction / governing-law / venue clause: a capitalized place named as the
# legal jurisdiction. Routed to review (informational, not auto-redacted). The
# capitalized-place requirement is the precision gate — "laws of contract" /
# "venue in this matter" (lowercase) don't fire. Cue phrases are
# case-insensitive; the captured place is case-sensitive.
_JURISDICTION_RE = re.compile(
    r"(?i:\b(?:governed\s+by\s+the\s+laws\s+of|laws\s+of|"
    r"conflicts\s+of\s+laws\s+principles\s+of|"
    r"exclusive\s+jurisdiction\s+of|jurisdiction\s+of|"
    r"courts\s+of|courts\s+in|court\s+within|court\s+in|"
    r"located\s+in\s+the\s+State\s+of|"
    r"venue\s+(?:in|shall\s+be\s+in|lies\s+in|is\s+in))\b)"
    r"\s+(?:the\s+)?(?:State\s+of\s+|Commonwealth\s+of\s+)?"
    r"([A-Z][A-Za-z'-]+(?:\s+(?:and|of)\s+[A-Z][A-Za-z'-]+|\s+[A-Z][A-Za-z'-]+){0,3})"
)
# "located in Los Angeles County, California" names the state after the comma.
_VENUE_AFTER_PLACE_RE = re.compile(
    r"(?i:\blocated\s+in\s+[A-Z][A-Za-z'-]+(?:\s+[A-Z][A-Za-z'-]+){0,4},\s+)"
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)"
)
# "a California corporation" is the form of organization. The state is the
# same surface as the venue rows, so accepting one copy has to cover this line.
_INCORPORATION_STATE_RE = re.compile(
    r"(?i:\ba\s+)"
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)"
    r"(?i:\s+corporation\b)"
)


def _party_category(text: str) -> Category:
    return Category.ORG if _ORG_SUFFIX_RE.search(text) else Category.PERSON


def _suffix_only_party(candidate: str) -> bool:
    """'Inc.' / 'the Company' is a suffix, not a party name."""
    tokens = [
        t.strip(".,'\"")
        for t in candidate.replace(",", " ").split()
        if t.strip(".,'\"")
    ]
    if tokens and tokens[0].lower() == "the":
        tokens = tokens[1:]
    if not tokens:
        return True
    return all(t.lower().replace(".", "") in _ORG_SUFFIX_WORDS for t in tokens)


def _alias_is_party_stem(alias: str, entity: str) -> bool:
    """True when the alias is a token or prefix of a real party name.

    Keeps Acme Holdings LLC ("Acme") even if "acme" is a dictionary word.
    Drops Gilead Sciences, Inc. ("Parent") — Parent is not in the name.
    """
    alias_cf = alias.casefold()
    if len(alias_cf) < 3:
        return False
    if _suffix_only_party(entity) or not _named_party(entity):
        return False
    for raw in entity.replace(",", " ").split():
        token = raw.strip(".,'\"")
        if len(token) < 3:
            continue
        if token.lower().replace(".", "") in _ORG_SUFFIX_WORDS:
            continue
        token_cf = token.casefold()
        if (
            token_cf == alias_cf
            or token_cf.startswith(alias_cf)
            or alias_cf.startswith(token_cf)
        ):
            return True
    return False


def _party_initials(entity: str) -> str:
    """First letters of the name tokens, skipping connectors and legal-form suffixes."""
    letters: list[str] = []
    for raw in entity.replace(",", " ").split():
        token = raw.strip(".,'\"")
        if not token or token.lower() in {"of", "de", "van", "der", "und", "and", "the"}:
            continue
        if token.lower().replace(".", "") in _ORG_SUFFIX_WORDS:
            continue
        letters.append(token[0].upper())
    return "".join(letters)


def _acronym_names_party(alias: str, parties: list[str]) -> bool:
    return any(
        _party_initials(party) == alias or _alias_is_party_stem(alias, party)
        or (_party_initials(party) + "C" == alias
            and re.search(r"\bCompany(?:[,\s]+(?:Inc\.?|Incorporated|Ltd\.?|Limited))?$", party, re.IGNORECASE))
        for party in parties
    )


# A quoted short name in parentheses: ("KMC"), (the "SoKia").
_QUOTED_ALIAS_RE = re.compile(
    r'\(\s*(?:the\s+)?["“]([A-Z][A-Za-z0-9.\'-]{1,40})["”]\s*\)'
)
# A suffixed company name, searched inside one line of a party description.
_LINE_ORG_RE = re.compile(
    rf"{_ORG_TOKEN}(?:[ \t]+{_ORG_TOKEN}){{0,4}}(?:,[ \t]*|[ \t]+)(?:{_ORG_SUFFIX})\.?(?![A-Za-z])"
)
# 'the "IZHAVTO" Factory': a quoted name in front of a plant names a company.
_QUOTED_FACILITY_RE = re.compile(
    r'["“]([A-Z][A-Za-z0-9&\'-]{2,40}(?:[ \t]+[A-Z][A-Za-z0-9&\'-]+){0,3})["”][ \t]+'
    r"(?:Factory|Plant|Works|Mill|Refinery|Shipyard)\b"
)
# "having its principal office at <address> (" — the cue fixes where the
# address starts; the alias quote, a semicolon or the next party ends it.
_OFFICE_ADDRESS_RE = re.compile(
    r"(?i:\b(?:having|with)[ \t]+(?:its|his|her|their|an?)[ \t]+"
    r"(?:(?:principal|registered|head|main)[ \t]+)?"
    r"(?:office|offices|address|place[ \t]+of[ \t]+business|seat)"
    r"(?:[ \t]+(?:located|situated))?[ \t]+at"
    r"|\b(?:residing|domiciled|located)[ \t]+at)"
    r"[ \t:]+([0-9A-Z][^\n();“”\"]{4,160}?)"
    r"(?=[ \t]*\(|[ \t]*;|,?[ \t]+(?i:and|together|hereinafter|represented)\b|[ \t]*\n|$)"
)


def _letter_party_is_person(entity: str) -> bool:
    """"Lee Young-jae" is a person; "Studio V Plus" is a company."""
    from redactor.detection.patterns import _GIVEN_NAMES, _KO_ROMAN_SURNAME

    words = entity.split()
    return (len(words) == 2 and all(re.fullmatch(r"[A-Z][a-z-]+,?", w) for w in words)
            and (re.fullmatch(_KO_ROMAN_SURNAME, words[0].rstrip(",")) is not None
                 or re.fullmatch(_KO_ROMAN_SURNAME, words[1]) is not None
                 or words[0].lower() in _GIVEN_NAMES))


def _party_initials_with_suffix(entity: str) -> str:
    """'Kia Motors Corporation' -> 'KMC': the legal form supplies a letter."""
    letters = [
        raw.strip(".,'\"")[0].upper()
        for raw in entity.replace(",", " ").split()
        if raw.strip(".,'\"") and raw.strip(".,'\"").lower() not in {"of", "de", "and", "the", "&"}
    ]
    return "".join(letters)


def _clause_party_for_alias(text: str, quote: int, alias: str) -> str | None:
    """The company this alias abbreviates, named earlier on the same line.

    Long party descriptions put the alias after the incorporation and office
    clauses, so the word before the quote is a city or country. Only a
    company whose initials or name stem match the alias counts, which keeps
    a statute acronym ("FCPA") after a party description out.
    """
    line_start = text.rfind("\n", 0, quote) + 1
    window_start = max(line_start, quote - 600)
    candidates = [
        m.group(0) for m in _LINE_ORG_RE.finditer(text, window_start, quote)
    ]
    for entity in reversed(candidates):
        if _is_boilerplate_party(entity) or _suffix_only_party(entity):
            continue
        if alias.isupper() and alias.isalpha() and 2 <= len(alias) <= 6:
            if alias in (_party_initials(entity), _party_initials_with_suffix(entity)):
                return entity
        if _alias_is_party_stem(alias, entity):
            return entity
    return None


def _phrase_before(text: str, index: int) -> str:
    """Capitalized name ending at index, including a comma-separated legal suffix.

    The alias regex stops at the comma in "JPMorgan Chase Bank, N.A.", so the
    captured entity is only "N.A.". The quote still abbreviates the bank.
    """
    end = index
    while end > 0 and text[end - 1] in " \t\n":
        end -= 1
    tokens: list[str] = []
    cursor = end
    while cursor > 0 and len(tokens) < 8:
        while cursor > 0 and text[cursor - 1] in " \t,":
            cursor -= 1
        token_end = cursor
        token_start = token_end
        while token_start > 0 and text[token_start - 1] not in " \t\n,;:()":
            token_start -= 1
        if token_start == token_end:
            break
        token = text[token_start:token_end]
        if not token[:1].isupper():
            break
        tokens.append(token)
        cursor = token_start
    return " ".join(reversed(tokens))


def _phrase_is_party(phrase: str) -> bool:
    return (
        bool(phrase)
        and "\f" not in phrase
        and not _is_boilerplate_party(phrase)
        and not _suffix_only_party(phrase)
        and _named_party(phrase)
        and looks_distinctive(phrase)
    )


def _acronym_matches_phrase(alias: str, phrase: str) -> bool:
    return _phrase_is_party(phrase) and (
        _party_initials(phrase) == alias or _alias_is_party_stem(alias, phrase)
    )


def _named_party(entity: str) -> bool:
    """A party is a suffixed org or a person with a given-name token.

    Stops defined-term phrases ("Dissenting Shares", "CIC COBRA Amount") from
    counting as parties just because a token is uncommon legal jargon.
    """
    if _ORG_SUFFIX_RE.search(entity):
        return True
    tokens = [t.strip(".,'") for t in entity.split() if t.strip(".,'")]
    return any(t.lower() in _GIVEN_NAMES for t in tokens)


_SPELLED_AMOUNT_WORDS = frozenset(
    "one two three four five six seven eight nine ten eleven twelve "
    "twenty thirty forty fifty sixty seventy eighty ninety "
    "hundred thousand million billion dollars dollar".split()
)


def _is_spelled_amount(candidate: str) -> bool:
    """'Two Million Dollars' before '($2,000,000)' is an insurance limit, not a party."""
    tokens = [token.strip(".,").lower() for token in candidate.split() if token.strip(".,")]
    return len(tokens) >= 2 and all(token in _SPELLED_AMOUNT_WORDS for token in tokens)


def _is_boilerplate_party(candidate: str) -> bool:
    """Stopword check that tolerates a leading determiner — "The Whitford
    Family Trust" is a real party, "the Effective Date" is boilerplate."""
    tokens = candidate.split()
    if tokens and tokens[0].lower() == "the":
        tokens = tokens[1:]
    if not tokens:
        return True
    if _ORG_SUFFIX_RE.search(candidate):
        tokens = [token for token in tokens if token.lower().strip(".,'") not in _ORG_SUFFIX_WORDS]
    return _is_stopword_name(" ".join(tokens))


def _trim_party(text: str, start: int, end: int) -> tuple[int, int]:
    """Drop trailing lowercase connectors a greedy party match swallowed."""
    while True:
        span = text[start:end].rstrip()
        end = start + len(span)
        tokens = span.split()
        if len(tokens) <= 1 or tokens[-1] not in ("of", "de", "van", "der", "und", "and", "&"):
            return start, end
        end = start + len(span[: span.rfind(tokens[-1])].rstrip())


def _has_between_anchor(text: str, start: int) -> bool:
    """A second-party shape is valid only inside an actual between clause."""
    paragraph_start = text.rfind("\n\n", 0, start) + 2
    return text.rfind("between", paragraph_start, start) >= 0


class StructureDetector:
    name = "structure"

    def detect(self, text: str) -> list[TextSpan]:
        out: list[TextSpan] = []

        for m in _PREAMBLE_RE.finditer(text):
            group = next(i for i in (1, 2, 3) if m.group(i))
            if group == 3 and not _has_between_anchor(text, m.start()):
                continue
            start, end = _trim_party(text, *m.span(group))
            candidate = text[start:end]
            if "\f" in candidate or _is_boilerplate_party(candidate) or _is_spelled_amount(candidate):
                continue
            # A lone Roman numeral is an article/section reference ("Articles IV,
            # V and VI"), not a party — the preamble path skips the common-word
            # filter, so exclude this collision shape explicitly.
            if " " not in candidate and _ROMAN_RE.match(candidate):
                continue
            # "between Parent and the Rights Agent" is a defined-term use, not
            # a party name. A one-token preamble hit must be a given name —
            # distinctive coins like "Nashville" are cities in "City, State".
            if " " not in candidate and candidate.lower() not in _GIVEN_NAMES:
                continue
            # NB: no common-word filter on preamble parties — the preamble
            # context ("by and between X and Y") IS the precision signal, so a
            # dictionary-word party ("The Whitford Family Trust", "Acme") is
            # kept here even though its tokens are common.
            out.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=candidate,
                    category=_party_category(candidate),
                    confidence=0.9,
                    sources=[Source.STRUCTURE],
                )
            )

        for m in _PREAMBLE_ADDRESS_RE.finditer(text):
            if not _has_between_anchor(text, m.start()):
                continue
            for group in (1, 2):
                if not m.group(group):
                    continue
                start, end = _trim_party(text, *m.span(group))
                candidate = text[start:end]
                if "\f" in candidate or _is_boilerplate_party(candidate) or _is_spelled_amount(candidate):
                    continue
                if " " not in candidate and candidate.lower() not in _GIVEN_NAMES:
                    continue
                out.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=candidate,
                        category=_party_category(candidate),
                        confidence=0.9,
                        sources=[Source.STRUCTURE],
                    )
                )
            raw_start, raw_end = m.span(3)
            raw = text[raw_start:raw_end]
            lead = len(raw) - len(raw.lstrip())
            trimmed = raw.strip()
            if trimmed and "\f" not in trimmed:
                addr_start = raw_start + lead
                addr_end = addr_start + len(trimmed)
                out.append(
                    TextSpan(
                        start=addr_start,
                        end=addr_end,
                        text=text[addr_start:addr_end],
                        category=Category.ADDRESS,
                        confidence=0.9,
                        sources=[Source.STRUCTURE],
                    )
                )

        for m in _ALIAS_RE.finditer(text):
            entity_start, entity_end = _trim_party(text, *m.span(1))
            # "Debtor Studio V Plus": the role word is not part of the name.
            role = re.match(r"(?:Debtor|Creditor|Lender|Borrower|Lessor|Lessee|Seller|Buyer|Purchaser)\s+",
                            text[entity_start:entity_end])
            if role and entity_end - entity_start - role.end() >= 2:
                entity_start += role.end()
            entity = text[entity_start:entity_end]
            alias = m.group(2).strip()
            # A one-letter alias ("“B”", Party "A") is how translated Korean
            # contracts define 갑/을; it marks a party on its own.
            letter_party = bool(re.fullmatch(r"(?:Party\s+)?[A-Z]", alias)) and len(entity.split()) >= 2
            # The alias is meaningful only when it names a real party — gate on
            # the ENTITY being distinctive (a suffixed org or a non-common
            # name), not on the alias word. So "Acme Holdings LLC (\"Acme\")"
            # keeps the common-word alias "Acme", while a concept defined-term
            # 'Deliverables (the "Work Product")' is dropped (entity not a party).
            entity_is_party = (
                "\f" not in entity
                and not _is_boilerplate_party(entity)
                and not _suffix_only_party(entity)
                and (letter_party or (_named_party(entity) and looks_distinctive(entity)))
            )
            if entity_is_party:
                category = _party_category(entity)
                if letter_party and category is Category.PERSON and not _letter_party_is_person(entity):
                    category = Category.ORG
                out.append(
                    TextSpan(
                        start=entity_start,
                        end=entity_end,
                        text=entity,
                        category=category,
                        confidence=0.9,
                        sources=[Source.STRUCTURE],
                    )
                )
            # An explicitly parenthesised alias is a defined short-name. Keep
            # a distinctive coined word, a short ALL-CAPS party initialism
            # ("KLP"), or a stem of the party ("Acme" from "Acme Holdings
            # LLC"). A common-word role ("Parent", "Shares") is not a name
            # even when the entity itself is a real party.
            alias_is_acronym = (
                alias.isupper()
                and alias.isalpha()
                and 2 <= len(alias) <= 6
                and alias not in _DOC_ACRONYMS
            )
            if alias in _DOC_ACRONYMS or alias.lower() in _NAME_STOPWORDS or _is_stopword_name(alias):
                continue
            if alias_is_acronym or _alias_is_party_stem(alias, entity):
                # A coined quote beside a real party stays ("KDK" after
                # Korea Land Partners). A quote that is only the statute
                # word ("FCPA") does not. A suffix-only grab ("N.A.") still
                # counts when the name in front of the comma is that party.
                if alias_is_acronym and not entity_is_party:
                    paren = text.rfind("(", 0, m.start(2))
                    phrase = _phrase_before(text, paren if paren >= 0 else m.start())
                    if not _acronym_matches_phrase(alias, phrase):
                        continue
                a_start, a_end = m.span(2)
                # A coined ALL-CAPS initialism ("KDK", "SML") names a company;
                # otherwise the alias inherits the entity's category.
                alias_category = (
                    Category.ORG if alias_is_acronym else _party_category(entity)
                )
                out.append(
                    TextSpan(
                        start=a_start,
                        end=a_end,
                        text=alias,
                        category=alias_category,
                        confidence=0.85,
                        sources=[Source.STRUCTURE],
                    )
                )
        for definition in _DEFINITION_MEANS_RE.finditer(text):
            company = _DEFINITION_ORG_RE.match(text, definition.end())
            if company is None or "\f" in definition.group(0):
                continue
            alias = " ".join(definition.group(1).split())
            entity = company.group(1)
            # A name defined as its legal company is not an ordinary defined term.
            if (_is_stopword_name(alias) or alias in _DOC_ACRONYMS
                    or not _phrase_is_party(entity)
                    or not " ".join(entity.replace(",", " ").split()).casefold().startswith(alias.casefold() + " ")):
                continue
            start, end = definition.span(1)
            out.append(TextSpan(start=start, end=end, text=text[start:end],
                                category=Category.ORG, confidence=.9, sources=[Source.STRUCTURE]))

        parties = [
            span.text
            for span in out
            if span.category in (Category.PERSON, Category.ORG)
        ]
        for m in _ACRONYM_ALIAS_RE.finditer(text):
            alias = m.group(1)
            if alias in _DOC_ACRONYMS or alias.lower() in _NAME_STOPWORDS:
                continue
            phrase = _phrase_before(text, m.start())
            if not _acronym_names_party(alias, parties) and not _acronym_matches_phrase(
                alias, phrase
            ):
                continue
            a_start, a_end = m.span(1)
            out.append(
                TextSpan(
                    start=a_start,
                    end=a_end,
                    text=alias,
                    category=Category.ORG,
                    confidence=0.8,
                    sources=[Source.STRUCTURE],
                )
            )

        emitted = {(s.start, s.end) for s in out}
        for m in _QUOTED_ALIAS_RE.finditer(text):
            a_start, a_end = m.span(1)
            alias = m.group(1).strip()
            if (a_start, a_end) in emitted or "\f" in alias:
                continue
            if (alias in _DOC_ACRONYMS or alias.lower() in _NAME_STOPWORDS
                    or (not alias.isupper() and _is_stopword_name(alias))):
                continue
            party = _clause_party_for_alias(text, m.start(), alias)
            if party is None:
                continue
            out.append(TextSpan(start=a_start, end=a_end, text=alias, category=Category.ORG,
                                confidence=0.85, sources=[Source.STRUCTURE]))
            emitted.add((a_start, a_end))

        for m in _QUOTED_FACILITY_RE.finditer(text):
            start, end = m.span(1)
            if "\f" in text[start:end] or _is_stopword_name(text[start:end]):
                continue
            out.append(TextSpan(start=start, end=end, text=text[start:end], category=Category.ORG,
                                confidence=0.85, sources=[Source.STRUCTURE]))

        for m in _OFFICE_ADDRESS_RE.finditer(text):
            start, end = m.span(1)
            raw = text[start:end].rstrip(" \t,.")
            end = start + len(raw)
            if "\f" in raw or not re.search(r"\d", raw) or len(raw) < 8:
                continue
            out.append(TextSpan(start=start, end=end, text=raw, category=Category.ADDRESS,
                                confidence=0.85, sources=[Source.STRUCTURE]))

        for m in _CAPTION_RE.finditer(text):
            for group in (1, 2):
                start, end = _trim_party(text, *m.span(group))
                candidate = text[start:end]
                if "\f" in candidate or _is_boilerplate_party(candidate) or _is_spelled_amount(candidate):
                    continue
                if " " not in candidate and _ROMAN_RE.match(candidate):
                    continue
                out.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=candidate,
                        category=_party_category(candidate),
                        confidence=0.8,
                        sources=[Source.STRUCTURE],
                    )
                )

        for pattern in (_JURISDICTION_RE, _VENUE_AFTER_PLACE_RE):
            for m in pattern.finditer(text):
                start, end = m.span(1)
                place = text[start:end]
                if "\f" in place:
                    continue
                if re.search(rf"\b(?:{_ORG_SUFFIX})\.?$", place):
                    continue
                out.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=place,
                        category=Category.JURISDICTION,
                        confidence=0.85,
                        sources=[Source.STRUCTURE],
                    )
                )
        for m in _INCORPORATION_STATE_RE.finditer(text):
            start, end = m.span(1)
            place = text[start:end]
            if "\f" in place or place.casefold() not in _US_STATE_NAMES:
                continue
            out.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=place,
                    category=Category.JURISDICTION,
                    confidence=0.85,
                    sources=[Source.STRUCTURE],
                )
            )
        return out


# --- D9 defined-term policy (document-redactor parity) -----------------------
# Labels extracted from definition sections must not be re-flagged by NER,
# regex heuristics, or propagation unless structure/watchlist/search seeded them.

_DEFINITION_MEANS_RE = re.compile(
    r'["“]([^"”]{1,80})["”]\s+(?:means|shall\s+mean)\b',
    re.IGNORECASE,
)
_DEFINITION_ORG_RE = re.compile(
    rf"[ \t\n]*({_ORG_TOKEN}(?:{_ORG_GAP}{_ORG_TOKEN}){{0,4}}"
    rf"(?:,{_ORG_GAP}|{_ORG_GAP})(?:{_ORG_SUFFIX})\.?)(?=\s|$|[,;:)])"
)
_DEFINITION_PERSON_RE = re.compile(
    rf"[ \t\n]*(?:(?i:the[ \t]+individual|Mr\.?|Mrs\.?|Ms\.?|Dr\.?)"
    rf"[ \t]+)?({_PARTY})"
)
_HEREINAFTER_RE = re.compile(
    r'(?:hereinafter|이하)\s+["“]([^"”]{1,80})["”]',
    re.IGNORECASE,
)
_KOREAN_DEFINITION_RE = re.compile(
    r'["“]([^"”\f]{1,80})["”][ \t\r\n]*(?:이)?라[ \t\r\n]*함은'
)
_ROLE_ALIAS_RE = re.compile(
    r'\(\s*(?:the\s+)?["“]([A-Za-z][^"”]{0,60})["”]\s*\)',
)


def _entity_is_party(text: str, entity_start: int, entity_end: int) -> bool:
    entity = text[entity_start:entity_end]
    return (
        "\f" not in entity
        and not _is_boilerplate_party(entity)
        and not _suffix_only_party(entity)
        and _named_party(entity)
        and looks_distinctive(entity)
    )


def collect_defined_term_labels(text: str) -> frozenset[str]:
    """Non-party defined-term labels — suppress as NER/heuristic targets."""
    from redactor.detection.korean import (
        _BILINGUAL_LEGAL_PAIRS, _KOREAN_PERSON_COMMON_WORDS, _KOREAN_ROLE_ALIASES,
    )

    legal_terms = {hangul for hangul, _ in _BILINGUAL_LEGAL_PAIRS} | _KOREAN_PERSON_COMMON_WORDS | _KOREAN_ROLE_ALIASES
    labels: set[str] = set()
    for pat in (_DEFINITION_MEANS_RE, _HEREINAFTER_RE, _KOREAN_DEFINITION_RE):
        for m in pat.finditer(text):
            label = " ".join(m.group(1).split())
            if pat is _KOREAN_DEFINITION_RE:
                compact = "".join(label.split())
                if compact not in legal_terms and compact.removesuffix("들") not in legal_terms:
                    continue
            if pat is _DEFINITION_MEANS_RE:
                person = _DEFINITION_PERSON_RE.match(text, m.end())
                if (person and _party_category(person.group(1)) is Category.PERSON
                        and _phrase_is_party(person.group(1))
                        and not re.search(r"['’]s\b", person.group(1), re.IGNORECASE)
                        and not _is_stopword_name(label)
                        and _alias_is_party_stem(label, person.group(1))):
                    continue
            if label and not _named_party(label):
                labels.add(label)
    for m in _ALIAS_RE.finditer(text):
        entity_start, entity_end = _trim_party(text, *m.span(1))
        if _entity_is_party(text, entity_start, entity_end):
            continue
        alias = " ".join(m.group(2).split())
        if alias:
            labels.add(alias)
    for m in _ROLE_ALIAS_RE.finditer(text):
        label = m.group(1).strip()
        if label.lower() in _NAME_STOPWORDS or not looks_distinctive(label):
            labels.add(label)
    return frozenset(labels)
