"""ReDoS guard: every registered regex rule must finish quickly on adversarial input."""

from __future__ import annotations

import itertools
import time

import pytest

from redactor.detection.patterns import iter_regex_rules

ADVERSARIAL_INPUTS = [
    "a" * 10_000,
    "1" * 10_000,
    "-" * 10_000,
    "a-" * 5_000,
    "1 " * 5_000,
    "\u0020" * 10_000,
]

REDOS_BUDGET_MS = 50.0
MAX_MATCHES = 10_000


@pytest.mark.parametrize("rule", list(iter_regex_rules()), ids=lambda r: r.id)
@pytest.mark.parametrize("adversarial", ADVERSARIAL_INPUTS, ids=lambda s: f"{len(s)}chars")
def test_regex_rule_redos_budget(rule, adversarial: str):
    start = time.perf_counter()
    list(itertools.islice(rule.pattern.finditer(adversarial), MAX_MATCHES))
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms < REDOS_BUDGET_MS, (
        f"{rule.id} took {elapsed_ms:.1f}ms on {len(adversarial)}-char input"
    )
