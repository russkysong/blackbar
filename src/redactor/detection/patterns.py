"""Layer A: deterministic regex recognizers over the canonical document string.

Ported and hardened from the previous implementation's post-audit patterns
(local/task1 src/ai_redactor/core/pdf_redaction.py), rewritten to be
offset-based: every result indexes into the canonical text, one TextSpan per
occurrence. Design rules carried over:

- Capitalization-dependent patterns are CASE-SENSITIVE (a global IGNORECASE
  once made "[A-Z]" match connector words).
- No bare-number "amount" pattern; money needs a currency symbol/code or an
  explicit money label.
- Multi-word entity tokens may be separated by space or newline (canonical
  line wraps) but never form feed (page breaks).

Over-detection is the safe direction — review trims false positives; the
precision floor (≥0.70) is enforced by the eval harness.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from redactor.detection import checksums
from redactor.models import Category, Source, TextSpan

# Separator between tokens of one entity: space or line wrap, never a page break.
_WS = r"[ \t\n]"
# Org names may wrap once ("Maritime\\nLogistics") but must not jump a blank
# line into the next paragraph ("WARRANTIES OF THE COMPANY\\n\\nThe Company").
_ORG_GAP = r"(?:[ \t]+|[ \t]*\n[ \t]*)"

# Professional suffix kept with the person so redaction does not leave "M.D.".
_CREDENTIAL = r"(?:M\.D\.|Ph\.D\.|Ed\.D\.|J\.D\.|Esq\.|Jr\.|Sr\.|II|III|IV)"

# A capitalized personal name: first word, then up to 3 middle initials/words,
# optionally a professional suffix ("Michael Severino, M.D.").
# Common Korean surnames as romanized in contracts and passports.
_KO_ROMAN_SURNAME = (
    r"Kim|Gim|Lee|Yi|Rhee|Park|Pak|Bak|Choi|Choe|Jung|Jeong|Chung|Kang|Cho|Jo|"
    r"Yoon|Yun|Jang|Chang|Lim|Im|Han|Oh|Seo|Suh|Shin|Sin|Kwon|Hwang|Ahn|An|"
    r"Song|Jeon|Jun|Hong|Yoo|Yu|Ko|Go|Moon|Mun|Yang|Son|Bae|Baek|Paik|Heo|Huh|"
    r"Nam|Noh|Roh|Ha|Kwak|Sung|Cha|Joo|Ju|Woo|Koo|Gu|Min|Jin|Ryu|Yoo|Na|Byun|"
    r"Hyun|Hyeon|Seong|Sohn|Uhm|Eom|Won|Chae|Cheon|Bang|Gong|Kong|Pyo|Myung|Ban|Wang|"
    r"Yook|Yuk|Maeng|Tak|Seol|Yeon|Seok|Hur|Kook|Ok|Bong|Ji|Gi|Ki|Do|Ma"
)

# Romanized Korean given names keep a lowercase second syllable ("Min-ji").
_NAME = (
    rf"[A-Z][a-z]+(?:-[A-Za-z][a-z]+)?(?:{_WS}+(?:[A-Z]\.|[A-Z][a-z]+(?:-[A-Za-z][a-z]+)?)){{0,3}}"
    rf"(?:,{_WS}*{_CREDENTIAL})?"
)

_STREET = (
    r"Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Way|"
    r"Court|Ct|Place|Pl|Terrace|Terr|Circle|Cir|Square|Sq|Parkway|Pkwy|"
    r"Highway|Hwy|Trail|Trl|Plaza|Row|Crescent|Circuit|Close|Mews"
)
# After the street type: "21 Platform Way South", "100 Main Street NE".
_DIRECTIONAL = (
    r"Northeast|Northwest|Southeast|Southwest|"
    r"North|South|East|West|"
    r"NE|NW|SE|SW|N|S|E|W"
)

# Scale word after a figure ("1.2 billion", "3.5 mn"); case-insensitive.
_SCALE = r"(?:[ \t]?(?i:thousand|million|billion|trillion|bn|mn)\b)"

_ORG_SUFFIX = (
    r"Corporation|Corp|Company|Co|LLC|L\.L\.C\.|Inc|Incorporated|"
    r"Pte\.?[ \t\n]+Ltd|Ltd|Limited|"
    r"LLP|LP|PLC|GmbH|S\.A\.|SA|N\.V\.|B\.V\.|N\.A\.|K\.K\.|OOO|AG|"
    r"Partners|Group|Holdings"
)

# Suffix words too common to anchor a match alone ("Master Services") — they
# only count with 2+ preceding capitalized tokens, and for classifying an
# already-found party span as org rather than person.
_ORG_WEAK_SUFFIX = r"Trust|Bank|Services|Center|Centre|Foundation|Association|Fund"

# Org token: capitalized word (digits/&/'-/hyphen allowed inside) or a bare "&".
# No "." — a trailing period ends a sentence/heading ("Engagement.", "Compensation.")
# and would bridge the org-suffix rule across a sentence boundary into "The Company".
# Dotted forms (L.L.C., S.A., N.V.) live in _ORG_SUFFIX, not here.
# "C&T", "AT&T", "P&G": an inner ampersand joins capitals inside one token.
_ORG_TOKEN = r"(?:[A-Z][A-Za-z0-9'\-]*(?:&[A-Z][A-Za-z0-9'\-]*)*|&)"

# Address building blocks.
_UNIT = rf"(?:Suite|Ste\.?|Apartment|Apt\.?|Unit|Level|Floor|Fl\.?(?![a-z])|#){_WS}?[0-9A-Za-z-]+"
_STREET_LINE = (
    # An abbreviated directional may lead the street name ("2350 N. Sam Houston Parkway").
    # The end of a phone number on the line above is not a house number.
    rf"(?<![\d-])(?!\d{{3}}-\d{{4}}[ \t]*\r?\n)"
    rf"\d{{1,5}}(?:-\d{{1,5}})?(?:{_WS}+(?:N|S|E|W|NE|NW|SE|SW)\.)?(?:{_WS}+(?:St\.(?={_WS}+[A-Z])|[A-Z][A-Za-z]*(?:['’][a-z]{{1,2}}\b)?)){{1,5}}"
    # The abbreviation's full stop may sit before the directional ("Ave. NW").
    # After that full stop only a short directional counts: "St. North of
    # the river" starts a new sentence.
    rf"{_WS}+(?:{_STREET})\b(?:{_WS}+(?:{_DIRECTIONAL})\b|\.{_WS}+(?:NE|NW|SE|SW|N|S|E|W)\b)?"
)
# A numbered highway as the street ("3101 S. US-1", "1200 State Road 7").
# It counts only with a place after it, so "Section 12 Highway 5" is not one.
_HIGHWAY_LINE = (
    rf"\d{{1,5}}(?:{_WS}+(?:N|S|E|W|NE|NW|SE|SW)\.?)?{_WS}+"
    # A bare "US"/"SR"/"I" needs its hyphen, so a reporter citation
    # ("410 U.S. 113") is never read as a road.
    rf"(?:(?:US|SR|CR|FM|I)-|(?:(?:U\.S\.|US|State|County){_WS}+)?"
    rf"(?:Interstate|Route|Rte\.?|Highway|Hwy\.?|Road){_WS}+)\d{{1,4}}[A-Z]?\b"
)
# Premises before the street: a flat, block or floor, or a named building
# ("Unit 1407, Block C, Harbour Crest Estate, 9 Kingfisher Road", "18/F, Yuen Shun
# Industrial Building, 16 Yuen Shun Circuit").
_PREMISE = (
    rf"(?:{_UNIT}|(?:Block|Blk|Flat|Room|Rm|Tower)\.?{_WS}+[0-9A-Za-z-]+|(?:\d{{1,3}}|G|LG|UG)/F"
    rf"|[A-Z][A-Za-z'-]*(?:{_WS}+[A-Z][A-Za-z'-]*){{0,3}}{_WS}+"
    rf"(?:Building|Bldg\.?|Estate|Tower|Centre|Center|House|Mansion|Plaza|Court|Gardens?)"
    rf"(?:{_WS}+(?:One|Two|Three|Four|[A-Z]|\d{{1,2}}))?)"
)
_PO_BOX = rf"P\.?O\.?{_WS}*Box{_WS}+\d+"
# A place word keeps a period only as a short abbreviation ("Ft. Pierce",
# "U.K."), so a sentence-ending "Hong Kong." stops before its full stop.
_PLACE_WORD = r"(?!(?:The|This|These|Each|Any|All|If|And|Or|In|No)\b)(?:[A-Z][a-z]{0,2}\.|[A-Z](?:\.[A-Z])+\.?|[A-Z][A-Za-z-]*)"
_CITY_TAIL = rf"(?:\.?,{_WS}*(?:{_UNIT}|(?:Flat|Room|Rm|Block){_WS}+[0-9]{{1,4}}[A-Za-z]?\b|{_PLACE_WORD}(?:{_WS}+{_PLACE_WORD}){{0,3}}))*"
# A country closes the address only as a comma continuation of a postal code.
_US_COUNTRY = rf"(?:,{_WS}*(?:USA|U\.S\.A\.|United{_WS}+States(?:{_WS}+of{_WS}+America)?)(?![A-Za-z]))"
_UK_COUNTRY = rf"(?:,{_WS}*(?:United{_WS}+Kingdom|UK|England|Scotland|Wales)(?![A-Za-z]))"
# A US city line under the street line, blank lines allowed between
# ("1320 Pearl Street\n\nSanta Monica, CA 90405"). It also anchors a street
# line that has no street-type word ("3114 Pittsburg\nHouston, Texas 77005").
# A bare page number from a PDF page break may sit between the two lines
# ("520 Carpenter Lane\n\n12\n\nPhiladelphia, PA 19119").
_LINE_GAP = r"[ \t]*\r?\n(?:\s{0,12}?(?:Page[ \t]+)?[-–]?[ \t]*\d{1,3}[ \t]*[-–]?[ \t]*\r?\n)?\s{0,12}?"
_US_CITY_LINE = (
    r"[A-Z][A-Za-z.-]*(?:[ \t]+[A-Z][A-Za-z.-]*){0,2}"
    # The comma may be left out before a two-letter state ("Cary NC 27511").
    r"(?:,[ \t]*(?:[A-Z]{2}|[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+)?)|[ \t]+[A-Z]{2})"
    r"[ \t]+\d{5}(?:-\d{4})?(?!\d)"
)
# A unit right after the street, with no comma ("80 E Rich St Suite 500",
# "201 Shannon Oaks Circle – Suite 105", "9 Temasek Boulevard #16-04").
# "First St. Ste 201": the abbreviation's full stop may sit before the unit.
_TRAILING_UNIT = rf"(?:(?:\.?[ \t]+|[ \t]*[–-][ \t]*){_UNIT})?"
# A postal code is whole: five digits (US), six (Singapore, China, India),
# or ZIP+4 — never cut inside a longer number ("679999" is not "67999").
_POSTAL_DIGITS = r"\d{5}(?:\d|-\d{4})?(?!\d)"
_ADDRESS = (
    rf"(?:{_PREMISE},{_WS}*){{0,3}}(?:{_HIGHWAY_LINE}(?=,{_WS}*[A-Z])|{_STREET_LINE}{_TRAILING_UNIT}|{_PO_BOX}){_CITY_TAIL}"
    rf"(?:\.?{_LINE_GAP}{_US_CITY_LINE}{_US_COUNTRY}?|(?:{_WS}+{_POSTAL_DIGITS}{_US_COUNTRY}?)?)"
    rf"|(?!(?:19|20)\d\d\b)\d{{1,5}}(?:[ \t]+[A-Z][A-Za-z]*){{1,3}}(?:,?[ \t]+{_UNIT})?{_LINE_GAP}{_US_CITY_LINE}{_US_COUNTRY}?"
)

# Romanized Korean road addresses need a country anchor, not an English street type.
# A blank line can be a page or section break, so it joins parts only when the
# next part carries a postal code ("Gangnam-gu⏎⏎⏎Seoul 06168, Korea" from
# letterhead paragraphs), never "Seoul⏎⏎South Korea".
_KR_BLANK_TO_POSTAL = r"(?:\r?\n[ \t]*){2,3}(?=[A-Z][A-Za-z-]*(?:[ \t]+[A-Z][A-Za-z-]*){0,2}[ \t]+\d{5}\b)"
_KR_POSTAL_SEP = rf"(?:,[ \t]*(?:\r?\n[ \t]*)?|[ \t]*\r?\n[ \t]*|,?[ \t]*{_KR_BLANK_TO_POSTAL})"
_KR_LOCALITY = r"[A-Z][A-Za-z-]*(?:[ \t]+[A-Z][A-Za-z-]*){0,2}(?:[ \t]+(?:\d{5}|\(\d{5}\)))?"
# Unit, apartment dong-ho or floor before the street, as real leases and SPAs
# write them: "514-502,", "102-107-ho,", "404-ho,", "C-dong, Room 3603 at",
# "9th Fl.,", "40F,".
_KR_UNIT = (
    r"(?:(?i:Unit|Suite|Room|Apt\.?)[ \t]+[0-9A-Za-z-]+"
    r"|\d{1,3}F\.?|\d{1,3}(?:st|nd|rd|th)[ \t]+(?i:Fl\.?|Floor)"
    r"|\d{1,4}-\d{1,4}(?:-ho)?|\d{1,4}-ho|[A-Z]-dong)"
)
_KR_UNIT_SEP = r"(?:,[ \t]*|[ \t]+at[ \t]+)"
_KR_TOWER = (
    rf"{_ORG_TOKEN}(?:[ \t]+{_ORG_TOKEN}){{0,3}}[ \t]+(?i:Tower|Building|Bldg\.?)"
    r"(?:[ \t]+\d{1,2})?"
)
# A plain building name ("Roma Pavillion", "Milbridgehall") counts only right
# after a unit, so a party name before the street is never swallowed.
_KR_PLAIN_BUILDING = r"[A-Z][A-Za-z0-9.-]+(?:[ \t]+[A-Z][A-Za-z0-9.-]+){0,3}"
_KR_LEAD = (
    rf"(?:(?:{_KR_UNIT}{_KR_UNIT_SEP}){{1,2}}(?:{_KR_PLAIN_BUILDING}(?:,[ \t]*|[ \t]*\r?\n[ \t]*))?"
    rf"|(?:(?:{_KR_UNIT}{_KR_UNIT_SEP}){{0,2}}{_KR_TOWER}(?:,[ \t]*|[ \t]*\r?\n[ \t]*)))?"
)
_KR_ROAD = (
    # Building number then road: "112, Yeoksam-ro", "7, Daerim-ro 31-gil";
    # lot number then dong: "1316-5 Seocho-dong", "538-1, Sinwol-dong".
    r"(?:\d{1,5}(?:-\d{1,5})?(?:,[ \t]*|[ \t]+)(?:[A-Z][A-Za-z0-9]*[ \t]+){0,2}"
    r"[A-Za-z][A-Za-z0-9-]*-(?i:daero|ro|gil|dong|ri)"
    r"(?:,?[ \t]+\d{1,4}(?:[ \t]?(?i:beon))?-(?i:gil))?"
    # Road then its gil, no building number: "Unju-ro 30-gil".
    r"|[A-Z][A-Za-z0-9]*-(?i:daero|ro)[ \t]+\d{1,4}(?i:beon)?-gil)"
)
_KR_ROMANIZED_ADDRESS = (
    rf"{_KR_LEAD}{_KR_ROAD}"
    rf"(?:{_KR_POSTAL_SEP}{_KR_LOCALITY}){{1,5}}{_KR_POSTAL_SEP}"
    r"(?i:Republic[ \t]+of[ \t]+Korea|South[ \t]+Korea|Korea)(?:[ \t]+\d{5})?"
    # "(Dogok-dong, Tower Palace Apartment)", "(Yeoksam-dong)"
    # A defined-term label after it ("(“Seller 2”)") is not part of it.
    r"(?:[ \t]*\((?![ \t]*[“\"'])[^()]{1,60}\))?"
)

# Non-US addresses, anchored on the national postal-code shape (the reliable
# end-of-address signal when there is no US street-type word or ZIP):
# UK "Unit 7, Calder Business Park, Wakefield WF4 3FL"; DE "Hansaallee 247,
# 40549 Duesseldorf"; JP "2-4-9 Marunouchi, Chiyoda-ku, Tokyo 100-0005";
# RU "24 Naberezhnaya Tarasa Shevchenko, Moscow 121151".
_UK_POSTCODE = rf"[A-Z]{{1,2}}\d[0-9A-Z]?{_WS}+\d[A-Z]{{2}}"
_INTL_SEG = (
    rf"(?:(?:Flat|Unit|Suite|Apt\.?|Apartment|Room){_WS}+[0-9A-Za-z-]+"
    rf"|\d{{1,4}}(?:-\d{{1,4}})?(?:{_WS}+[A-Z][A-Za-z'-]+){{1,4}}"
    rf"|[A-Z][A-Za-z'-]+(?:{_WS}+[A-Z][A-Za-z'-]+){{0,3}})"
)

# Identifier labels and codes. The capture includes the label — "Matter No.
# ACM-2025-0042" is sensitive as a whole.
_ID_LABEL = (
    rf"(?:Matter|Case|Engagement|Lease|Account|Employee|Contract|Invoice|File|"
    rf"Docket|Loan|Client|Purchase{_WS}Order)"
    rf"(?:{_WS}+\(?(?:No\.?|Number|ID|Ref\.?|Reference|Series))?"
)
_ID_CODE = r"[A-Z0-9]+(?:-[A-Z0-9]+)+"

_MONTH = (
    r"January|February|March|April|May|June|July|August|September|October|"
    r"November|December"
)


def _year_range_ok(text: str) -> bool:
    """A year range is two calendar years. A file version such as 4893-7712 is not."""
    years = [int(year) for year in re.findall(r"\d{4}", text)]
    return len(years) == 2 and all(1800 <= year <= 2200 for year in years)


def _labeled_person_ok(text: str) -> bool:
    """A label cue must introduce a real name, not the label word itself.

    "Name: Henrietta Boateng" stays. "Name:", "By:", and "Attn: Ready" do not.
    """
    from redactor.detection.precision import looks_distinctive

    return bool(text.strip()) and looks_distinctive(text) and not _is_stopword_name(text)


# Detection tiers (maps to engine modes in build_engine):
#   regex          — Conservative: patterns + structure only
#   deterministic  — Standard (default): + NER
#   enhanced       — Deep Scan: + optional local semantic detectors
_DETECTION_LEVELS = frozenset({"regex", "deterministic", "enhanced"})


@dataclass(frozen=True)
class _Rule:
    id: str
    pattern: re.Pattern
    category: Category
    group: int = 1
    confidence: float = 0.95
    validator: Callable[[str], bool] | None = None
    levels: frozenset[str] = _DETECTION_LEVELS


_KO_SYLLABLE = re.compile(
    r"(?:kk|tt|pp|ss|jj|ch|[bdghjkmnprstwy])?"
    r"(?:yae|yeo|wae|ae|ya|eo|ye|wa|oe|yo|wo|we|wi|yu|eu|ui|oo|ee|ou|a|e|i|o|u)"
    r"(?:ng|n|k|l|m|p|t)?"
)
_KO_TWO_SYLLABLES = re.compile(f"(?:{_KO_SYLLABLE.pattern}){{2}}")
# English prefixes that also fit the syllable shape ("Re-run", "Co-op").
_EN_HYPHEN_PREFIXES = frozenset({"re", "co", "pre", "non", "de", "un", "sub", "pro", "bi", "mid"})


def _korean_given_name_ok(s: str) -> bool:
    """The hyphenated token reads as two romanized Korean syllables."""
    given = next(t for t in s.split() if "-" in t)
    first, second = given.lower().split("-", 1)
    return (
        first not in _EN_HYPHEN_PREFIXES
        and bool(_KO_SYLLABLE.fullmatch(first))
        and bool(_KO_SYLLABLE.fullmatch(second))
    )


def _korean_two_syllables(word: str) -> bool:
    """"Minsoo", "Soogyeong", "Youngjae": a given name of two romanized syllables.
    Passports and romanized lists also write the second syllable hyphenated
    ("Ji-woo"), which is the same two syllables."""
    word = word.lower()
    if word.count("-") == 1:
        first, second = word.split("-")
        if first in _EN_HYPHEN_PREFIXES:  # "Re-run" reads as an English word
            return False
        return bool(_KO_SYLLABLE.fullmatch(first)) and bool(_KO_SYLLABLE.fullmatch(second))
    return bool(_KO_TWO_SYLLABLES.fullmatch(word))


# Romanized place and brand words that also split into two syllables.
_KO_PLACE_WORDS = frozenset(
    "seoul busan daegu incheon gwangju daejeon ulsan sejong suwon goyang yongin changwon "
    "seongnam bucheon ansan anyang jeonju cheonan gimhae pohang jeju gangnam seocho songpa "
    "mapo yongsan jongno hongdae itaewon samsung hyundai hanwha doosan hanjin kakao naver "
    "korea hangul hanok".split()
)


def _account_digits_ok(s: str) -> bool:
    """Hyphenated account numbers ("123-456-789012") hold 6-20 digits."""
    return 6 <= sum(ch.isdigit() for ch in s) <= 20


def _rule(
    rule_id: str,
    pattern: str,
    category: Category,
    group: int = 1,
    flags: int = 0,
    confidence: float = 0.95,
    validator: Callable[[str], bool] | None = None,
    levels: frozenset[str] | None = None,
) -> _Rule:
    return _Rule(
        rule_id,
        re.compile(pattern, flags),
        category,
        group,
        confidence,
        validator,
        levels or _DETECTION_LEVELS,
    )


def iter_regex_rules() -> list[_Rule]:
    """All registered regex rules (for ReDoS guard and rule-catalog tests)."""
    return list(_RULES)


_RULES: list[_Rule] = [
    # Avoid \b: Hangul is a Unicode word char, so emails glued to particles
    # ("user@daum.net로") would otherwise be missed. Keep "." out of the
    # trailing class so a sentence-final period ("user@acme.example.") still
    # matches. One newline may sit immediately before a domain dot. The
    # trailing check is case-sensitive on purpose: detection strips a page
    # break, so ".edu" can be glued to the next page's capital ("eduNON").
    # "-" / "_" / "%" / "+" remain email-local continuations.
    _rule("identifiers.email",
          r"(?<![A-Za-z0-9._%+-])"
          # A domain wrapped after its hyphen ("acme-\ncorp.com") is one address.
          r"([A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(?:(?<=-)\n[A-Za-z0-9-]+)?(?:\n?\.[A-Za-z0-9-]+)*\n?"
          r"\.(?:(?-i:[a-z]{2,24})(?!(?-i:[a-z0-9]))|(?-i:[A-Z]{2,24})(?!(?-i:[A-Z0-9]))))",
          Category.EMAIL, flags=re.IGNORECASE),
    # Not inside a larger number ("10,000,000"), and never across a blank line
    # (a table cell's amount above a date cell is not one phone number).
    # A dot counts only between digits ("203.555.0136"): a sentence's full
    # stop must not carry the number into a list item on the next line.
    # A line break continues the number only after a separator ("555-⏎0187"):
    # table cells extracted one per line ("6.77⏎0⏎0⏎113") are not one phone.
    # "2024-09-15 14:00" is a date with a time.
    _rule("identifiers.phone", r"(?<![\d,.])(?!(?:19|20)\d\d[-.]\d\d?[-.]\d\d?\.?[ \t]+\d{1,2}:\d\d)(?!\d{1,2}\.\d{1,2}\.(?:19|20)\d\d[ \t]+\d{1,2}(?!\d))(\+?\(?\d(?:[\d \t()-]|\.(?=\d)|(?<=[-.( )\t])\n(?![ \t]*\n)){6,}\d)", Category.PHONE,
          validator=checksums.phone_digit_count_ok),
    _rule("financial.usd-suffix-k", r"(\$\s?\d[\d,]*(?:\.\d+)?\s?[kKmM]\b)", Category.AMOUNT),
    # "$1.2 billion" is one amount: a bare "$1" would leave ".2 billion" readable.
    _rule("financial.usd", rf"(\$\s?\d[\d,]*(?:\.\d+)?{_SCALE}?)", Category.AMOUNT),
    _rule("financial.currency-words", rf"\b(\d[\d,]*(?:\.\d+)?{_SCALE}?\s?(?:USD|EUR|GBP|JPY|KRW|dollars?|euros?|pounds?|won))\b",
          Category.AMOUNT, flags=re.IGNORECASE),
    _rule("financial.currency-prefix",
          rf"((?:USD|EUR|GBP|JPY|KRW|£|€|¥|₩|￦)\s?\d[\d,]*(?:\.\d+)?{_SCALE}?)", Category.AMOUNT),
    # A 7-digit local number ("phone 555-1234") is only a phone next to a
    # phone label; bare it is a ZIP or section number (phone_digit_count_ok).
    _rule("identifiers.phone-labeled-local",
          r"(?i:\b(?:tel|phone|telephone|fax|mobile|cell)\b|전화(?:번호)?|연락처|휴대폰|팩스)"
          r"\.?[ \t]*(?:no\.?|number)?[ \t]*[:#]?[ \t]*(?<![\d-])(\d{3}-\d{4})(?![\d-])",
          Category.PHONE, confidence=0.9),
    _rule("financial.labeled-amount",
          rf"(?i:amount|value|fee|total|salary|price|sum|cost|budget|revenue|payment|"
          rf"compensation)[ \t]*[:\-][ \t]*(\$?\d[\d,]*(?:\.\d+)?)(?![ \t]*-)", Category.AMOUNT),
    _rule("identifiers.labeled-code", rf"\b({_ID_LABEL}{_WS}+{_ID_CODE})\b", Category.ID),
    _rule("identifiers.bare-prefix-code", r"\b([A-Z]{2,}-\d{2,}(?:-[A-Z0-9]+)*)\b", Category.ID, confidence=0.8),
    # Matter-identifying legal citations (a docket/case/matter number identifies
    # the specific case or client = sensitive). Deliberately NOT reporter or
    # statute cites ("410 U.S. 113", "17 U.S.C. § 101") — those are public law.
    _rule("legal.docket-labeled",
          rf"\b((?i:case|docket|matter|civil{_WS}action){_WS}*(?i:nos?\.?|numbers?|#)?"
          rf"{_WS}*[:.#]?{_WS}*[\dA-Za-z]+(?:[-:]{_WS}?[\dA-Za-z]+){{1,5}})\b",
          Category.ID, confidence=0.9),
    # Bare federal docket: optional division, year, a court-type abbreviation
    # (cv/cr/md/…), and a sequence number — the type abbreviation makes this
    # specific enough to flag without a label.
    _rule("legal.docket-federal",
          r"\b((?:\d{1,2}:)?\d{2,4}-(?i:cv|cr|ca|cc|mc|md|mj|po|bk|civ|crim)-\d{2,6})\b",
          Category.ID, confidence=0.85),
    _rule("temporal.day-month-year", rf"\b(\d{{1,2}}{_WS}+(?:{_MONTH}){_WS}+\d{{4}})\b", Category.DATE),
    _rule("temporal.month-day-year", rf"\b((?:{_MONTH}){_WS}+\d{{1,2}},?{_WS}+\d{{4}})\b", Category.DATE),
    _rule("temporal.iso-date", r"\b(\d{4}-\d{2}-\d{2})\b", Category.DATE),
    _rule("temporal.slash-date", r"\b(\d{1,2}/\d{1,2}/\d{2,4})\b", Category.DATE),
    _rule("temporal.dotted-date", r"\b(\d{4}\.\d{1,2}\.\d{1,2})\b", Category.DATE),
    # European day-first dotted dates: "01.03.2025".
    _rule("temporal.dotted-dmy", r"(?<![\d.])(\d{1,2}\.\d{1,2}\.(?:19|20)\d{2})(?![\d.])", Category.DATE,
          validator=lambda s: int(s.split(".")[0]) <= 31 and int(s.split(".")[1]) <= 12),
    _rule("temporal.month-year", rf"\b((?:{_MONTH}){_WS}+\d{{4}})\b", Category.DATE),
    _rule("temporal.year-range", r"\b(\d{4}\s*[–—-]\s*\d{4})\b", Category.DATE,
          validator=_year_range_ok),
    # Org tokens may include one parenthesized geo qualifier ("Copperline
    # Holdings (Guernsey) Ltd") and the suffix may follow a comma ("Grandview
    # Mercantile Bank, N.A.").
    _rule("entities.org-suffix",
          rf"\b({_ORG_TOKEN}(?:{_ORG_GAP}{_ORG_TOKEN}|{_ORG_GAP}\([A-Z][A-Za-z ]{{1,20}}\)){{0,4}}"
          rf"(?:,{_ORG_GAP}|{_ORG_GAP})(?:{_ORG_SUFFIX})\.?"
          # Stacked suffix: "Co., Ltd.", "Co. Ltd", "Corp., Inc."
          rf"(?:,?{_ORG_GAP}(?:Ltd|Limited|Inc|LLC)\.?)?)(?=\s|$|[,;:)])",
          Category.ORG),
    # Weak suffixes need 2+ preceding capitalized tokens so "Master Services" /
    # a bare "The Trust" never fire; the validator kills heading/boilerplate
    # runs ("MASTER SERVICES AGREEMENT\nThis Master Services") and code-token
    # grabs ("Engagement ID PCR-2024-117\nAtlas Data Services") — real org
    # names have neither stopword nor digit-bearing tokens.
    _rule("entities.org-weak-suffix",
          rf"\b({_ORG_TOKEN}(?:{_ORG_GAP}{_ORG_TOKEN}){{1,4}}{_ORG_GAP}(?:{_ORG_WEAK_SUFFIX}))\b",
          Category.ORG, confidence=0.85,
          validator=lambda t: not _is_stopword_name(" ".join(t.split()[:-1]))
          and not any(ch.isdigit() for ch in t)),
    _rule(
        "entities.media-acronym",
        r"\b([A-Z]{2,6})(?=\s+(?i:television|tv|broadcast|network|channel|every\d))",
        Category.ORG,
        confidence=0.85,
    ),
    _rule("identifiers.address", rf"\b({_ADDRESS})", Category.ADDRESS),
    _rule("identifiers.address-kr-romanized", rf"(?<![\w-])({_KR_ROMANIZED_ADDRESS})(?![A-Za-z0-9])", Category.ADDRESS),
    _rule("identifiers.address-uk",
          rf"\b({_INTL_SEG}(?:,{_WS}*{_INTL_SEG}){{0,3}},?{_WS}+{_UK_POSTCODE}\b{_UK_COUNTRY}?)",
          Category.ADDRESS, confidence=0.9),
    _rule("identifiers.address-de",
          rf"\b([A-Z][A-Za-zäöüÄÖÜß.-]+{_WS}+\d{{1,4}}[a-z]?,{_WS}*\d{{5}}{_WS}+[A-Z][A-Za-zäöüÄÖÜß-]+)\b",
          Category.ADDRESS, confidence=0.9),
    _rule("identifiers.address-jp",
          rf"\b(\d{{1,3}}(?:-\d{{1,3}}){{1,2}}(?:{_WS}+[A-Z][A-Za-z'-]+){{1,3}}"
          rf"(?:,{_WS}*[A-Z][A-Za-z'-]+(?:{_WS}+[A-Z][A-Za-z'-]+){{0,2}}){{0,3}}"
          rf",{_WS}*[A-Z][A-Za-z-]+{_WS}+\d{{3}}-\d{{4}})\b",
          Category.ADDRESS, confidence=0.9),
    _rule("identifiers.address-ru",
          rf"\b(\d{{1,4}}(?:{_WS}+[A-Z][A-Za-z'-]+){{1,4}},{_WS}*[A-Z][A-Za-z-]+{_WS}+\d{{6}})\b",
          Category.ADDRESS, confidence=0.9),
    # Surname-first with a comma, as Korean parties are listed in SPAs and
    # filings ("Kim, Minsoo"). The comma kept the given name out of every
    # other rule, so only the surname was redacted.
    _rule("entities.korean-comma-name",
          # The given name may keep an inner capital: "Lee, YoungJae", and a
          # hyphenated second syllable: "Park, Ji-woo".
          rf"\b((?:{_KO_ROMAN_SURNAME}),[ \t]+[A-Z][a-z]{{1,6}}(?:[A-Z]?[a-z]{{1,6}})?(?:-[a-z]{{2,5}})?)\b",
          Category.PERSON, confidence=0.9,
          validator=lambda t: _korean_two_syllables(t.split()[-1]) and t.split()[-1].lower() not in _KO_PLACE_WORDS),
    # After a person label the surname need not be on the romanized list:
    # "CEO: Yuri, Inbum", "Party A: [Lee, YoungJae]".
    _rule("entities.labeled-comma-name",
          rf"(?i:CEO|Name|By|Party[ \t]+[AB]|Representative(?:[ \t]+Director)?|Lender|Borrower)[ \t]*:[ \t]*\[?"
          rf"([A-Z][a-z]{{1,10}},[ \t]+[A-Z][a-z]{{1,6}}(?:[A-Z]?[a-z]{{1,6}})?(?:-[a-z]{{2,5}})?)\]?(?![A-Za-z])",
          Category.PERSON, confidence=0.85,
          validator=lambda t: _korean_two_syllables(t.split()[-1]) and t.split()[-1].lower() not in _KO_PLACE_WORDS),
    # The same cell flattened by OCR onto one line after its label:
    # "Signature or seal Sinju Park Name of office".
    _rule("entities.korean-labeled-inline-name",
          rf"(?i:seal|CEO|Name)[ \t\f]*:?[ \t\f]+([A-Z][a-z]{{3,11}}[ \t]+(?:{_KO_ROMAN_SURNAME}))\b",
          Category.PERSON, confidence=0.85,
          validator=lambda t: _korean_two_syllables(t.split()[0]) and t.split()[0].lower() not in _KO_PLACE_WORDS),
    # A table cell holding only "Sinju Park": given name first, no title.
    _rule("entities.korean-cell-name",
          rf"(?m)^[ \t]*([A-Z][a-z]{{3,11}}[ \t]+(?:{_KO_ROMAN_SURNAME}))[ \t]*$",
          Category.PERSON, confidence=0.85,
          validator=lambda t: _korean_two_syllables(t.split()[0]) and t.split()[0].lower() not in _KO_PLACE_WORDS),
    # Romanized Korean full names with no title ("Kim Min-jun", "Seo-yeon Lee").
    # The hyphenated given name with a lowercase second syllable is the
    # signal; the surname must be a common Korean one.
    _rule("entities.korean-romanized-name",
          rf"\b((?:{_KO_ROMAN_SURNAME}){_WS}[A-Z][a-z]{{1,5}}-[a-z]{{2,5}}"
          rf"|[A-Z][a-z]{{1,5}}-[a-z]{{2,5}}{_WS}(?:{_KO_ROMAN_SURNAME})"
          # Signature blocks and passports write it in capitals ("PARK SEO-JUN").
          rf"|(?:{_KO_ROMAN_SURNAME.upper()}){_WS}[A-Z]{{2,6}}-[A-Z]{{2,5}})\b",
          Category.PERSON, confidence=0.9, validator=_korean_given_name_ok),
    # A one-letter initial may stand for the given name: "Mr. K. Osei".
    _rule("entities.honorific-name",
          rf"\b(?:Mr|Mrs|Ms|Dr|Prof)\.?{_WS}+((?:[A-Z]\.[ \t]+)?{_NAME})", Category.PERSON),
    # Labeled name: cue + separator, may wrap after the separator
    # ("Name:\nHenrietta Boateng", "Authorized Signatory: John Smith").
    _rule("entities.labeled-name",
          rf"(?i:signatory|signed{_WS}by|attorney|attn|attention|contact|counsel|"
          rf"prepared{_WS}by|authori[sz]ed{_WS}by|dear|name)"
          rf"{_WS}*[:\-,]{_WS}*({_NAME})",
          Category.PERSON, validator=_labeled_person_ok),
    # Inline name: cue + same-line space, no separator ("Dear John", "Attn John Smith").
    # A bare newline is NOT a valid cue→name gap — that let "Authorized
    # Signatory\nPhone:" capture "Phone" as a person.
    _rule("entities.labeled-name-inline",
          rf"(?i:signatory|signed{_WS}by|attorney|attn|attention|contact|counsel|"
          rf"prepared{_WS}by|authori[sz]ed{_WS}by|dear|name)[ \t]+({_NAME})",
          Category.PERSON, validator=_labeled_person_ok),
    # "See the statement of Yusra Benhaddou dated May 2".
    _rule("entities.statement-of",
          rf"(?i:statement|testimony|deposition|affidavit|declaration){_WS}+of{_WS}+({_NAME})"
          rf"(?={_WS}+(?:dated|taken|given|sworn|made)\b)",
          Category.PERSON, validator=_labeled_person_ok),
    _rule("entities.conformed-signature", rf"/s/{_WS}*({_NAME})", Category.PERSON),
    _rule("identifiers.ssn-formatted", r"\b(\d{3}[- ]\d{2}[- ]\d{4})\b", Category.SSN, confidence=0.99,
          validator=checksums.ssn_ok),
    _rule("identifiers.ssn-labeled",
          rf"(?i:SSN|social{_WS}security){_WS}*(?i:no\.?|number|#)?{_WS}*[:\-#]?"
          rf"{_WS}*(\d{{3}}[- ]?\d{{2}}[- ]?\d{{4}})\b",
          Category.SSN, confidence=0.99, validator=checksums.ssn_ok),
    _rule("identifiers.itin", r"\b(9\d{2}[- ](?:7\d|8[0-8]|9[0-2]|9[4-9])[- ]\d{4})\b",
          Category.SSN, confidence=0.99, validator=checksums.itin_ok),
    _rule("identifiers.credit-card", r"\b([3-6]\d{3}(?:[- ]?\d{2,6}){2,4})\b", Category.CREDIT_CARD,
          confidence=0.99, validator=checksums.luhn_ok),
    _rule("identifiers.iban",
          rf"\b([A-Z]{{2}}\d{{2}}(?:{_WS}?[A-Z0-9]{{4}}){{2,7}}(?:{_WS}?[A-Z0-9]{{1,3}})?)\b",
          Category.BANK, confidence=0.99, validator=checksums.iban_ok),
    _rule("identifiers.aba-routing",
          rf"(?i:ABA|routing){_WS}*(?i:no\.?|number|#)?{_WS}*[:\-#]?{_WS}*(\d{{9}})\b",
          Category.BANK, confidence=0.99, validator=checksums.aba_ok),
    # Unlabeled-shape identifiers that only a nearby cue word disambiguates
    # from ordinary digit runs: bank account numbers, UK sort codes,
    # company/registration numbers, and BIC/SWIFT codes.
    _rule("identifiers.account-number",
          rf"(?i:account){_WS}*(?i:no\.?|number|#)?{_WS}*[:\-#]?{_WS}*"
          rf"(\d{{6,12}}|\d{{2,6}}(?:-\d{{2,8}}){{1,4}})(?![\d-])",
          Category.ID, confidence=0.9, validator=_account_digits_ok),
    # An account number right after a bank's name: "Shinhan Bank 110-154-385180",
    # "KEB Hana Bank, Account No. 267-910020-12345" is covered above.
    _rule("identifiers.bank-name-account",
          r"\b(?:[A-Z][A-Za-z]+[ \t]+){1,3}Bank,?[ \t]+(\d{2,6}-\d{2,6}-\d{2,9}(?:-\d{2,6})?)(?![\d-])",
          Category.BANK, confidence=0.9),
    _rule("identifiers.sort-code",
          rf"(?i:sort{_WS}+code){_WS}*[:\-]?{_WS}*(\d{{2}}-\d{{2}}-\d{{2}})\b",
          Category.ID, confidence=0.95),
    # Korean IDs in English-language documents (translated leases, SPAs): the
    # Korean detector only runs on Hangul text, so they need their own rules.
    # "Robert Antokol (I.D. No. 014552855)": a personal ID number after its label.
    _rule("identifiers.personal-id-no",
          rf"\b(?:I\.D\.|ID|Identity(?:{_WS}+Card)?|Teudat{_WS}+Zehut){_WS}*(?i:No\.?|Number|#)"
          rf"{_WS}*[:\-#]?{_WS}*(\d{{6,12}})(?![\d-])",
          Category.GOV_ID, confidence=0.95),
    _rule("identifiers.kr-resident-id",
          r"(?<![\d-])(\d{6}[ \t]?-[ \t]?[1-8]\d{6})(?![\d-])",
          Category.GOV_ID, confidence=0.95, validator=checksums.korean_resident_or_foreigner_plausible),
    _rule("identifiers.kr-labeled-resident-id",
          rf"(?i:(?:resident|alien|foreigner)(?:'s)?{_WS}+registration){_WS}+(?i:no\.?|number|#)"
          rf"(?:{_WS}*[:\-#])?{_WS}*(\d{{6}}[ \t]?-?[ \t]?\d{{7}})(?![\d-])",
          Category.GOV_ID, confidence=0.95),
    _rule("identifiers.kr-labeled-corporate-id",
          rf"(?i:corporate|corporation|company){_WS}+(?i:registration){_WS}+(?i:no\.?|number|#)"
          rf"(?:{_WS}*[:\-#])?{_WS}*(\d{{5,6}}-\d{{7}})(?![\d-])",
          Category.GOV_ID, confidence=0.9),
    _rule("identifiers.company-number",
          rf"(?i:company|registration|registered|license|licence)(?:{_WS}+(?i:registered|under|registration)){{0,2}}"
          rf"{_WS}+(?i:no\.?|number){_WS}*[:\-#]?{_WS}*"
          # Korean business numbers are written 3-2-5 ("220-81-62856").
          rf"(\d{{6,10}}|\d{{3}}-\d{{2}}-\d{{5}})(?![\d-])",
          Category.ID, confidence=0.9),
    # "88 Teheran-ro, Gangnam-gu, Seoul 06164": a Korean road, city and postcode need no country after them.
    _rule("identifiers.address-kr-city",
          rf"(?<![\w-])({_KR_LEAD}{_KR_ROAD}(?:{_KR_POSTAL_SEP}[A-Z][a-z]+(?:-[a-z]+)*-(?:gu|si|gun|eup|myeon|dong|do)){{0,3}}"
          rf"{_KR_POSTAL_SEP}(?:Seoul|Busan|Incheon|Daegu|Daejeon|Gwangju|Ulsan|Sejong|Suwon|Seongnam|Jeju)"
          r"(?:-si|-do)?[ \t]+\d{5})(?![A-Za-z0-9-])", Category.ADDRESS),
    # "her daughter Isolde (7)": a first name right after the relation.
    _rule("entities.relative-first-name",
          r"\b(?i:my|his|her|our|their|your)[ \t]+(?:(?:late|eldest|youngest|older|younger|elder|twin|little|baby|ex)[ \t-]+)?"
          r"(?:daughter|son|husband|wife|brother|sister|mother|father|mum|mom|dad|aunt|uncle|cousin|niece|nephew|grandson|"
          r"granddaughter|grandmother|grandfather|partner|fianc[eé]e?|girlfriend|boyfriend),?[ \t]+"
          r"(?!(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|January|February|March|April|May|June|July|August|"
          r"September|October|November|December|The|This|That|And|But|I|He|She|We|They|Company|Agreement|University|School)\b)"
          r"([A-Z][a-zà-ÿ]{2,}(?:[ \t]+[A-Z][a-zà-ÿ'’-]{2,})?)\b", Category.PERSON, confidence=0.85),
    # UK National Insurance number, only after its label: "QQ 12 34 56 C".
    _rule("identifiers.uk-nino",
          rf"(?:(?i:national{_WS}+insurance)(?:{_WS}+(?i:no\.?|number))?|\bNINO\b|\bNI{_WS}+(?i:no\.?|number)){_WS}*[:\-#]?{_WS}*"
          r"((?:QQ|[A-CEGHJ-PR-TW-Z]{2})[ ]?\d{2}[ ]?\d{2}[ ]?\d{2}[ ]?[A-D])\b",
          Category.GOV_ID, confidence=0.95),
    # US Medicare Beneficiary Identifier after its label: "1EG4-TE5-MK73".
    _rule("identifiers.us-mbi",
          rf"(?:(?i:medicare)(?:{_WS}+(?i:ID|no\.?|number))?|\bMBI\b){_WS}*[:\-#]?{_WS}*"
          r"([1-9][AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?[AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?"
          r"[AC-HJKMNP-RT-Y]{2}\d{2})\b",
          Category.GOV_ID, confidence=0.95),
    # US Employer Identification Number: "EIN: 12-3456789", "Tax ID 12-3456789".
    _rule("identifiers.ein",
          rf"(?:\bEIN\b|(?i:employer{_WS}+identification{_WS}+number)|(?i:tax{_WS}+ID|TIN)\b)"
          rf"[ \t]*(?:\(EIN\))?[ \t]*(?i:no\.?|number|#)?[ \t]*[:\-#]?[ \t]*(\d{{2}}-\d{{7}})(?![\d-])",
          Category.GOV_ID, confidence=0.95),
    _rule("identifiers.bic",
          rf"\b(?i:BIC|SWIFT)(?:{_WS}+(?i:code))?{_WS}*[:\-]?{_WS}*"
          rf"([A-Z]{{6}}[A-Z0-9]{{2}}(?:[A-Z0-9]{{3}})?)\b",
          Category.ID, confidence=0.95),
    # Avoid \b: Hangul is a Unicode word char, so "192.168.1.1에서" has no
    # trailing boundary and would miss private IPs glued to particles.
    _rule("identifiers.ipv4",
          r"(?<![0-9A-Za-z])((?:\d{1,3}\.){3}\d{1,3})(?![0-9A-Za-z])",
          Category.IP, confidence=0.99, validator=checksums.ipv4_ok),
    _rule("identifiers.ipv6",
          r"(?<![0-9A-Fa-f:])([0-9A-Fa-f:]{2,4}(?::[0-9A-Fa-f]{0,4}){2,7})"
          r"(?![0-9A-Fa-f:])",
          Category.IP, confidence=0.9, validator=checksums.ipv6_plausible),
    _rule("identifiers.url", r"\b((?:https?://|www\.)[^\s<>\"')\]]+)", Category.URL,
          flags=re.IGNORECASE, confidence=0.9),
    _rule("identifiers.passport",
          rf"\b((?i:passport){_WS}*(?i:no\.?|number|#)?{_WS}*[:\-#]?{_WS}*"
          rf"[A-Z0-9]{{6,9}})\b", Category.GOV_ID, confidence=0.85),
    _rule("identifiers.drivers-license",
          rf"\b((?i:driver'?s?{_WS}licen[sc]e|DL){_WS}*(?i:no\.?|number|#)?"
          rf"{_WS}*[:\-#]?{_WS}*[A-Z0-9-]{{4,13}})\b", Category.GOV_ID, confidence=0.85),
    _rule("identifiers.drivers-license-prose",
          rf"\b(?i:driver'?s?{_WS}licen[sc]e){_WS}+(?i:no\.?|number)?{_WS}*(?i:is|was|:){_WS}+"
          r"((?=[A-Z0-9-]*\d)[A-Z0-9](?:-?[A-Z0-9]){5,18})\b", Category.GOV_ID, confidence=0.85),
    _rule("financial.words",
          r"\b((?:(?i:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
          r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|"
          r"thousand|million|billion|and)[\s-]+){1,14}(?i:(?:u\.?s\.?\s+)?dollars|euros|pounds))\b",
          Category.AMOUNT, confidence=0.9),
    _rule("identifiers.crypto-btc", r"\b([13][a-km-zA-HJ-NP-Z1-9]{25,34})\b", Category.CRYPTO,
          confidence=0.99, validator=checksums.btc_ok),
    _rule("identifiers.crypto-bech32", r"\b(bc1[ac-hj-np-z02-9]{11,87})\b", Category.CRYPTO, confidence=0.9),
    _rule("identifiers.crypto-eth", r"\b(0x[a-fA-F0-9]{40})\b", Category.CRYPTO, confidence=0.95),
    _rule("identifiers.phone-intl", r"(\+\d{1,3}(?:[\d \t\n()-]|\.(?=\d)){6,16}\d)", Category.PHONE, confidence=0.95,
          validator=checksums.intl_phone_ok),
    # A parenthesized CJK/Hangul name pair next to its romanization
    # ("Tanaka Hiroko (田中 寛子)", "John Smith (존 스미스)"). The Latin
    # name is required: a clause title ("제11조 (수익증권의 양도)") has the
    # same two-token shape and is not a person. Hangul (가-힣) must be
    # included; CJK Unified Ideographs alone miss Korean.
    _rule("entities.cjk-name",
          r"\(([가-힣぀-ヿ㐀-䶿一-鿿]{1,6}[ 　]"
          r"[가-힣぀-ヿ㐀-䶿一-鿿]{1,6})\)",
          Category.PERSON, confidence=0.85),
]


# Common given names (curated, lowercase). A hit on the first token of a
# name-shaped candidate is a strong person signal.
# The block from "aaron abigail" on is a general list of English-language
# given names. Names that are also everyday words or places (grace, miles,
# jordan, victoria ...) are left out of that block: the first token alone must
# be a safe person signal.
_GIVEN_NAMES = frozenset("""
james john robert michael william david richard joseph thomas charles christopher
daniel matthew anthony mark donald steven paul andrew joshua kenneth kevin brian
george timothy ronald edward jason jeffrey ryan jacob gary nicholas eric jonathan
stephen larry justin scott brandon benjamin samuel gregory alexander patrick frank
raymond jack tom dennis jerry tyler aaron jose adam henry nathan douglas peter zachary
kyle walter ethan jeremy harold carl keith roger gerald arthur lawrence sean
theodore marcus felix oliver hugo leon oscar simon victor magnus soren lars erik
anders bjorn sven javier rafael diego mateo santiago andres emilio marco enzo
mary patricia jennifer linda elizabeth barbara susan jessica sarah karen nancy lisa
margaret betty sandra ashley dorothy kimberly emily donna michelle carol amanda
melissa deborah stephanie rebecca laura helen sharon cynthia kathleen amy angela
shirley anna brenda pamela nicole ruth katherine virginia catherine christine
samantha debra janet carolyn rachel heather maria diane priya helena carla
julia joyce victoria kelly christina joan evelyn olivia judith megan andrea
hannah maureen jacqueline grace sophia natalie alexandra rosalind henrietta
genevieve carlotta astrid freya ingrid greta heidi sofia camila valentina isabella
mohammed ahmed ali omar hassan ibrahim fatima aisha zainab khalid yusuf
wei li chen jing ming hui yan feng lei na xin
hiroshi yuki kenji akira sakura haruto
juan carlos luis miguel jorge pedro alejandro
hans klaus stefan jurgen dieter
pierre jacques henri claude michel sophie camille amelie
raj amit anil sunil vijay arjun ananya divya kavya rohan aditya
beatrice cecilia eleanor vivian harriet rosalind adelaide beatrix cordelia
edith florence francesca georgia gloria gwendolyn josephine lucia mabel mathilda
miriam constance penelope phoebe rosamund tabitha winifred bridget colette
delphine eloise estelle fiona giselle imogen iris lorraine marguerite nadia
nora odette regina sylvia thea ursula yvonne agnes alma bernadette clementine
augustin barnaby cornelius cyrus desmond ezra fitzgerald gideon horace ignatius
isidore jasper leopold lionel mortimer percival quentin reginald rufus thaddeus
ulysses wallace winston alistair bartholomew cuthbert humphrey montgomery
priyanka deepika lakshmi meera pooja sneha nisha kavita shreya
kwabena kwame kofi kojo yaw ama abena esi akosua chioma ngozi emeka oluwaseun
aaron abigail adrian aidan alan albert alex alice alicia alison allen amelia
andre angus anita annabel anne annie antonia archie ariana arnold audrey avery
barry beatrix belinda ben bernard beth bethany blake bobby bradley brendan brett
bruce bryan caleb callum cameron carmen caroline carrie casey cassandra cecil
cedric celia charlie charlotte chloe clara clare claire clive colin connor conrad
craig curtis damian damien danielle darren daphne declan derek diana diane
dominic dorian doris dorothy douglas duncan dylan edgar edith edmund edwin eileen
elaine eleanor elena elias elijah elise ella ellen elliot elliott elsie emil
emily emma erica erin ernest esther ethan eugene eva evan evelyn felicity felix
fiona freddie frederick gabriel gareth gavin gemma geoffrey gerald gillian gina
giles gloria gordon graham gregory greta gwen hamish hannah harold harriet harry
harvey heather hector heidi helen helena henry herbert hilary howard hugh hugo
ian imogen irene isaac isabel isabella isla ivan jacqueline jake jamie
janet janice jared jasmine jean jeanette jenna jennifer jenny jeremy jerome
jessica jill joan joanna joanne jocelyn joel joanna josephine joyce judith julia
julie juliet justin karen kate katherine kathleen kathryn katie keith
kelly kenny kieran kirsten kyle laura lauren laurence lawrence leah leo leon
leonard leslie lewis liam lillian linda lisa lloyd logan lois lorna louis louisa
louise lucas lucy luke lydia lynn mabel madeleine maggie malcolm marcus margaret
maria marian marianne marie marilyn marion marjorie marlene martha martin martina
mason maureen maurice megan melanie melissa meredith mia mildred millie miranda
miriam mitchell molly monica morgan muriel nadia nancy naomi natalie natasha
nathan nathaniel neil nell nicola nicole nigel nina noah noel nora norma norman
oliver olivia oscar owen pamela patricia patrick paula pauline peggy penelope
peter philip phillip philippa phoebe phyllis priscilla rachel ralph ramona
raymond rebecca regina renee rhys rita robin roderick rodney roger roland ronan
rory rosalind rosemary ross rowan roy rupert russell ruth sabrina sally samantha
samuel sandra sara sean sebastian selina seth shane shannon sharon sheila shirley
sidney silas simon simone sonia sophia sophie spencer stanley stella stephanie
stephen stuart susan susanna suzanne sylvia tamara tania tanya tara teresa
terence tessa theodore theresa tobias toby todd tracy trevor tristan ursula
valerie vanessa vera vernon veronica vincent vivienne walter wanda wendy wesley
wilfred winifred xavier yvette yvonne zachary zoe
""".split())

# Words that look like names but aren't — legal/doc/calendar/role terms.
_NAME_STOPWORDS = frozenset("""
confirm confirmed pending urgent recheck asap everyone everybody folks team
sheet january february march april may june july august september october november
december monday tuesday wednesday thursday friday saturday sunday
agreement section article exhibit schedule annex appendix amendment recitals
party parties client provider company corporation master services service
confidential effective date dated term termination warranty liability indemnity
governing law whereas hereby herein thereof general counsel limited mutual non
disclosure offer employment senior the this dear sincerely regards attn page
table figure authorized signatory officer director president manager managing
member title witness whereof landlord tenant lender borrower buyer seller
claimant respondent consultant employee purchase order original time loan
lease independent contractor information settlement fob premises notices product business
guarantor supplier purchaser vendor customer licensee licensor
executive board directors ceo cfo coo
mr mrs ms miss dr prof
tel phone fax mobile cell email krw usd eur gbp jpy
ssn dob swift iban ein tin nino mbi medicare medicaid
""".split())

_ORG_SUFFIX_WORDS = frozenset(
    s.lower().replace("\\", "").replace(".", "")
    for s in _ORG_SUFFIX.split("|")
)

# A bare "determiner + org-suffix" ("The Company", "The Partners", "The Group")
# is a defined-term alias, not an org name — redacting it would black-box the
# boilerplate reference throughout the document. A real org has a distinctive
# token between the determiner and the suffix ("The Boeing Company").
_ORG_DET_ALIAS = frozenset("the this a an said such".split())
_ORG_WEAK_SUFFIX_WORDS = frozenset(
    s.lower().replace(".", "") for s in _ORG_WEAK_SUFFIX.split("|")
)
# Class adjectives that make "X Company" / "X Bank, N.A." a defined role, not a name.
_ORG_CLASS_STEMS = frozenset(
    "acquired surviving indemnified specified related leased owned assigned "
    "required issuing defaulting swingline revolving each no such said "
    "investment professional public private general holding "
    # Contract boilerplate nouns: "Terms & Conditions Company" is a heading.
    "terms conditions"
    .split()
)
_INSTITUTION_STEM_TAILS = frozenset({"bank", "trust"})
# "a Wyoming corporation" is the form of organization, not the party. A state
# name is absent from the English word list, so the distinctive-stem check
# would otherwise keep it.
_US_STATE_NAMES = frozenset(
    {
        "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
        "connecticut", "delaware", "florida", "georgia", "hawaii", "idaho",
        "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana",
        "maine", "maryland", "massachusetts", "michigan", "minnesota",
        "mississippi", "missouri", "montana", "nebraska", "nevada",
        "new hampshire", "new jersey", "new mexico", "new york",
        "north carolina", "north dakota", "ohio", "oklahoma", "oregon",
        "pennsylvania", "rhode island", "south carolina", "south dakota",
        "tennessee", "texas", "utah", "vermont", "virginia", "washington",
        "west virginia", "wisconsin", "wyoming",
    }
)

# Cue words that, immediately before a candidate, signal a person name.
_NAME_CUES = (
    "mr", "mrs", "ms", "dr", "prof", "attn", "attention", "attorney", "dear",
    "signed", "signatory", "contact", "representative", "counsel", "between",
    "name", "/s/",
)

_NAME_CANDIDATE_RE = re.compile(
    rf"\b[A-Z][a-z]+(?:-[A-Z][a-z]+)?(?:{_WS}(?:[A-Z]\.|[A-Z][a-z]+(?:-[A-Z][a-z]+)?)){{1,3}}"
    rf"(?:,{_WS}*{_CREDENTIAL})?\b"
)


# Form labels that follow a name on the next line; never part of the name.
# "principal" is a signature-block role title ("Name / Beatrice Mwangi /
# Principal") that NER swallows across a newline — it is not a name token.
_TRAILING_LABELS = frozenset(
    "by name title dear attn phone email fax date signed its and or of principal".split()
)

_NEXT_FIELD_RE = re.compile(
    r"(?:^|\n|\t)[ \t]*(?:contact|reviewer|name|title|counsel|signatory|organisation|organization|company|origin|destination|phone|telephone|fax|facsimile|e-?mail|account[ \t]+number|담당자|성명|서명|주소|법인|소속|"
    r"(?:(?:notice|delivery|records|mailing|registered|billing|shipping)[ \t]+)?address)[ \t]*(?::|\|)", re.IGNORECASE,
)


def _opening_bracket(close: str) -> str:
    return {")": "(", "]": "[", "}": "{"}[close]


def _shrink_person(text: str, start: int, end: int) -> tuple[int, int]:
    """Drop trailing label tokens that a line-wrapping name match swallowed
    ("Margaret Ellison\\nBy" -> "Margaret Ellison")."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    while end - start > 2 and text[start] in pairs and text[end - 1] == pairs[text[start]]:
        piece = text[start:end]
        if piece.count(text[start]) != 1 or piece.count(text[end - 1]) != 1:
            break
        start, end = _trim(text, start + 1, end - 1)
    # An unmatched bracket at either edge is the surrounding punctuation
    # ("신요스 헬스( Syneos Health)" read as "Syneos Health)").
    while end - start > 1 and text[end - 1] in ")]}" and _opening_bracket(text[end - 1]) not in text[start:end]:
        end = start + len(text[start:end - 1].rstrip())
    while end - start > 1 and text[start] in "([{" and pairs[text[start]] not in text[start:end]:
        start, end = _trim(text, start + 1, end)
    field = _NEXT_FIELD_RE.search(text, max(0, start - 1), min(len(text), end + 40))
    if field and field.start() < end:
        end = start + len(text[start:field.start()].rstrip())
    title = re.match(r"(?:Mr|Mrs|Ms|Dr|Prof)\.[ \t]+", text[start:end], re.IGNORECASE)
    if title:
        tokens = text[start + title.end():end].split()
        if len(tokens) >= 2 and not _token_is_org_suffix(tokens[-1]):
            start += title.end()
    while True:
        span = text[start:end]
        tokens = span.split()
        if len(tokens) <= 1 or tokens[-1].lower().strip(".:,") not in _TRAILING_LABELS:
            break
        end = start + len(span[: span.rfind(tokens[-1])].rstrip())
    # Signature blocks repeat the leading name after the surname.
    span = text[start:end]
    tokens = span.split()
    if len(tokens) >= 3:
        last = tokens[-1].lower().strip(".,")
        first = tokens[0].lower().strip(".,")
        prev_is_initial = bool(re.fullmatch(r"[A-Z]\.?", tokens[-2]))
        # Repeated given name after the surname ("Naji N. Khoury ... Naji"),
        # including names not in the given-name gazetteer.
        if not prev_is_initial and last == first:
            end = start + len(span[: span.rfind(tokens[-1])].rstrip())
    return start, end


