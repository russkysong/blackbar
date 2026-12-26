"""Shared precision filter: tell a distinctive entity name apart from a
common-word defined term or section heading.

Real contracts are dense with Title-Case defined terms ("Work Product",
"Confidentiality Obligations") and ALL-CAPS headings ("DELIVERABLES",
"NON-COMPETE") that the NER and structure layers mistake for names. The
distinguishing signal: a real name/org has at least one *distinctive* token —
a known given name, a corporate suffix, or a token that is not common English
(a rare surname or coined org like "Vossberg", "Initech"). A phrase whose
every token is a common English word is a defined term / heading, not an
entity — including ALL-CAPS headings ("DELIVERABLES"). ALL-CAPS letterhead
names still count because the token test is case-folded.

The common-word set is materialized from spaCy's vocabulary and shipped gzipped, so this filter works
in every detection mode without loading spaCy.
"""

from __future__ import annotations

import gzip
import re
from functools import lru_cache
from pathlib import Path

from redactor.detection.patterns import _GIVEN_NAMES, _ORG_SUFFIX_WORDS, _is_stopword_name, _trailing_org_name

_DATA = Path(__file__).parent / "data" / "common_words.txt.gz"
_WORD_RE = re.compile(r"[a-z]+")

# Market, statute, and form acronyms. They are not coined organization names.
# LLC / INC / LTD stay distinctive through _ORG_SUFFIX_WORDS.
_DOC_ACRONYMS = frozenset(
    "MSA NDA SOW SLA MOU LOI RFP DPA BAA EULA POC IP IT PDF ITAR "
    "CEO CFO COO CLO SEC IRS FDA EMA GAAP ERISA HIPAA SOX "
    "COBRA ADEA FICA DGCL SOFR RFR LLC INC LTD".split()
)

_ORDINARY_COMPOUNDS = frozenset({"childcare", "majeure"})


@lru_cache(maxsize=1)
def _common_words() -> frozenset[str]:
    with gzip.open(_DATA, "rt", encoding="utf-8") as f:
        return frozenset(line.strip() for line in f if line.strip())


def _is_common(token: str, common: frozenset[str]) -> bool:
    """A token is a common English word if it (or its singular form) is in the
    dictionary — the wordlist is mostly base forms, so de-pluralize plurals
    ("industries"->"industry", "services"->"service", "obligations"->...).

    Also de-verbalize gerunds ("-ing" -> base: "remaining"->"remain",
    "funding"->"fund", "pricing"->"price") so Title-Case section headings
    that are deverbal nouns read as common, not distinctive. Note a standalone
    "-ing" surname NER-tagged alone (e.g. "Browning") would also read common
    here — but multi-word names survive via _GIVEN_NAMES (a given-name token
    keeps the span distinctive), and structure/preamble + human review are
    backstops for lone surnames."""
    if token in _ORDINARY_COMPOUNDS or token in common:
        return True
    if token.endswith("ies") and token[:-3] + "y" in common:
        return True
    if token.endswith("es") and (token[:-2] in common or token[:-1] in common):
        return True
    if token.endswith("s") and token[:-1] in common:
        return True
    if token.endswith("ing"):
        stem = token[:-3]
        # English gerund morphology: plain (remain->remaining) and silent-e drop
        # (price->pricing) cover most deverbal nouns. The doubled-consonant form
        # (ship->shipping, run->running) recovers the base only when the two chars
        # before "-ing" are the same consonant — ungated, "keating"[:-4]="kea" and
        # "goldring"[:-4]="gold" would false-match and drop real surnames/orgs.
        if stem in common or stem + "e" in common:
            return True
        if (
            len(token) >= 5
            and token[-5] == token[-4]
            and token[-4] not in "aeiou"
            and token[:-4] in common
        ):
            return True
    # Past participles ("secured" -> "secure", "implied" -> "imply"). The
    # wordlist stores base verbs, so without this a Title-Case "Secured" or
    # an all-caps "IMPLIED" reads as a coined org. Short tokens ("Reed") stay.
    if len(token) >= 5 and token.endswith("ied"):
        stem = token[:-3] + "y"
        if stem in common:
            return True
    if len(token) >= 5 and token.endswith("ed"):
        stem = token[:-2]
        if stem in common or stem + "e" in common:
            return True
        if (
            len(stem) >= 2
            and stem[-1] == stem[-2]
            and stem[-1] not in "aeiou"
            and stem[:-1] in common
        ):
            return True
    return False


def _has_non_latin_letter(text: str) -> bool:
    """A letter outside the ASCII Latin range — CJK, Cyrillic, Arabic, or an
    accented Latin letter (ë, ç) common in non-English names/orgs."""
    return any(ch.isalpha() and not ("a" <= ch.lower() <= "z") for ch in text)


