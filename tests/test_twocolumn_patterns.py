"""Table-driven harness for Two Column EN↔KO pairing patterns."""

from __future__ import annotations

import pytest

from redactor.pdf.twocolumn_patterns import (
    ENTITY_ALIASES,
    KO_PAIR_STOP,
    STATE_HANGUL_PREFIX,
    collect_defined_term_bindings,
    expected_hangul_stems,
    extract_defined_term_aliases,
    hangul_matches_latin,
    money_status_key,
    parse_money_amount,
    state_prefixes_in,
)

# Montgomery / Two Column-proven seeds → stems a partner must cover.
_MONTGOMERY_CASES = [
    ("MONTGOMERY COUNTY", ["몽고메리", "카운티"]),
    ("KIDS ADVENTURES", ["키즈", "어드벤처스"]),
    ("Wheaton Woods Elementary School", ["휘튼", "초등학교"]),
    ("Maryland", ["메릴랜드"]),
    ("Rockville Maryland", ["록빌", "메릴랜드"]),
    ("4510 Faroe Place, Rockville Maryland", ["록빌", "메릴랜드"]),
    ("Kids Adventures, LLC", ["키즈", "어드벤처스", "유한"]),
]


@pytest.mark.parametrize("seed,stems", _MONTGOMERY_CASES)
def test_expected_hangul_stems_montgomery(seed: str, stems: list[str]):
    got = expected_hangul_stems(seed)
    for stem in stems:
        assert any(stem in g for g in got), f"{seed!r} missing stem {stem!r}; got {got}"


@pytest.mark.parametrize(
    "hangul,latin",
    [
        ("몽고메리", "Montgomery"),
        ("카운티", "County"),
        ("키즈", "Kids"),
        ("어드벤처스", "Adventures"),
        ("휘튼", "Wheaton"),
        ("메릴랜드주", "Maryland"),
        ("록빌", "Rockville"),
        ("초등학교", "Elementary School"),
        ("유한책임회사", "LLC"),
        ("주식회사", "Inc"),
        ("원고", "Plaintiff"),
        ("김", "Kim"),
    ],
)
def test_hangul_matches_known_aliases(hangul: str, latin: str):
    assert hangul_matches_latin(hangul, latin)


@pytest.mark.parametrize(
    "hangul,latin",
    [
        ("위치한", "Wheaton"),
        ("서비스", "Services"),
        ("물건", "Maryland"),
        ("만료되", "Maryland"),
        ("대상", "County"),
        ("김치", "Kim"),
        ("서비스", "Maryland"),
    ],
)
def test_hangul_rejects_false_friends(hangul: str, latin: str):
    assert not hangul_matches_latin(hangul, latin)


def test_board_role_still_matches_via_gazetteer():
    # 위원회 is on the stop list for fuzzy expand, but Board→위원회 is a role hit.
    assert hangul_matches_latin("위원회", "Board")


def test_state_prefixes_maryland():
    assert state_prefixes_in("Maryland") == ["메릴랜드"]
    assert "메릴랜드" in state_prefixes_in("Rockville, Maryland 20853")


def test_state_prefixes_longest_wins():
    assert state_prefixes_in("West Virginia") == ["웨스트버지니아"]
    assert "버지니아" not in state_prefixes_in("West Virginia")


def test_all_fifty_states_present():
    # 50 states + DC variants — columbia / districtofcolumbia extras OK.
    assert len(STATE_HANGUL_PREFIX) >= 50


def test_entity_alias_table_covers_montgomery_parties():
    latin = {a.latin for a in ENTITY_ALIASES}
    for need in ("montgomery", "kids", "adventures", "wheaton", "rockville", "county"):
        assert need in latin


def test_pair_stop_blocks_prose_neighbors():
    for word in ("위치한", "또는", "장학금", "위원회", "서비스", "모든"):
        assert word in KO_PAIR_STOP


def test_defined_term_templates():
    en = extract_defined_term_aliases('Maryland (the "County") and Kids')
    assert "County" in en
    ko = extract_defined_term_aliases('몽고메리 카운티(이하 "카운티")와')
    assert "카운티" in ko


def test_collect_defined_term_bindings_county():
    text = (
        'MONTGOMERY COUNTY, Maryland (the "County") and KIDS.\n'
        '몽고메리 카운티(이하 "카운티")와 키즈.'
    )
    bindings = collect_defined_term_bindings(text)
    assert len(bindings) == 1
    assert bindings[0].en_alias == "County"
    assert bindings[0].ko_alias == "카운티"


@pytest.mark.parametrize(
    "text,currency,value",
    [
        ("$78.31", "USD", 78.31),
        ("78.31달러", "USD", 78.31),
        ("USD 1,234.50", "USD", 1234.50),
        ("1만 원", "KRW", 10_000.0),
        ("1억 2만", "KRW", 100_020_000.0),
    ],
)
def test_parse_money_amount(text: str, currency: str, value: float):
    parsed = parse_money_amount(text)
    assert parsed is not None
    assert parsed[0] == currency
    assert abs(parsed[1] - value) < 0.001


def test_money_status_key_pairs_en_ko_surfaces():
    assert money_status_key("$78.31") == money_status_key("78.31달러")