def _end_name_at_line(text: str, start: int, end: int) -> tuple[int, int]:
    """A line that already holds "Given Surname" is the whole name.

    The capitalized word opening the next line is a new field or sentence
    ("Tessa Quill\nRecords"). Kept apart from _shrink_person, which the engine
    also uses to tell a person line from a wrapped eponymous company.
    """
    span = text[start:end]
    head = span.split("\n")[0].rstrip()
    if (head != span and len(head.split()) >= 2
            and head.split()[0].lower().strip(".,") in _GIVEN_NAMES):
        end = start + len(head)
    return start, end


# Signature-block role lines that NER/regex sometimes glue onto the next org
# ("General Counsel\\nNimbus Ventures LP" -> keep only the org).
_ORG_ROLE_LINE_RE = re.compile(
    r"^(?:"
    r"general\s+counsel|counsel|attorney|partner|director|president|"
    r"chief\s+(?:executive|financial|operating|legal)\s+officer|"
    r"ceo|cfo|coo|clo|managing\s+director|authorized\s+signatory|"
    r"signatory|secretary|treasurer|manager|member"
    r")\s*[\n,;]+\s*",
    re.IGNORECASE,
)
_ORG_BLANK_LINE_RE = re.compile(r"\n[ \t\xa0]*\n+")
# A party role written directly before the name ("Licensor Northgate
# Analytics LLC") is the defined term, not part of the name.
_ORG_PARTY_ROLE_RE = re.compile(
    r"^(?:licensor|licensee|lender|borrower|buyer|seller|purchaser|supplier|"
    r"vendor|customer|landlord|tenant|lessor|lessee|guarantor|contractor|"
    r"consultant|employer|claimant|respondent|plaintiff|defendant)[ \t]+(?=[A-Z])",
    re.IGNORECASE,
)


