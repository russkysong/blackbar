"""Pattern coverage benchmark: per-rule precision/recall over an annotated pack.

evaluation.py scores whole documents against a corpus GT; this scores the
regex layer rule by rule, which is what the P2 backlog asked for — a script
that runs the detector against an annotated pattern pack (identifiers, IBAN,
Luhn, national IDs, dates, addresses, names) and prints precision/recall per
rule id, so a pattern change is measured before it ships.

Method
------
- The pack is a list of entries: (rule_id, value, category, kind). ``kind`` is
  ``hit`` (the rule must fire on the value) or ``negative`` (a look-alike the
  rule must NOT fire on — "2200 0000 0000 0004" is not a Luhn-valid card).
- Attribution is by ``TextSpan.rule_id``, which PatternDetector stamps on every
  span it produces, so a rule's score is its own firings and nothing else. Two
  rules may legitimately fire on the same text (an SSN-shaped value next to a
  label hits both ssn-formatted and ssn-labeled); each is credited for its own
  behaviour.
- ``category`` on an entry is optional. When present it is enforced: a span
  must carry that category to count. Without it, a rule firing on a
  sibling category still counts — useful for rules whose output category is
  re-assigned downstream (``temporal.*`` rules are re-classified by
  ``dates.classify_date`` into DATE vs DATE_OPERATIVE).
- The default engine is ``regex``: NER and the heuristic detectors fire on
  prose, not on bare values, and this pack is bare values in labelled lines.
  ``--engine enhanced`` scores the full stack on the same pack.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path

from redactor.detection.engine import build_engine
from redactor.models import TextSpan

#: Recall/precision floor below which a rule is listed for review.
FLOOR = 0.70


@dataclass(frozen=True)
class Entry:
    rule_id: str
    value: str
    category: str | None = None
    kind: str = "hit"  # "hit" | "negative"


@dataclass
class RuleScore:
    rule_id: str
    hits_total: int = 0
    hits_caught: int = 0
    hits_missed: list[str] = field(default_factory=list)
    negatives_total: int = 0
    negatives_fired: list[str] = field(default_factory=list)

    @property
    def recall(self) -> float:
        return self.hits_caught / self.hits_total if self.hits_total else 1.0

    @property
    def precision(self) -> float:
        """Hits vs look-alikes this rule wrongly fired on. 1.0 when it fired
        on nothing at all (nothing to be wrong about, mirroring
        EvalResult.category_precision)."""
        denom = self.hits_caught + len(self.negatives_fired)
        return self.hits_caught / denom if denom else 1.0

    @property
    def fp_total(self) -> int:
        return len(self.negatives_fired)

    def is_weak(self) -> bool:
        fired = self.hits_caught + self.fp_total
        return self.recall < FLOOR or (fired and self.precision < FLOOR)


@dataclass
class BenchmarkResult:
    scores: dict[str, RuleScore] = field(default_factory=dict)
    entries_total: int = 0
    unknown_rules: list[str] = field(default_factory=list)

    @property
    def recall(self) -> float:
        tot = sum(s.hits_total for s in self.scores.values())
        caught = sum(s.hits_caught for s in self.scores.values())
        return caught / tot if tot else 0.0

    @property
    def precision(self) -> float:
        tp = sum(s.hits_caught for s in self.scores.values())
        fp = sum(s.fp_total for s in self.scores.values())
        return tp / (tp + fp) if tp + fp else 0.0

    def weak_rules(self) -> list[RuleScore]:
        """Rules below the floor, worst first — the review list."""
        return sorted(
            (s for s in self.scores.values() if s.is_weak()),
            key=lambda s: (s.recall, s.precision),
        )


def load_pack(path: Path) -> list[Entry]:
    """Load a JSON pack: {"entries": [{rule_id, value, category?, kind?}]}."""
    data = json.loads(path.read_text())
    out: list[Entry] = []
    for e in data["entries"]:
        out.append(
            Entry(
                rule_id=e["rule_id"],
                value=e["value"],
                category=e.get("category"),
                kind=e.get("kind", "hit"),
            )
        )
    return out


def _matches(entry: Entry, spans: list[TextSpan], text: str) -> list[TextSpan]:
    """Spans that fired on this entry's value, attributed to its rule.

    Attribution is by rule_id (set by PatternDetector); with an engine that
    does not stamp rule_id we fall back to "any span overlapping the value",
    which is the honest per-entry question but not per-rule.
    """
    start = text.find(entry.value)
    if start < 0:  # entry vanished from the text (shouldn't happen)
        return []
    end = start + len(entry.value)
    overlapping = [s for s in spans if s.start < end and s.end > start]
    if entry.category:
        overlapping = [
            s for s in overlapping if str(s.category) == entry.category
            or s.category.value == entry.category
        ]
    if any(s.rule_id is not None for s in overlapping):
        overlapping = [s for s in overlapping if s.rule_id == entry.rule_id]
    return overlapping


def run_pack(entries: list[Entry], engine=None) -> BenchmarkResult:
    """Score every entry against the engine's output.

    Each entry is scored on its own line of the pack text: values are atomic
    tokens or numbers, so one per line keeps offsets unambiguous and lets a
    rule that needs a label cue ("Passport No. X") see its own label.
    """
    engine = engine or build_engine("regex")
    result = BenchmarkResult(entries_total=len(entries))

    lines: list[str] = []
    line_starts: list[int] = []
    pos = 0
    for entry in entries:
        line = f"{entry.value}\n"
        lines.append(line)
        line_starts.append(pos)
        pos += len(line)
    # Rule-level attribution needs stamped spans. Detecting the concatenated
    # pack lets a longer cross-line match absorb a single-line rule hit in
    # the merge, and the absorbing span carries no rule_id — hits vanish from
    # their rule's score. Every pack line is one atomic value, so detect each
    # line on its own: the same unit the pack is built from, with full stamps.
    spans: list[TextSpan] = []
    for line, line_start in zip(lines, line_starts):
        for s in engine.detect(line):
            spans.append(
                s.model_copy(update={"start": s.start + line_start, "end": s.end + line_start})
            )

    known_ids = {getattr(s, "rule_id", None) for s in spans} - {None}
    # Per-rule attribution needs stamped spans; propagation/structure spans
    # carry no rule_id and belong to no rule's score. Only fall back to the
    # overlap-any rule for engines that stamp nothing at all.
    attributed = [s for s in spans if getattr(s, "rule_id", None) is not None]
    if not attributed:
        attributed = spans
    # line_starts are cumulative because every line carries its own "\n"; a
    # span belongs to exactly the line whose [start, end) contains it.
    for entry, line, line_start in zip(entries, lines, line_starts):
        sc = result.scores.setdefault(entry.rule_id, RuleScore(rule_id=entry.rule_id))
        if entry.kind == "hit":
            sc.hits_total += 1
        else:
            sc.negatives_total += 1
        sliced = [
            TextSpan(
                start=s.start - line_start,
                end=s.end - line_start,
                text=s.text,
                category=s.category,
                confidence=s.confidence,
                sources=s.sources,
                rule_id=s.rule_id,
            )
            for s in attributed
            if line_start <= s.start < line_start + len(line)
        ]
        fired = _matches(entry, sliced, line)
        if entry.kind == "hit":
            if fired:
                sc.hits_caught += 1
            else:
                sc.hits_missed.append(entry.value)
        else:
            if fired:
                sc.negatives_fired.append(entry.value)

    for rule_id in sorted(result.scores):
        sc = result.scores[rule_id]
        # A rule in the pack that never fires anywhere is a recall failure
        # worth surfacing; nothing else needs reporting here.
        if rule_id not in known_ids and sc.hits_total:
            result.unknown_rules.append(rule_id)
    return result


def format_report(result: BenchmarkResult) -> str:
    lines = ["=== Pattern coverage benchmark (rule-level) ==="]
    lines.append(f"{'rule':44s} recall   prec   notes")
    for rule_id in sorted(result.scores):
        s = result.scores[rule_id]
        notes = []
        if s.hits_missed:
            notes.append(f"missed: {', '.join(s.hits_missed[:4])}")
        if s.negatives_fired:
            notes.append(f"negatives fired: {', '.join(s.negatives_fired[:4])}")
        lines.append(
            f"{rule_id:44s} {s.hits_caught}/{s.hits_total:<3d}  {s.precision:.2f}   "
            + "; ".join(notes)
        )
    lines.append(
        f"OVERALL recall {result.recall:.3f}  precision {result.precision:.3f}  "
        f"({len(result.scores)} rules, {result.entries_total} entries)"
    )
    weak = result.weak_rules()
    if weak:
        lines.append(f"--- below the {FLOOR:.2f} floor ---")
        for s in weak:
            lines.append(
                f"  {s.rule_id}: recall {s.recall:.2f}, precision {s.precision:.2f}"
            )
    return "\n".join(lines)


DEFAULT_PACK_PATH = Path(__file__).parent / "data" / "pattern_pack.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Score the regex layer against an annotated pattern pack."
    )
    parser.add_argument(
        "pack", nargs="?", type=Path, default=DEFAULT_PACK_PATH,
        help="Pattern pack JSON (default: redactor/data/pattern_pack.json)",
    )
    parser.add_argument(
        "--engine", default="regex", choices=["regex", "deterministic", "enhanced"],
        help="Detection mode (default regex — the layer this pack scores)",
    )
    args = parser.parse_args(argv)
    entries = load_pack(args.pack)
    result = run_pack(entries, build_engine(args.engine))
    print(format_report(result))
    return 0 if not result.weak_rules() else 1


if __name__ == "__main__":
    raise SystemExit(main())