def model_person_name(surface: str) -> bool:
    """Validate the shape of a typed PERSON proposal, without guessing its role phrase."""
    tokens = surface.split()
    return (not any(ch in surface for ch in "\n\r\f") and 2 <= len(tokens) <= 4
            and not _is_stopword_name(surface)
            and all(re.fullmatch(r"[A-Z](?:[a-z]+|\.)(?:[-'][A-Z]?[a-z]+)*", t) for t in tokens))


def person_name_in_context(text: str, start: int, end: int) -> bool:
    """Keep model-backed dictionary names with person-role, action or signature evidence."""
    surface = text[start:end]
    tokens = surface.split()
    korean_name = re.fullmatch(r"[가-힣]{3,4}", "".join(surface.split()))
    if not korean_name and (not 2 <= len(tokens) <= 4 or _is_stopword_name(surface)
            or any(not re.fullmatch(r"[A-Z](?:[a-z]+|\.)(?:[-'][A-Z]?[a-z]+)*", t) for t in tokens)):
        return False
    if korean_name:
        from redactor.detection.korean import has_korean_person_context

        if has_korean_person_context(text, start, end):
            return True
    before = text[max(0, start - 120):start].rsplit("\f", 1)[-1]
    if re.search(
        r"(?:\b(?:name|contact|reviewer|counsel|attorney|representative|signatory|witness|signed)"
        r"|성명|담당자|서명)\s*:\s*[A-Za-z가-힣.,; \t]*$|\b(?:Mr|Mrs|Ms|Dr)\.\s*$",
        before, re.IGNORECASE,
    ):
        return True
    if re.search(
        r"\b(?:counsel|witness|reviewer|adviser|agent|representative|signatory|signed|reviewed|"
        r"certification|acknowledgement|notice|copy|copies|appoints|retains|designates)(?:\s+(?:by|to|for))?\s*[:：]?\s*$"
        r"|\b(?:forwarded|delivered|sent)\s+(?:[^.;:\n]{0,60}\s+)?to\s*$"
        r"|(?:수권\s*대리인|입회인|검토인|확인\s*담당자|증인)\s*[:：]\s*$",
        before, re.IGNORECASE,
    ):
        return True
    after = text[end:end + 120].split("\f", 1)[0]
    if re.match(r"(?:에게|은|는|이|가|의)[ \t]+(?:전달|교부|서명|검토|입회|확인|증명|작성|보관|인도)", after):
        return True
    if re.match(r"\s+(?:signed|reviewed|represents|witnessed|records|certifies|approved|confirms|maintains)\b",
                after, re.IGNORECASE):
        return True
    if re.search(r"\s[—–-]\s*$", before) and _trailing_org_name(before.split("\n")[-1].rstrip(" \t—–-")):
        return True
    return bool((start == 0 or text[start - 1] == "\n") and re.match(r"[ \t]*\n", after)
                and _trailing_org_name(after.lstrip().split("\n")[0]))


def looks_distinctive(text: str) -> bool:
    """True when `text` looks like a real name/org rather than a common-word
    defined term or heading. Recall-leaning: keeps anything with a distinctive
    token (a given name, a corporate suffix, or a non-dictionary word like a
    surname / coined org); drops only all-common-word phrases, including
    ALL-CAPS headings made of dictionary words."""
    stripped = text.strip()
    if not stripped:
        return False
    # Non-Latin-script spans (Korean/Japanese names, Cyrillic, accented Latin)
    # can't be judged against the English dictionary — the [a-z] subtokenizer
    # below returns nothing for pure-CJK and would drop every real foreign
    # name/org. Treat the presence of a non-Latin letter as distinctive (B-010);
    # the English path is unchanged because pure-ASCII text has none.
    if _has_non_latin_letter(stripped):
        return True
    common = _common_words()
    # Ignore short connector words ("of", "to", "by") — they are not in the
    # base dictionary and would otherwise read as "distinctive".
    subtokens = [t for t in _WORD_RE.findall(stripped.lower()) if len(t) >= 3]
    # Dotted legal-form suffixes ("N.V.", "N.A.", "L.L.C.") split into
    # one-letter tokens under _WORD_RE and would miss the suffix list.
    dotted = [
        t.lower().replace(".", "")
        for t in re.findall(r"\b[A-Za-z](?:\.[A-Za-z])+\.?", stripped)
    ]
    if any(t in _ORG_SUFFIX_WORDS for t in dotted):
        return True
    if not subtokens:
        return False
    return any(
        t in _GIVEN_NAMES
        or t in _ORG_SUFFIX_WORDS
        or (not _is_common(t, common) and t.upper() not in _DOC_ACRONYMS)
        for t in subtokens
    )