_KO_CORPORATE_FORMS = frozenset({"주식회사", "유한회사", "유한책임회사", "합명회사", "합자회사"})


# "Vendor: Thornwick" — a one-word value that is a party field's whole line.
_PARTY_FIELD_ORG_RE = re.compile(
    r"(?im)^[ \t]*(?:vendor|customer|supplier|purchaser|licensor|licensee|"
    r"lender|borrower|contractor|client)[ \t]*:[ \t]*([A-Z][A-Za-z0-9&'-]+)[ \t]*$"
)


def _token_is_org_suffix(token: str) -> bool:
    key = token.rstrip(".,").lower().replace(".", "")
    return key in _ORG_SUFFIX_WORDS or key in _ORG_WEAK_SUFFIX_WORDS or key in _KO_CORPORATE_FORMS


def _trailing_org_name(value: str) -> bool:
    """True only when the last line is itself an org-shaped name.

    A heading blob plus the next sentence ("…THE COMPANY\\n\\nThe Company
    shall file.") must not count: that would manufacture a seed. A real
    org on the last line ("ManpowerGroup Inc.") still counts.
    """
    last = value.split("\n")[-1].strip().rstrip(",")
    if not last or _is_det_alias(last, 0, len(last)):
        return False
    tokens = [t for t in last.replace(",", " ").split() if t]
    if not tokens or not _token_is_org_suffix(tokens[-1]):
        return False
    return _org_stem_is_distinctive(last)


