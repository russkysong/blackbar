# Detection levels

Blackbar finds candidate sensitive spans and turns them into **proposals** for human review. Export only redacts what you accept. Levels control **how hard we search**, not how sure we are about each hit.

## Levels

| Level | When | Engine mode | Layers |
|-------|------|-------------|--------|
| **Standard** (default) | Upload auto-scan, Detect / Re-detect | `deterministic` | Regex patterns, contract structure, spaCy NER (+ multilingual NER if installed) |
| **Thorough** (opt-in) | **Find more** in the UI, CLI `--thorough`, API `level: "thorough"` | `enhanced` | Standard + GLiNER only if `REDACTOR_GLINER_ENABLED=true` and installed; Presidio only if `REDACTOR_PRESIDIO_ENABLED=true` |

**Default is Standard.** Installing GLiNER or Presidio does not change the default. Thorough is never silent.

Measured on the labeled in-repo corpus, Standard is high precision (~0.99 recall / ~0.99 precision). Thorough can add candidates but tends to lower precision (person false positives, category confusions). Review Thorough results carefully.

## Measured accuracy (regression corpus)

The in-repo corpus is development/regression data. The directory `tests/corpus/held_out/` retains its historical name, but its failures have informed detector changes. It is therefore **not an untouched test set**, and its current scores do not establish real-world recall. The July measurement covered 15 fixtures (13 authored documents plus 2 rasterized scans), stressing non-US addresses, names, organization suffixes, identifiers, and varied document layouts; additional fixtures have since been added. Scoring is occurrence-level and category-strict (`src/redactor/evaluation.py`): a hit only counts when a single detected span of the same category fully covers the ground-truth occurrence.

Measured 2026-07-11 (`pytest tests/test_detection.py -k held_out`):

| Level | Recall | Precision | Offset-only recall / precision |
|-------|--------|-----------|-------------------------------|
| Standard (`deterministic`) | 1.000 | 0.929 | 1.000 / 0.933 |
| Thorough (`enhanced`, GLiNER) | 0.995 | 0.919 | 1.000 / 0.929 |

The first measurement (2026-07-10) came in at 0.805 recall / 0.818 precision at Standard — below the gate — with the gaps concentrated in non-US addresses (3/12), non-US org suffixes (K.K., B.V., OOO, Pte. Ltd., N.A. tagged person), and unlabeled identifiers (company numbers, UK sort codes, BICs). Those gaps were closed in the detector (postal-code-anchored address rules, suffix recategorization, cue-anchored identifier rules — not by softening the corpus), bringing Standard to the numbers above while the in-distribution corpus stayed at 1.000 / 1.000.

The regression gate (`tests/test_detection.py::test_held_out_recall_floor`, historical name retained) enforces recall ≥ 0.85 / precision ≥ 0.70 at Standard. Do not soften labels to pass it. New failure cases belong here as regression coverage.

## Sensitivity (separate)

After detection, each proposal gets a sensitivity tier for review priority:

| Tier | Meaning | Typical UI |
|------|---------|------------|
| **high** | Near-certain PII (email, phone, SSN, card, …) | Bulk-accept OK |
| **medium** | Normal review | Default |
| **low** | Weak (e.g. propagation-only names) | Show, no bulk-accept |
| **review** | Informational (operative dates, jurisdiction) | Not auto-redact |

Levels and sensitivity are independent. Thorough may add more low-tier proposals; Standard stays high-signal.

## API

```http
POST /api/v1/documents/{id}/detect
Content-Type: application/json

{ "level": "standard" }
```

| Field | Values | Notes |
|-------|--------|--------|
| `level` | `standard` \| `thorough` | Preferred. Default `standard` when omitted. |
| `deep` | boolean | Deprecated. `true` → thorough, `false` → standard. |

Response and document state include `detection.level` and `detection.mode` (engine: `deterministic` / `enhanced`).

## CLI

```bash
# Standard (default)
.venv/bin/redactor redact contract.pdf

# Thorough
.venv/bin/redactor redact contract.pdf --thorough
```

`--deep` is a hidden deprecated alias for `--thorough`. Headless `redact` accepts **all** proposals without review — prefer the UI for counsel work.

## Config (optional Thorough layers)

| Env | Default | Effect |
|-----|---------|--------|
| `REDACTOR_GLINER_ENABLED` | `false` | **Gate:** load/keep GLiNER only when true (and package installed). Thorough without this flag never pays GLiNER cold-start. Installing GLiNER from the app turns it on; the app can turn it off again. |
| `REDACTOR_GLINER_MODEL` | `urchade/gliner_small-v2.1` | Smaller default for faster Thorough cold; set `urchade/gliner_multi_pii-v1` for the larger PII label set. Model stays resident in-process after first Thorough detect. |
| `REDACTOR_GLINER_SCORE_THRESHOLD` | `0.60` | Higher = fewer weak NER hits |
| `REDACTOR_PRESIDIO_ENABLED` | `false` | Presidio stays off unless you opt in (measured precision cost). Installing it from the app opts in; the app can turn it off again. |
| `REDACTOR_SPACY_MODEL` | `en_core_web_md` | Standard NER model |
| `REDACTOR_ALLOW_MODEL_DOWNLOADS` | off | Blackbar forces Hugging Face and PaddleOCR libraries offline (`HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK`), so GLiNER and PaddleOCR load only cached files and make no network calls. Set to `1` only for a one-time model download, then unset it. |

Missing optional packages are a no-op for Thorough; the env chip reports what is installed.

## UI

1. **Upload** → auto Standard scan with progress overlay  
2. **Detect / Re-detect** → Standard again  
3. **Find more** → Thorough once (may be noisier; same replace behaviour as re-detect)  
4. Review by sensitivity → Preview → Export  

## Limits

- Detection is proposal generation, not a guarantee of complete redaction.  
- Counsel should still use search-and-redact, watchlists, and manual boxes for matter-specific terms. Watchlist **and** search-and-redact matching share the same robust matcher: case-insensitive, whole-term, Unicode-folded (fullwidth, dash/apostrophe variants), and tolerant of wraps/dashes (including hyphenated IDs split by OCR/space). Propagation of auto-detected surfaces stays exact.  
- Scanned/OCR pages can misread; low-confidence proposals need eyes.
- Default OCR is Tesseract. Optional PaddleOCR is explicit (`REDACTOR_OCR_BACKEND=paddle`) and still uses Tesseract OSD when language is `auto`. Test explicit-language Paddle independently of that dependency. Paddle 3.x line boxes over-redact a target inside a line; word boxes come from `text_word` when present. The 0.50 median-confidence gate is Tesseract-calibrated and is not recalibrated for Paddle. Adapter unit tests are not a production OCR reliability claim. There is no automatic quality-triggered Tesseract fallback.  
- See [LIMITATIONS.md](LIMITATIONS.md) and [COUNSEL_WORKFLOW.md](COUNSEL_WORKFLOW.md).
