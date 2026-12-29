# Blackbar design history and open work

How the current design was arrived at (Dec 2026): a survey of the open-source
redaction field, a record of what Blackbar does as well or better, and the
improvement backlog in priority order. Written as a hand-off. Nothing here
changes behaviour.

## The field

Redaction tools in the open-source field cluster around a handful of
capabilities. The backlog below tracks where Blackbar stands on each; the
detailed survey of the individual tools is kept in the working notes.

- **Detecting redactions that were already there** — a source file can arrive
  with black boxes hiding still-selectable text underneath.
- **High-assurance export** — rebuilding a page as raw pixels so nothing is
  hidden beneath a text layer.
- **Text-layer rewrite and metadata scrub** — regex substitution over the text
  layer plus field-by-field Document Info / XMP rewriting.
- **Policy engines** — per-category strategies (redact, mask, replace, encrypt)
  with confidence thresholds and ignored terms.
- **Detecting weak prior redactions** — a highlight or an unfilled box.
- **Pixels over blur** — pixelation and blur are reversible, so pixels must be
  destroyed, not blurred.
- **Fail-closed OOXML handling** — OLE/ActiveX/VBA/signature safety and
  style-preserving cross-run replacement.
- **Curated regex pattern packs** with checksum and context validation.
- **A human-review workbench** — batch runs, configurable schemas, model assist.

## What Blackbar does as well or better

True stream removal + pixel destroy, metadata/attachment/bookmark/link/annotation
scrub, independent re-extraction (MuPDF, pdfminer as confirmatory second), re-OCR of
scanned pages, image re-check, Office carrier re-read, pinned SHA-256 part
downloads, loopback/Host/Origin checks, per-run token, `0700/0600` files, honest
limitations matrix, 1,300+ tests. These are the engine's own guarantees; the
survey above is what the field looks like around them.

## Open improvements, in priority order

### P1 — leak scan for redactions that were already there
A source PDF may already contain black boxes with selectable text beneath them.
Blackbar verifies its own accepted text but does not say "this file arrived with 3
fake redactions".
- `src/redactor/pdf/bad_redactions.py`; for each page use PyMuPDF
  `page.get_text("dict")` spans + `page.get_drawings()` filled rects; a span is
  "covered" when an opaque fill rect strictly overlaps >= 50 % of the span bbox
  and is painted after it (order by `seqno` if present, else appearance order).
- Return `[{page, bbox, text}]`. Skip text that is itself white-on-white unless
  asked. Do not count Blackbar's own export boxes (run only on upload).
- Wire: `GET /api/v1/documents/{id}/leaks`, show in `WarningsBar`, mention in
  `receipt.json` as `source_had_covered_text: n`.
- Tests: build a two-page PDF with PyMuPDF (text, then opaque rect on top); one
  clean page, one covered. Add a corpus file if practical.

### P1 — image-only "flatten" export style
For digital PDFs, offer an export style that renders each page to pixels (e.g.
200–300 dpi) and rebuilds a PDF with no text layer. It is the blunt guarantee
when a client wants certainty over fidelity; keep the existing removal path as
default. Fail closed if any page fails to render. Receipt records the style and a
per-page pixel hash.

### P2 — named redaction policies and masks — DONE, see "Done in this pass"
- ~~Per-matter policy file (JSON) selecting categories and a strategy per category~~
- ~~`mask` display label in the manifest; original kept in manifest only~~
- Still open: policy import/export in the UI (CLI + API land first; the UI can
  drop in a policy picker later).

### P2 — batch mode + shared watchlist — DONE at `e5a2787`
Run detection over N files with the same watchlist/policy, review queue across
documents. Shipped: `src/redactor/batch.py` + `redactor batch` CLI (per-doc
receipts, summary line). Still open from this item: cross-document review queue
in the UI and LLM/VLM assist (workbench extras).

### P3 — parser isolation for untrusted PDFs
PyMuPDF/LibreOffice/Tesseract run in-process (LibreOffice as subprocess). Note in
`THREAT_MODEL.md` that a hostile PDF is parsed by these; optional hardening:
run conversion in a child process with resource limits. Not a rewrite.

### P3 — engineering
- **CI added** (`.github/workflows/ci.yml`): frontend tests+build on ubuntu (green),
  python `pytest -m "not slow"` on ubuntu. What the runner needs: `fonts-noto-cjk`,
  `tesseract-ocr`, `tesseract-ocr-kor`, `pip install -e '.[dev,proof]'`, and the
  two spaCy downloads with retry (GitHub release fetch is flaky). Result on
  ubuntu: 4295 passed, 40 skipped, 1 deselected — an OCR end-to-end test
  (`test_scanned_detection_via_ocr`) is deselected; the step is
  `continue-on-error` until the OCR tests are made font/runner independent. Locally on Windows: frontend 118/118,
  python 4192 passed / 46 failed (mode-bit and LibreOffice/chromium dependent).
- Warm the spaCy/GLiNER detectors once per process instead of per `build_engine`
  call; cap concurrent detection jobs.
- Stream 200 MB uploads to disk instead of `b"".join` in memory.
- **CSP hashed** (P3, DONE at `e5a2787`): frontend CSP no longer needs
  `script-src 'unsafe-inline'`; the Vite bundle is hashed. Parser-isolation note
  landed in `docs/THREAT_MODEL.md` the same commit.

## Done in this pass
- `.github/workflows/ci.yml` (new).
- `docs/IMPROVEMENTS.md` (this file).
- Leak scan (P1): `src/redactor/pdf/bad_redactions.py`, `GET /api/v1/documents/{id}/leaks`,
  `WarningsBar` surface, `receipt.json` field `source_had_covered_text`.
- Flatten export (P1): `flatten_to_images()` in `src/redactor/pdf/render.py` (300 dpi,
  fail closed), `--flatten` CLI flag, `flatten` field on the export API, and a
  "Flatten export" checkbox in the UI. Receipt records `flatten` + `flatten_page_hashes`.
- `--require-reviewed` CLI flag (P3): exits 1 while proposals are unreviewed.
- Pattern coverage benchmark (P2): `src/redactor/pattern_benchmark.py` +
  annotated pack `src/redactor/data/pattern_pack.json` (125 entries, 66 rules).
  Run `.venv/bin/python -m redactor.pattern_benchmark [pack.json]
  [--engine regex|deterministic|enhanced]` from the repo root; exit 1 while any
  rule is below the 0.70 recall floor. Attribution via `TextSpan.rule_id`
  stamped by the regex engine; entries may pin `category`. Shipped at
  recall/precision 1.000; tests in `tests/test_pattern_benchmark.py`.
- Named redaction policies (P2): `src/redactor/policies.py` — per-category
  strategies (`black`, `label`, `pseudonym`, `mask`, `hash`) in one JSON file.
  `mask` draws a tail display ("•••••-4301") with the original recorded in the
  sensitive manifest only (`masked_originals`); `hash` draws a salted SHA-256
  prefix for cross-document linkage, salt minted once and written back to the
  file (`ensure_salt`). Reachable via `redact --policy POLICY.json` and an API
  `policy: "<name>"` field resolved against `settings.policies_dir`
  (`~/.config/blackbar/policies`). Manifest records `policy` + `masked_originals`
  (receipt-safe allowlist unchanged). Tests in `tests/test_policies.py`.