def _strip_trailing_det_alias(text: str, start: int, end: int) -> tuple[int, int]:
    """Drop a glued determiner+suffix tail ("…THE COMPANY The Company").

    The two-token alias itself is left intact so the caller can reject it;
    longer grabs must not keep that tail as part of a heading or prior name.
    """
    span = text[start:end]
    tokens = span.split()
    if len(tokens) <= 2:
        return start, end
    last2_start = span.rfind(tokens[-2])
    last2 = span[last2_start:]
    if _is_det_alias(last2, 0, len(last2.strip())):
        return start, start + len(span[:last2_start].rstrip())
    return start, end


def _shrink_org(text: str, start: int, end: int, *, trim_template_cell: bool = True) -> tuple[int, int]:
    """Drop leading role-title lines glued onto an organization name.

    Also drop a heading separated by a blank line from a trailing org
    ("Credit Agreement\\n\\nManpowerGroup Inc." -> keep the company).
    A single wrapped line ("Maritime\\nLogistics Corporation") stays intact.
    """
    span = text[start:end]
    salute = re.search(r"\n[ \t]*Ladies and Gentlemen\b", span, re.IGNORECASE)
    if salute:
        end = start + salute.start()
        span = text[start:end]
        if not span.strip():
            return start, start
    m = _ORG_ROLE_LINE_RE.match(span)
    if m:
        start = start + m.end()
        span = text[start:end]
    # A name that already closed on its legal form ends at that line; the next
    # line is new text ("Heron Vale Group\nInvoices"). A name still open at the
    # break ("Maritime\nLogistics Corporation") is a wrapped line and stays.
    if span.count("\n") == 1:
        head, tail = (part.split() for part in span.split("\n"))
        if (head and tail and _token_is_org_suffix(head[-1])
                and not _token_is_org_suffix(tail[-1])):
            end = start + len(span.split("\n")[0].rstrip())
            span = text[start:end]
    role = _ORG_PARTY_ROLE_RE.match(span)
    if role:
        from redactor.detection.precision import looks_distinctive

        # "Customer Bank Inc." keeps its role word: nothing else names it.
        stem = [t for t in span[role.end():].replace(",", " ").split() if not _token_is_org_suffix(t)]
        if len(stem) >= 2 or (stem and looks_distinctive(stem[0])):
            start += role.end()
            span = text[start:end]
    # NER may stop mid-label; inspect the source beyond its proposed endpoint.
    field = _NEXT_FIELD_RE.search(text, start, min(len(text), end + 40))
    if field and field.start() < end:
        before = text[start:field.start()].rstrip()
        if before and _token_is_org_suffix(before.split()[-1]):
            end = start + len(before)
            span = text[start:end]
    if trim_template_cell:
        cell = re.search(r"\t[ \t]*\[[ \t]*[*X]*[ \t]*\]", span)
        # A wrapped substantive qualifier must not look like an unclosed empty cell.
        if cell is None and "]" not in span:
            cell = re.search(r"\t[ \t]*\[[ \t]*[*X]+[ \t]*(?=\r?\n|$)", span)
        if cell:
            before = span[:cell.start()].rstrip()
            if _trailing_org_name(before):
                end = start + len(before)
                span = text[start:end]
    parts = _ORG_BLANK_LINE_RE.split(span)
    if len(parts) >= 2:
        last = parts[-1].strip()
        if _trailing_org_name(last):
            idx = span.rfind(last)
            if idx >= 0:
                start, end = start + idx, start + idx + len(last)
    if re.search(r"\b(?:LLC|LLP|LLLP|PLLC|PLC|LP)\.$", text[start:end], re.IGNORECASE):
        end -= 1
    return _strip_trailing_det_alias(text, start, end)


