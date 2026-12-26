"""Two Column bilingual pairing patterns — data harness for EN↔KO partners.

Learned from two-column contracts (e.g. Montgomery license) and aligned with
established cross-lingual linking / multilingual sanitization practice:

- Closed-class gazetteers beat fuzzy match for jurisdictions, org suffixes,
  role words (McNamee & Dang-style transliteration + lexicon look-up; MultiLeg /
  Anonymise list+regex+NER stacks).
- Hangul↔Latin matching works better after jamo / particle normalization
  (Revised Romanization pipelines; Zelenko & Aone discriminative transliteration
  convert Hangul→Jamo first).
- Parallel bitexts pair entities by type + position, not whole cells (Wang et al.
  joint alignment+NER; hybrid lexicon+NER aligners).
- Structured values (dates, amounts, ZIPs) pair on canonical form, not surface
  strings — already handled in twocolumn date sync; keep tables here for the
  string/entity layer.

Fuzzy consonant matching still fills gaps; tables win when they hit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# US states / DC → Hangul stem (prefix match on the KO side).
# Longer multi-word keys (westvirginia) must be checked before substrings.
# ---------------------------------------------------------------------------
STATE_HANGUL_PREFIX: dict[str, str] = {
    "alabama": "앨라배마",
    "alaska": "알래스카",
    "arizona": "애리조나",
    "arkansas": "아칸소",
    "california": "캘리포니아",
    "colorado": "콜로라도",
    "connecticut": "코네티컷",
    "delaware": "델라웨어",
    "florida": "플로리다",
    "georgia": "조지아",
    "hawaii": "하와이",
    "idaho": "아이다호",
    "illinois": "일리노이",
    "indiana": "인디애나",
    "iowa": "아이오와",
    "kansas": "캔자스",
    "kentucky": "켄터키",
    "louisiana": "루이지애나",
    "maine": "메인",
    "maryland": "메릴랜드",
    "massachusetts": "매사추세츠",
    "michigan": "미시간",
    "minnesota": "미네소타",
    "mississippi": "미시시피",
    "missouri": "미주리",
    "montana": "몬태나",
    "nebraska": "네브래스카",
    "nevada": "네바다",
    "newhampshire": "뉴햄프셔",
    "newjersey": "뉴저지",
    "newmexico": "뉴멕시코",
    "newyork": "뉴욕",
    "northcarolina": "노스캐롤라이나",
    "northdakota": "노스다코타",
    "ohio": "오하이오",
    "oklahoma": "오클라호마",
    "oregon": "오리건",
    "pennsylvania": "펜실베이니아",
    "rhodeisland": "로드아일랜드",
    "southcarolina": "사우스캐롤라이나",
    "southdakota": "사우스다코타",
    "tennessee": "테네시",
    "texas": "텍사스",
    "utah": "유타",
    "vermont": "버몬트",
    "virginia": "버지니아",
    "washington": "워싱턴",
    "westvirginia": "웨스트버지니아",
    "wisconsin": "위스콘신",
    "wyoming": "와이오밍",
    "districtofcolumbia": "컬럼비아특별구",
    "columbia": "컬럼비아",  # DC short form / District of Columbia
}

# Place-type Hangul that may attach only when the EN seed has County/City/etc.
KO_PLACE = frozenset(
    {
        "카운티",
        "시",
        "군",
        "구",
        "동",
        "리",
        "타운십",
        "보로",
        "패리시",
        "지구",
        "학군",
    }
)
PLACE_EN = frozenset(
    {
        "county",
        "city",
        "town",
        "township",
        "borough",
        "parish",
        "district",
    }
)
PLACE_EN_TO_KO: dict[str, tuple[str, ...]] = {
    "county": ("카운티", "군"),
    "city": ("시",),
    "town": ("타운", "읍"),
    "township": ("타운십",),
    "borough": ("보로",),
    "parish": ("패리시",),
    "district": ("지구", "학군"),
}

# School-type Hangul that may attach only when the EN seed names a school.
KO_SCHOOL = frozenset({"초등학교", "중학교", "고등학교", "학교"})
SCHOOL_EN_RE = re.compile(r"(?i)\b(elementary|middle|high)?\s*school\b")

# Legal org suffixes — strip before comparing firm cores; KO often prefixes.
ORG_SUFFIX_EN = frozenset(
    {
        "llc",
        "l.l.c",
        "inc",
        "incorporated",
        "corp",
        "corporation",
        "ltd",
        "limited",
        "llp",
        "plc",
        "co",
        "company",
    }
)
ORG_SUFFIX_KO = frozenset(
    {
        "유한책임회사",
        "유한회사",
        "주식회사",
        "합자회사",
        "합명회사",
        "법인",
        "회사",
    }
)
ORG_SUFFIX_EN_TO_KO: dict[str, tuple[str, ...]] = {
    "llc": ("유한책임회사", "유한회사"),
    "l.l.c": ("유한책임회사", "유한회사"),
    "inc": ("주식회사",),
    "incorporated": ("주식회사",),
    "corp": ("주식회사", "코퍼레이션"),
    "corporation": ("주식회사", "코퍼레이션"),
    "ltd": ("유한회사",),
    "limited": ("유한회사",),
    "llp": ("유한책임조합", "합자회사"),
    "co": ("회사", "주식회사"),
    "company": ("회사", "주식회사"),
}

# Contract role / defined-term glosses (EN lemma → KO stems).
ROLE_EN_TO_KO: dict[str, tuple[str, ...]] = {
    "plaintiff": ("원고",),
    "defendant": ("피고",),
    "petitioner": ("청구인", "신청인"),
    "respondent": ("피청구인", "피신청인"),
    "appellant": ("항소인",),
    "appellee": ("피항소인",),
    "licensee": ("라이선스 수여자", "피면허인", "허가권자"),
    "licensor": ("라이선스 허여자", "면허권자"),
    "county": ("카운티",),  # defined-term short form after (the "County")
    "board": ("위원회", "이사회"),
    "court": ("법원",),
    "employer": ("고용주",),
    "employee": ("직원", "근로자"),
}

# Hangul that must never be treated as a transliteration hit or neighbor.
KO_PAIR_STOP = frozenset(
    {
        "위치한",
        "이하",
        "법인인",
        "정치적",
        "하부",
        "조직이자",
        "사이에",
        "체결되었다",
        "통칭하여",
        "한다",
        "라이선스",
        "수여자",
        "당사자",
        "알려진",
        "건물",
        "보유하고",
        "있으며",
        "그리고",
        "록빌의",
        "완전소유권을",
        "또는",
        "및",
        "장학금",
        "전미",
        "필요한",
        "자금을",
        "위원회에",
        "지원하는",
        "대상",
        "서비스",
        "모든",
        "물건",
        "물건이나",
        "부착된",
        "연방",
        "시스템",
        "구역",
        "제공하는",
        "관련하여",
        "만료되",
        "마련하",
        "일반",
        "부서",
        "부동산",
        "위원회",
        "위원회가",
        "프로그램",
        "개선",
        "에는",
        # Extra false-friend / prose stems from pairing audits + literature.
        "김치",
        "사이",
        "따라",
        "경우",
        "기간",
        "비용",
        "시설",
        "운영",
        "권리",
        "책임",
        "추가",
        "부가",
        "답변할",
    }
)

# Latin boilerplate stripped before transliteration matching.
LATIN_STOP = frozenset(
    "a an the and or of to in on at for by with from as is are was were be "
    "been being this that these those which who whom whose into onto upon "
    "under over between among during without within about against through "
    "has have had having do does did doing will would shall should can could "
    "may might must need known knowns located eligible enrolled simple title "
    "building school room rooms suite county state service services department "
    "general real estate federal program programs licensee license additional "
    "fee board education premises zone area system systems property attached "
    "all any every within related providing plaintiff defendant petitioner "
    "respondent appellant appellee employer employee company".split()
)

# Common irregular Korean-surname romanizations (EN form → Hangul surname).
# Used when matching PERSON seeds; not a full phonebook.
KO_SURNAME_ROMAN: dict[str, tuple[str, ...]] = {
    "kim": ("김",),
    "gim": ("김",),
    "lee": ("이",),
    "yi": ("이",),
    "rhee": ("이",),
    "park": ("박",),
    "pak": ("박",),
    "bak": ("박",),
    "choi": ("최",),
    "choe": ("최",),
    "jung": ("정",),
    "jeong": ("정",),
    "chung": ("정",),
    "kang": ("강",),
    "gang": ("강",),
    "cho": ("조",),
    "jo": ("조",),
    "yoon": ("윤",),
    "yun": ("윤",),
    "jang": ("장",),
    "chang": ("장",),
    "lim": ("임",),
    "im": ("임",),
    "yim": ("임",),
    "han": ("한",),
    "oh": ("오",),
    "seo": ("서",),
    "suh": ("서",),
    "shin": ("신",),
    "sin": ("신",),
    "kwon": ("권",),
    "gwon": ("권",),
    "hwang": ("황",),
    "ahn": ("안",),
    "an": ("안",),
    "song": ("송",),
    "yu": ("유",),
    "yoo": ("유",),
    "ryu": ("류",),
    "hong": ("홍",),
    "moon": ("문",),
    "mun": ("문",),
}


@dataclass(frozen=True, slots=True)
class EntityAlias:
    """Known EN party/place token → expected Hangul stem(s)."""

    latin: str
    hangul: tuple[str, ...]
    kind: str = "party"  # party | place | school | locality | role


# Montgomery / Two Column-proven aliases. Matching is stem-based (startswith).
ENTITY_ALIASES: tuple[EntityAlias, ...] = (
    EntityAlias("montgomery", ("몽고메리", "몬고메리"), "party"),
    EntityAlias("kids", ("키즈",), "party"),
    EntityAlias("adventures", ("어드벤처스",), "party"),
    EntityAlias("wheaton", ("휘튼",), "party"),
    EntityAlias("woods", ("우즈",), "party"),
    EntityAlias("rockville", ("록빌",), "locality"),
    EntityAlias("county", ("카운티",), "place"),
    EntityAlias("elementary", ("초등",), "school"),
    EntityAlias("licensee", ("피면허인", "허가권자", "수여자"), "role"),
    EntityAlias("licensor", ("면허권자", "허여자"), "role"),
)


def latin_seed_tokens(text: str) -> list[str]:
    return [
        tok
        for tok in re.findall(r"[A-Za-z]+", text)
        if len(tok) >= 3 and tok.casefold() not in LATIN_STOP
    ]


def hangul_core(token: str) -> str:
    """Strip Two Column glue + case particles / honorifics before matching."""
    hangul = re.sub(r"[^가-힣]", "", token or "")
    for particle in (
        "과의",
        "에는",
        "에서",
        "으로",
        "로서",
        "와의",
        "이하",
        "께서",
        "부터",
        "까지",
        "와",
        "과",
        "의",
        "을",
        "를",
        "이",
        "가",
        "은",
        "는",
        "도",
        "만",
        "에",
        "로",
        "씨",
        "님",
        "군",
        "양",
    ):
        if hangul.endswith(particle) and len(hangul) - len(particle) >= 2:
            hangul = hangul[: -len(particle)]
            break
    return hangul


def state_prefixes_in(text: str) -> list[str]:
    """Hangul prefixes for any US state named in ``text`` (longest key first)."""
    out: list[str] = []
    matched_keys: list[str] = []
    compact = re.sub(r"[^a-z]", "", text.casefold())
    # Prefer longer keys so westvirginia wins over virginia.
    for key, prefix in sorted(STATE_HANGUL_PREFIX.items(), key=lambda kv: -len(kv[0])):
        if key == "columbia" and "districtofcolumbia" not in compact:
            # Bare "Columbia" is too ambiguous (university, country, etc.).
            continue
        if key not in compact or prefix in out:
            continue
        # Skip keys that are proper substrings of an already-matched longer key.
        if any(key != mk and key in mk for mk in matched_keys):
            continue
        out.append(prefix)
        matched_keys.append(key)
    for tok in re.findall(r"[A-Za-z]+", text):
        key = tok.casefold()
        prefix = STATE_HANGUL_PREFIX.get(key)
        if not prefix or prefix in out:
            continue
        if any(key != mk and key in mk for mk in matched_keys):
            continue
        out.append(prefix)
        matched_keys.append(key)
    return out


def alias_hangul_for(latin: str) -> tuple[str, ...]:
    key = latin.casefold().rstrip(".")
    for alias in ENTITY_ALIASES:
        if alias.latin == key:
            return alias.hangul
    if key in PLACE_EN_TO_KO:
        return PLACE_EN_TO_KO[key]
    if key in ORG_SUFFIX_EN_TO_KO:
        return ORG_SUFFIX_EN_TO_KO[key]
    if key in ROLE_EN_TO_KO:
        return ROLE_EN_TO_KO[key]
    if key in KO_SURNAME_ROMAN:
        return KO_SURNAME_ROMAN[key]
    prefix = STATE_HANGUL_PREFIX.get(key)
    if prefix:
        return (prefix,)
    return ()


def hangul_matches_latin(hangul: str, latin: str, *, min_ratio: float = 0.70) -> bool:
    """True when Hangul is a known alias/state stem or sounds like ``latin``.

    Gazetteer / alias hits win even for stems that also appear on the stop
    list (e.g. Board→위원회). The stop list only vetoes the fuzzy tier.
    """
    core = hangul_core(hangul)
    if not core:
        return False
    key = latin.casefold().rstrip(".")
    for stem in alias_hangul_for(latin):
        if core == stem or core.startswith(stem) or stem.startswith(core):
            # Single-syllable surnames (김) match only exactly — not 김치.
            if len(stem) == 1 and core != stem:
                continue
            return True
    if key in PLACE_EN and core in KO_PLACE:
        return True
    if SCHOOL_EN_RE.search(latin) and core in KO_SCHOOL:
        return True
    if key in ORG_SUFFIX_EN and core in ORG_SUFFIX_KO:
        return True
    # Fuzzy tier — stopwords and short stems stay out.
    if len(core) < 2 or core in KO_PAIR_STOP:
        return False
    from difflib import SequenceMatcher

    from redactor.detection.korean import (
        _consonant_skeleton_hangul,
        _consonant_skeleton_latin,
    )

    a = _consonant_skeleton_hangul(core)
    b = _consonant_skeleton_latin(latin)
    return bool(a and b) and SequenceMatcher(None, a, b).ratio() >= min_ratio


def expected_hangul_stems(seed_text: str) -> list[str]:
    """Stems a Two Column partner for ``seed_text`` should cover (for tests)."""
    stems: list[str] = []
    for tok in latin_seed_tokens(seed_text):
        for stem in alias_hangul_for(tok):
            if stem not in stems and len(stem) >= 2:
                stems.append(stem)
    # Also scan raw tokens for place/org suffixes stripped by LATIN_STOP.
    for tok in re.findall(r"[A-Za-z.]+", seed_text):
        key = tok.casefold().rstrip(".")
        for stem in alias_hangul_for(key):
            if stem not in stems and len(stem) >= 2:
                stems.append(stem)
    for prefix in state_prefixes_in(seed_text):
        if prefix not in stems:
            stems.append(prefix)
    if re.search(r"(?i)\b(county|city|town|township)\b", seed_text):
        if "카운티" not in stems:
            stems.append("카운티")
    if SCHOOL_EN_RE.search(seed_text) and "초등학교" not in stems:
        stems.append("초등학교")
    return stems


_DEFINED_TERM_EN_RE = re.compile(
    r"""(?ix)
    \(\s*(?:the\s+)?["“”'](?P<alias>[^"“”']{2,40})["“”']\s*\)
    | \bhereinafter\s+(?:referred\s+to\s+as\s+)?["“”'](?P<alias2>[^"“”']{2,40})["“”']
    """
)
_DEFINED_TERM_KO_RE = re.compile(
    r"""(?x)
    \(\s*이하\s*["“”'](?P<alias>[^"“”']{1,40})["“”']
    (?:라\s*한다|라\s*함)?\s*\)
    | 이하\s*["“”'](?P<alias2>[^"“”']{1,40})["“”']
    (?:라\s*한다|라\s*함)?
    """
)


def extract_defined_term_aliases(text: str) -> list[str]:
    """Surface forms bound by (the \"County\") / (이하 \"카운티\") templates."""
    out: list[str] = []
    for rx in (_DEFINED_TERM_EN_RE, _DEFINED_TERM_KO_RE):
        for m in rx.finditer(text):
            alias = (m.groupdict().get("alias") or m.groupdict().get("alias2") or "").strip()
            if alias and alias not in out:
                out.append(alias)
    return out


@dataclass(frozen=True, slots=True)
class DefinedTermBinding:
    """EN short alias ↔ KO short alias from Two Column definition clauses."""

    en_alias: str
    ko_alias: str


def _aliases_crosswalk(en_alias: str, ko_alias: str) -> bool:
    """True when the EN/KO defined-term labels name the same role/place."""
    en_key = en_alias.casefold().strip()
    ko_core = hangul_core(ko_alias)
    if not en_key or not ko_core:
        return False
    if hangul_matches_latin(ko_core, en_alias):
        return True
    for stem in alias_hangul_for(en_alias):
        if ko_core == stem or ko_core.startswith(stem):
            return True
    # Role gloss tables (County↔카운티, Board↔위원회, …).
    for stem in ROLE_EN_TO_KO.get(en_key, ()):
        if ko_core == stem or stem in ko_core:
            return True
    for stem in PLACE_EN_TO_KO.get(en_key, ()):
        if ko_core == stem or ko_core.startswith(stem):
            return True
    return False


def collect_defined_term_bindings(text: str) -> list[DefinedTermBinding]:
    """Pair EN/KO definition aliases that crosswalk (County↔카운티)."""
    en_aliases: list[str] = []
    ko_aliases: list[str] = []
    for m in _DEFINED_TERM_EN_RE.finditer(text):
        alias = (m.groupdict().get("alias") or m.groupdict().get("alias2") or "").strip()
        if alias and alias not in en_aliases:
            en_aliases.append(alias)
    for m in _DEFINED_TERM_KO_RE.finditer(text):
        alias = (m.groupdict().get("alias") or m.groupdict().get("alias2") or "").strip()
        if alias and alias not in ko_aliases:
            ko_aliases.append(alias)
    bindings: list[DefinedTermBinding] = []
    used_ko: set[str] = set()
    for en in en_aliases:
        for ko in ko_aliases:
            if ko in used_ko:
                continue
            if _aliases_crosswalk(en, ko):
                bindings.append(DefinedTermBinding(en_alias=en, ko_alias=ko))
                used_ko.add(ko)
                break
    return bindings


def binding_surfaces(binding: DefinedTermBinding) -> list[str]:
    """Surfaces to redact once the binding's party is accepted."""
    surfaces = [binding.en_alias, binding.ko_alias]
    # Also the Hangul core without particles the PDF may glue on.
    core = hangul_core(binding.ko_alias)
    if core and core not in surfaces:
        surfaces.append(core)
    return surfaces


# ---------------------------------------------------------------------------
# Canonical money amounts (pair $1,234 ↔ 1,234달러 / 1만 2천 원)
# ---------------------------------------------------------------------------
_EN_MONEY_RE = re.compile(
    r"""(?ix)
    (?P<cur>\$|usd|us\$|eur|€|gbp|£|krw|₩)?\s*
    (?P<num>\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)
    \s*(?P<suf>k|m|usd|dollars?|euros?|pounds?|원|달러|불)?
    """
)
_KO_MANEOK_RE = re.compile(
    r"(?P<uk>\d+(?:\.\d+)?)\s*억|(?P<man>\d+(?:\.\d+)?)\s*만|(?P<cheon>\d+(?:\.\d+)?)\s*천"
)


def parse_money_amount(text: str) -> tuple[str, float] | None:
    """Return (currency_code, numeric_value) or None if not parseable."""
    compact = " ".join(text.split())
    if not compact:
        return None
    # Korean 만/억/천 compounds (may combine).
    if re.search(r"[억만천]", compact) and re.search(r"\d", compact):
        total = 0.0
        matched = False
        for m in _KO_MANEOK_RE.finditer(compact):
            matched = True
            if m.group("uk"):
                total += float(m.group("uk")) * 100_000_000
            if m.group("man"):
                total += float(m.group("man")) * 10_000
            if m.group("cheon"):
                total += float(m.group("cheon")) * 1_000
        # Trailing plain 원 amount without 만/억.
        plain = re.search(r"(?<![억만천])(?P<n>\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+)(?:\s*원)?\s*$", compact)
        if plain and not re.search(r"[억만천]", plain.group(0)):
            # Only add plain digits if no 만/억 was present in that tail — skip if already counted.
            pass
        if matched and total > 0:
            return ("KRW", total)
    m = _EN_MONEY_RE.search(compact)
    if not m:
        return None
    raw = m.group("num").replace(",", "")
    try:
        value = float(raw)
    except ValueError:
        return None
    suf = (m.group("suf") or "").casefold()
    cur = (m.group("cur") or "").casefold()
    if suf in {"k"}:
        value *= 1_000
    elif suf in {"m"}:
        value *= 1_000_000
    if cur in {"$", "usd", "us$"} or suf in {"usd", "dollar", "dollars", "달러", "불"}:
        currency = "USD"
    elif cur in {"€", "eur"} or suf in {"euro", "euros"}:
        currency = "EUR"
    elif cur in {"£", "gbp"} or suf in {"pound", "pounds"}:
        currency = "GBP"
    elif cur in {"₩", "krw"} or suf in {"원"}:
        currency = "KRW"
    else:
        currency = "USD" if "$" in compact else ("KRW" if "원" in compact else "UNK")
    return (currency, value)


def money_status_key(text: str) -> str | None:
    parsed = parse_money_amount(text)
    if not parsed:
        return None
    currency, value = parsed
    # Cent-level quantization avoids float noise on currency.
    return f"{currency}:{value:.2f}"
