"""The pattern-coverage benchmark: per-rule recall/precision over a pack.

The benchmark answers one question — does the regex layer actually catch what
the annotated pack says it should? These tests pin the scoring mechanics:
attribution by rule_id, negative look-alikes, the weak-rule floor, the report
shape, and the CLI exit codes.
"""

from __future__ import annotations

import json
from pathlib import Path

from redactor.detection.engine import build_engine
from redactor.pattern_benchmark import (
    DEFAULT_PACK_PATH,
    BenchmarkResult,
    Entry,
    RuleScore,
    format_report,
    load_pack,
    main,
    run_pack,
)


# --- the shipped pack --------------------------------------------------------


def test_shipped_pack_loads_and_scores_clean():
    entries = load_pack(DEFAULT_PACK_PATH)
    assert entries
    result = run_pack(entries)
    assert result.entries_total == len(entries)
    # Every rule_id in the pack exists in the engine and fires on its value.
    assert result.unknown_rules == []
    assert result.weak_rules() == []
    assert result.recall == 1.0
    assert result.precision == 1.0


# --- scoring mechanics -------------------------------------------------------


def test_hit_is_caught_and_missed_hits_are_recorded():
    engine = build_engine("regex")
    result = run_pack(
        [
            Entry("identifiers.phone", "555-123-4567"),
            Entry("identifiers.phone", "not a phone"),
        ],
        engine=engine,
    )
    score = result.scores["identifiers.phone"]
    assert score.hits_total == 2
    assert score.hits_caught == 1
    assert score.hits_missed == ["not a phone"]
    assert score.recall == 0.5


def test_negative_lookalike_that_does_not_fire_stays_clean():
    engine = build_engine("regex")
    result = run_pack(
        [
            Entry("identifiers.account-number", "account no. 12345", kind="negative"),
            Entry("identifiers.account-number", "Account Number: 267-910020-12345"),
        ],
        engine=engine,
    )
    score = result.scores["identifiers.account-number"]
    assert score.hits_caught == 1
    assert score.fp_total == 0  # "account no. 12345" is too short to fire
    assert score.precision == 1.0


def test_negative_that_its_own_rule_fires_on_counts_against_precision():
    engine = build_engine("regex")
    result = run_pack(
        [
            Entry(
                "identifiers.account-number",
                "Account Number: 267-910020-12345",
                kind="negative",
            ),
        ],
        engine=engine,
    )
    score = result.scores["identifiers.account-number"]
    assert score.negatives_fired == ["Account Number: 267-910020-12345"]
    assert score.precision == 0.0
    assert score.is_weak()


def test_attribution_credits_a_rule_only_its_own_firings():
    engine = build_engine("regex")
    # The line fires bank-name-account; the bare kr-resident-id rule that
    # also matches the number gets no credit (merge keeps the bank span).
    result = run_pack(
        [
            Entry(
                "identifiers.bank-name-account",
                "Shinhan Bank 900-305-2234561",
                category="bank",
            ),
            Entry("identifiers.kr-resident-id", "Shinhan Bank 900-305-2234561"),
        ],
        engine=engine,
    )
    assert result.scores["identifiers.bank-name-account"].hits_caught == 1
    assert result.scores["identifiers.kr-resident-id"].hits_caught == 0


def test_entry_category_is_enforced():
    engine = build_engine("regex")
    # The value fires — as ORG. The entry demands bank, so it misses.
    result = run_pack(
        [
            Entry(
                "identifiers.bank-name-account",
                "Shinhan Bank 900-305-2234561",
                category="org",
            ),
        ],
        engine=engine,
    )
    assert result.scores["identifiers.bank-name-account"].hits_caught == 0


# --- weak-rule detection and the report ---------------------------------------


def test_weak_rules_are_listed_worst_first():
    result = BenchmarkResult()
    weak = RuleScore(rule_id="a.b", hits_total=2, hits_caught=0)
    ok = RuleScore(rule_id="c.d", hits_total=1, hits_caught=1)
    result.scores = {"a.b": weak, "c.d": ok}
    assert result.weak_rules() == [weak]


def test_format_report_shape():
    report = format_report(run_pack(load_pack(DEFAULT_PACK_PATH)))
    lines = report.splitlines()
    assert lines[0] == "=== Pattern coverage benchmark (rule-level) ==="
    assert lines[1].startswith("rule")
    assert any(line.startswith("OVERALL recall") for line in lines)
    # A clean pack has no below-the-floor section.
    assert not any("below the" in line for line in lines)


def test_format_report_lists_weak_rules():
    result = BenchmarkResult()
    result.scores = {"x.y": RuleScore(rule_id="x.y", hits_total=1, hits_caught=0)}
    report = format_report(result)
    assert "--- below the 0.70 floor ---" in report
    assert "x.y" in report


# --- CLI ----------------------------------------------------------------------


def _write_pack(tmp_path: Path, entries: list[dict]) -> Path:
    path = tmp_path / "pack.json"
    path.write_text(json.dumps({"entries": entries}))
    return path


def test_cli_exits_zero_on_a_clean_pack(tmp_path):
    pack = _write_pack(
        tmp_path, [{"rule_id": "identifiers.phone", "value": "555-123-4567"}]
    )
    assert main([str(pack)]) == 0


def test_cli_exits_one_when_a_rule_is_weak(tmp_path):
    pack = _write_pack(
        tmp_path, [{"rule_id": "identifiers.phone", "value": "not a phone"}]
    )
    assert main([str(pack)]) == 1