# A business function plus a unit word is a recipient desk, not a person
# ("Legal Department", "Logistics Desk"). The function list is closed so that
# "Julian Department" in a name field stays a person. One stray word from the
# next line may trail the unit; a full name there would be two.
_UNIT_RECIPIENT_RE = re.compile(
    r"(?:legal|finance|human\s+resources|hr|claims|procurement|purchasing|logistics|"
    r"shipping|accounts|billing|payroll|compliance|sales|support|operations|"
    r"customer\s+service)\s+(?:department|dept\.?|desk|division|team|office)"
    r"(?:[ \t]*\n[ \t]*\S+)?",
    re.IGNORECASE,
)


def _is_stopword_name(candidate: str) -> bool:
    """True when any token (or hyphen-half) of a person candidate is a known
    non-name word — kills "Authorized Signatory", "General Counsel" etc."""
    for token in candidate.split():
        for half in token.split("-"):
            if half.lower().strip(".,'") in _NAME_STOPWORDS:
                return True
    return False


def _is_det_alias(text: str, start: int, end: int) -> bool:
    """True for a bare "determiner + org-suffix" span ("The Company") — a
    defined-term alias, not an org. Only the 2-token shape is dropped; a real
    org with a distinctive middle token ("The Boeing Company") is kept."""
    tokens = text[start:end].split()
    return len(tokens) == 2 and tokens[0].lower().strip(".,'") in _ORG_DET_ALIAS


