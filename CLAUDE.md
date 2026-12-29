# blackbar — Claude Code notes

Deterministic PII redaction engine. Python reference implementation in `src/redactor/`
(read-only for port work); Rust crate being ported 1:1 into `crates/blackbar-core/`.

## Active work: Round 10 (patterns.rs port)

Read `docs/HANDOFF.md` first — it is the complete, verified handoff: goal, what's
already written, what to write, the authoritative source map, and pickup notes.
All canonical sources are IN THIS REPO (`src/redactor/detection/*.py`,
`crates/blackbar-core/src/rules_table.rs`); the handoff's `/workspace/round10/**`
paths are Hermes-side only and not visible to you — the note in the handoff's
source-map section says exactly which repo file replaces each slice. Do not
re-derive the Python; read it.

Order: `src/patterns.rs` → `src/dates.rs` → `src/precision.rs` → `tests/parity.rs`
(fixture dumped by the Python side) → `cargo check` → ONE commit (author russkysong) + push.

## Hard rules

- `src/redactor/**` is read-only. `src/rules_table.rs` is GENERATED — edit
  `scripts/extract_rules.py` / `scripts/gen_rules_table.py`, never the table.
- `crates/blackbar-core/src/rules_table.rs` is the source of truth for `Rule` field
  names/order and the `Validator` variant list.
- Patterns use fancy-regex constructs (lookbehinds, `(?i:)`, `(?-i:)`) — use the
  `fancy-regex` crate, not `regex`.
- Rust toolchain: `export PATH=$HOME/.cargo/bin:$PATH` (cargo 1.101.0, not on default PATH).
- Python for fixtures: `/root/blackbar/.venv/bin/python` (3.12).
- No top-level Cargo.toml; the crate is self-contained under `crates/blackbar-core/`.
- Match existing test/assertion style; no drive-by refactors.
- Repo git config is `anonymous <anonymous@users.noreply.github.com>`, so commit with
  `git commit --author="russkysong <russkysong@users.noreply.github.com>" -m ...`.
- The scaffolding + handoff artifacts are committed as prep (before your work):
  CLAUDE.md, docs/HANDOFF.md, .gitignore (+`crates/*/target/`), Cargo.toml/lock,
  the five existing src files, scripts/, docs/IMPROVEMENTS.md updates.
  Your round-10 commit is therefore PURELY the new Rust port files.
- Design history is complete: the prior-art survey and the round-by-round
  record live in docs/IMPROVEMENTS.md (public); the working notes behind them
  live Hermes-side at /workspace/reports/blackbar.md. The engine's method —
  rules, policies, checksum validators, verification gates — is Blackbar's
  own; the Rust port makes that ownership structural, not just stylistic.
- Still-open ideas after round 10: cross-doc review queue / LLM assist,
  policy picker in UI, warm detectors, streamed uploads.

## Environment

- HEAD `e5a2787` on main, in sync with origin. Untracked: `crates/`, `scripts/`.
- `crates/blackbar-core/target/` is gitignored. NOTE: the compiled deps under
  target/ live on the Hermes agent's machine — on a fresh clone the first
  `cargo check` fetches and compiles regex/fancy-regex/flate2/serde/sha2 from
  scratch (expect a few minutes; deps are already resolved in Cargo.lock if present).
- Machine may be CPU-saturated — serialize cargo runs in the foreground, no parallel jobs.

## After round 10

CREDITS.md + docs/METHOD.md, policy picker in UI, detection concurrency cap.