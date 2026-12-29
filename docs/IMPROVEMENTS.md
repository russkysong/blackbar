# What competitors do, and what Blackbar should borrow

Review of open-source redaction tools (Dec 2026). Written as a hand-off: what was
done, what is still open, and how to do it. Nothing here changes behaviour.

## Competitors studied

| Repo | Method worth taking |
|---|---|
| `freelawproject/x-ray` | Finds **bad redactions**: any text span lying under an opaque filled rectangle is reported (bbox + text). PyMuPDF text spans vs. drawings. Free Law Project runs it over CourtListener PDFs. |
| `freedomofpress/dangerzone` (successor of `firstlookmedia/pdf-redact-tools`) | High-assurance path: convert each page to raw pixels in a sandbox, then rebuild a PDF outside it. Image-only output has no hidden text layer. Also strips metadata. |
| `JoshData/pdf-redactor` | Text-layer rewrite with regex substitution (`SSN -> XXX-XX-XXXX`), field-by-field Document Info/XMP metadata rewrite, plain-text annotations and link-URL redaction. Pure Python. |
| `philterd/phileas` | Policy engine (PhiSQL): per-entity **strategies** (redact, mask, replace, encrypt, anonymize), per-filter confidence thresholds, ignored terms, pre/post filters, GLiNER NER. |
| `OpLumina/unredact.py` | Detects weak existing redactions (black highlight, unfilled box). |
| `sam247/openredaction` | 570+ curated regex patterns; checksum + context validation; several redaction modes. Regex-first, local. |
| `ttttccxxui/DataInfra-RedactionEverything` | Workbench: human review, batch, configurable industry schemas, local LLM/VLM assist. |
| `caipeijia833/doc-redaction` | Fail-closed OOXML handling (OLE/ActiveX/VBA/signatures), style-preserving cross-run replacement, OCR verification of rendered pages, 1 GiB files. |
| `BishopFox/unredacter` | Proof that pixelation/blur is reversible — keep pixel **destroy**, never blur. |

## What Blackbar already does as well or better

True stream removal + pixel destroy, metadata/attachment/bookmark/link/annotation
scrub, independent re-extraction (MuPDF, pdfminer as confirmatory second), re-OCR of
scanned pages, image re-check, Office carrier re-read, pinned SHA-256 part
downloads, loopback/Host/Origin checks, per-run token, `0700/0600` files, honest
limitations matrix, 1,300+ tests. Keep those.

## Open improvements, in priority order

### P1 — leak scan for redactions that were already there (from x-ray)
A source PDF may already contain black boxes with selectable text beneath them.
Blackbar verifies its own accepted text but does not say "this file arrived with 3
fake redactions".
- New: `src/redactor/pdf/bad_redactions.py`; for each page use PyMuPDF
  `page.get_text("dict")` spans + `page.get_drawings()` filled rects; a span is
  "covered" when an opaque fill rect strictly overlaps >= 50 % of the span bbox
  and is painted after it (order by `seqno` if present, else appearance order).
- Return `[{page, bbox, text}]`. Skip text that is itself white-on-white unless
  asked. Do not count Blackbar's own export boxes (run only on upload).
- Wire: `GET /api/v1/documents/{id}/leaks`, show in `WarningsBar`, mention in
  `receipt.json` as `source_had_covered_text: n`.
- Tests: build a two-page PDF with PyMuPDF (text, then opaque rect on top); one
  clean page, one covered. Add a corpus file if practical.

### P1 — image-only "flatten" export style (from dangerzone / pdf-redact-tools)
For digital PDFs, offer an export style that renders each page to pixels (e.g.
200–300 dpi) and rebuilds a PDF with no text layer. It is the blunt guarantee
when a client wants certainty over fidelity; keep the existing removal path as
default. Fail closed if any page fails to render. Receipt records the style and a
per-page pixel hash.

### P2 — named redaction policies and masks (from phileas / pdf-redactor) — DONE, see "Done in this pass"
- ~~Per-matter policy file (JSON) selecting categories and a strategy per category~~
- ~~`mask` display label in the manifest; original kept in manifest only~~
- Still open: policy import/export in the UI (CLI + API land first; the UI can
  drop in a policy picker later).

### P2 — batch mode + shared watchlist (from RedactionEverything) — DONE at `e5a2787`
Run detection over N files with the same watchlist/policy, review queue across
documents. Shipped: `src/redactor/batch.py` + `redactor batch` CLI (per-doc
receipts, summary line). Still open from this item: cross-document review queue
in the UI and LLM/VLM assist (workbench extras).

### P3 — parser isolation for untrusted PDFs (from dangerzone)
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