def _stem_is_us_state(tokens: list[str]) -> bool:
    stem = " ".join(token.lower().strip(".,") for token in tokens)
    return stem in _US_STATE_NAMES


def _org_stem_is_distinctive(text: str) -> bool:
    """Heuristic: keep suffix-shaped spans that look like firm names.

    This is not a definition of company names. It is the filter that dropped
    ``Nimbus Ventures LP`` (two dictionary stem tokens + LP) while still
    rejecting class-role defined terms. Counterexamples are regression tests,
    not an exhaustive catalog: ``Acquired Company``, ``Issuing Bank, N.A.``.
    """
    from redactor.detection.precision import looks_distinctive

    tokens = [t for t in text.replace(",", " ").split() if t]
    had_suffix = False
    if tokens and tokens[-1].rstrip(".").lower().replace(".", "") in _ORG_SUFFIX_WORDS | _KO_CORPORATE_FORMS:
        tokens.pop()
        had_suffix = True
    if not tokens:
        return False
    if _stem_is_us_state(tokens):
        return False
    stem = " ".join(tokens)
    if looks_distinctive(stem):
        return True
    # Hyphenated brands ("Coca-Cola") split on '-' in the wordlist tokenizer.
    if any("-" in t and len(t) > 3 for t in tokens):
        return True
    # Ampersand initials are brands ("P&G", "AT&T", "S&P"), not prose.
    if any(re.fullmatch(r"[A-Z]{1,3}&[A-Z]{1,3}", t) for t in tokens):
        return True
    connectors = _ORG_DET_ALIAS | {"of", "and", "&"}
    content = [t for t in tokens if t.lower().strip(".,") not in connectors]
    # Three+ stem tokens is a proper name even when every word is dictionary
    # English ("Transcontinental Maritime Logistics Corporation"). Bare
    # connectors ("of", "the") do not count, so "WARRANTIES OF THE COMPANY"
    # is still a heading.
    if len(content) >= 3:
        return True
    # Tested heuristic, not a company-name definition: two non-class stem
    # tokens plus a legal form ("Nimbus Ventures LP") stay even when both
    # words are dictionary English. Class-role counterexamples remain in
    # test_org_suffix_drops_common_word_defined_company and
    # test_org_suffix_keeps_named_institutions_drops_class_roles.
    if (
        had_suffix
        and len(content) >= 2
        and all(t.lower().strip(".,") not in _ORG_CLASS_STEMS for t in content)
    ):
        return True
    # "ING BANK N.V." / "Depository Trust Company": after popping the legal
    # form, a Bank/Trust tail with a non-class left token is an institution
    # name. "Issuing Bank, N.A." / "Acquired Company" stay out.
    if len(tokens) >= 2:
        tail = tokens[-1].lower().strip(".,")
        heads = [t for t in tokens[:-1] if t.lower().strip(".,") not in connectors]
        if tail in _INSTITUTION_STEM_TAILS and heads:
            if any(t.lower().strip(".,") not in _ORG_CLASS_STEMS for t in heads):
                return True
    return False


# First names that are also everyday words, kept out of _GIVEN_NAMES. They
# only count with person evidence around them (a role label, a role word in
# front, a signing or reviewing verb after).
_CONTEXT_GIVEN_NAMES = frozenset(
    "miles julian austin chase hunter mason".split()
)
_ROLE_LEAD_WORDS = frozenset(
    "counsel reviewer witness signatory attorney representative adviser advisor agent contact".split()
)


def _context_person_name(text: str, start: int, end: int) -> tuple[int, int] | None:
    from redactor.detection.precision import person_name_in_context

    line_break = text.find("\n", start, end)
    if line_break != -1:
        end = line_break
    tokens = list(re.finditer(r"\S+", text[start:end]))
    if tokens and tokens[0].group().lower() in _ROLE_LEAD_WORDS:
        tokens = tokens[1:]
    if len(tokens) != 2 or any(t.group().lower().strip(".,;") in _NAME_STOPWORDS for t in tokens):
        return None
    name_start, name_end = start + tokens[0].start(), start + tokens[-1].end()
    if tokens[0].group().lower() not in _CONTEXT_GIVEN_NAMES:
        return None
    if not person_name_in_context(text, name_start, name_end):
        return None
    return name_start, name_end


_PLACE_WORD_RE = re.compile(rf"(?:{_STREET})|Office|Hotel|Building|Tower|Center|Centre|Hall")


def _names_a_place(surface: str) -> bool:
    """"Mason Street Office", "Rose Garden Hotel": a street or building word
    makes a name-shaped phrase a place, whatever its first word is."""
    tokens = [t.strip(".,") for t in surface.split()]
    return len(tokens) >= 2 and any(_PLACE_WORD_RE.fullmatch(t) for t in tokens[1:])


def _heuristic_person_names(text: str) -> list[TextSpan]:
    """Free-text person names: name-shaped + (gazetteer hit or context cue)."""
    out: list[TextSpan] = []
    for m in _NAME_CANDIDATE_RE.finditer(text):
        c_start, c_end = _shrink_person(text, m.start(), m.end())
        c_start, c_end = _end_name_at_line(text, c_start, c_end)
        bounds = _context_person_name(text, c_start, c_end)
        if bounds is not None:
            out.append(TextSpan(start=bounds[0], end=bounds[1], text=text[bounds[0]:bounds[1]],
                                category=Category.PERSON, confidence=0.6, sources=[Source.REGEX]))
            continue
        cand = text[c_start:c_end]
        tokens = cand.split()
        if len(tokens) < 2:
            continue
        low = [t.lower().strip(".").replace("-", "") for t in tokens]
        low_parts = [p for t in low for p in [t] if p]
        if any(t in _ORG_SUFFIX_WORDS for t in low_parts):
            continue
        if any(t in _NAME_STOPWORDS for t in low_parts):
            continue
        # Hyphenated double surnames: check each half against stopwords too.
        if any(h.lower() in _NAME_STOPWORDS for t in tokens for h in t.split("-")):
            continue
        strong = low[0] in _GIVEN_NAMES
        prefix = text[max(0, m.start() - 16) : m.start()].lower()
        cue = any(
            re.search(r"(?:^|[^a-z])" + re.escape(c) + r"[^a-z]*$", prefix)
            for c in _NAME_CUES
        )
        if not (strong or cue):
            continue
        # A cue alone does not make dictionary words a name: a form's
        # "Print Name … Social Security Number" is a column heading. Short
        # romanized syllables ("Nam Min Woo") are left to the cue.
        if _names_a_place(cand):
            continue
        if not strong and any(len(t.strip(".,")) > 4 for t in tokens):
            from redactor.detection.precision import looks_distinctive

            if not looks_distinctive(cand):
                continue
        out.append(
            TextSpan(
                start=c_start,
                end=c_end,
                text=cand,
                category=Category.PERSON,
                confidence=0.8 if strong else 0.6,
                sources=[Source.REGEX],
            )
        )
    return out


def _cjk_paren_beside_latin(text: str, start: int, end: int) -> bool:
    """True when a parenthesized CJK name sits next to its romanization."""
    latin = r"[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){0,3}"
    before = text[max(0, start - 48) : start]
    after = text[end : end + 48]
    return bool(
        re.search(latin + r"[ \t]*\($", before)
        or re.match(r"\)[ \t]*" + latin, after)
    )


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    """Shave whitespace and obvious punctuation off span edges (offsets stay
    inside the original match, so coverage can only shrink — never grow).
    Parentheses are only shaved when unbalanced — "(503) 555-0147" keeps its
    leading paren, a stray wrapper "(note)" loses both."""
    edge = " \t\n\f\"',;:"
    while start < end and text[start] in edge:
        start += 1
    while end > start and text[end - 1] in edge:
        end -= 1
    while start < end and text[start] == "(" and ")" not in text[start:end]:
        start += 1
    while end > start and text[end - 1] == ")" and "(" not in text[start:end]:
        end -= 1
    return start, end


_COLUMN_GAP_RE = re.compile(r"\t+|[ ]{3,}")
_ADDRESS_RULES = [r for r in _RULES if r.id.startswith("identifiers.address")]


def _column_cells(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Cells of one line split at column gaps (tabs or 3+ spaces)."""
    cells, pos = [], start
    for gap in _COLUMN_GAP_RE.finditer(text, start, end):
        if text[pos:gap.start()].strip():
            cells.append((pos, gap.start()))
        pos = gap.end()
    if text[pos:end].strip():
        cells.append((pos, end))
    return cells


def _column_blocks(text: str) -> list[tuple[int, int, list[list[tuple[int, int]]]]]:
    """Runs of 2+ adjacent lines that all split into the same number (2+) of
    cells: side-by-side columns, as in a notice block that prints two
    addresses next to each other. Returns (block start, block end, rows)."""
    blocks, rows = [], []
    for m in re.finditer(r"[^\n]*", text):
        if m.start() > 0 and text[m.start() - 1] != "\n":
            continue  # the empty match right after a line's text
        cells = _column_cells(text, m.start(), m.end())
        if len(cells) >= 2 and (not rows or len(cells) == len(rows[-1])):
            rows.append(cells)
            continue
        if len(rows) >= 2:
            blocks.append((rows[0][0][0], rows[-1][-1][1], rows))
        rows = [cells] if len(cells) >= 2 else []
    if len(rows) >= 2:
        blocks.append((rows[0][0][0], rows[-1][-1][1], rows))
    return blocks


def _columnar_addresses(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    """Read each column of a side-by-side block on its own, so an address is
    not stitched from the line beside it ("88 Kemuning Road,\nLevel 3,
    TripleOne Somerset⇥⇥Unit"). An address found in a column is reported one
    piece per line."""
    blocks = _column_blocks(text)
    if not blocks:
        return spans
    found: list[TextSpan] = []
    for b_start, b_end, rows in blocks:
        for col in range(len(rows[0])):
            pieces = [row[col] for row in rows]
            virtual, index = "", []
            for a, b in pieces:
                if virtual:
                    virtual += "\n"
                    index.append(None)
                virtual += text[a:b]
                index.extend(range(a, b))
            for rule in _ADDRESS_RULES:
                for m in rule.pattern.finditer(virtual):
                    vs, ve = _trim(virtual, *m.span(rule.group))
                    if vs >= ve or (rule.validator is not None and not rule.validator(virtual[vs:ve])):
                        continue
                    for part in re.finditer(r"[^\n]+", virtual[vs:ve]):
                        ps, pe = _trim(virtual, vs + part.start(), vs + part.end())
                        if ps >= pe:
                            continue
                        start, end = index[ps], index[pe - 1] + 1
                        found.append(TextSpan(start=start, end=end, text=text[start:end],
                                              category=Category.ADDRESS, confidence=rule.confidence,
                                              sources=[Source.REGEX]))
    if not found:
        return spans

    def crosses_columns(s: TextSpan) -> bool:
        return any(s.start < b_end and b_start < s.end for b_start, b_end, _ in blocks) and bool(
            _COLUMN_GAP_RE.search(s.text) or "\n" in s.text)

    kept = [s for s in spans if s.category is not Category.ADDRESS or not crosses_columns(s)]
    seen = {(s.start, s.end) for s in kept if s.category is Category.ADDRESS}
    kept.extend(s for s in found if (s.start, s.end) not in seen)
    return kept


class PatternDetector:
    name = "regex"

    def detect(self, text: str) -> list[TextSpan]:
        out: list[TextSpan] = []
        for rule in _RULES:
            for m in rule.pattern.finditer(text):
                start, end = m.span(rule.group)
                start, end = _trim(text, start, end)
                if rule.category is Category.PERSON:
                    start, end = _shrink_person(text, start, end)
                elif rule.category is Category.ORG:
                    start, end = _shrink_org(text, start, end)
                if start >= end or "\f" in text[start:end]:
                    continue
                if rule.id == "entities.cjk-name" and not _cjk_paren_beside_latin(
                    text, start, end
                ):
                    continue
                if rule.category is Category.PERSON and (
                        _is_stopword_name(text[start:end]) or _names_a_place(text[start:end])):
                    continue
                if rule.category is Category.ORG and _is_det_alias(text, start, end):
                    continue
                if (
                    rule.id == "entities.org-suffix"
                    and not _org_stem_is_distinctive(text[start:end])
                ):
                    continue
                if rule.validator is not None and not rule.validator(text[start:end]):
                    continue
                category = rule.category
                if category is Category.DATE:
                    from redactor.detection.dates import classify_date

                    category = classify_date(text, start, end)
                out.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=text[start:end],
                        category=category,
                        confidence=rule.confidence,
                        sources=[Source.REGEX],
                        rule_id=rule.id,
                    )
                )
        out = _columnar_addresses(text, out)
        out.extend(_heuristic_person_names(text))
        return [span for span in out if span.category is not Category.PERSON
                or not _UNIT_RECIPIENT_RE.fullmatch(span.text)]
