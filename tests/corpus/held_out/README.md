# Regression corpus (historical directory name: held_out)

These documents have informed pattern/NER tuning. They measure
regressions against known fixtures. Keep the directory name for
compatibility. Add authorized failure cases alongside matching
`{stem}.gt.json` labels; do not commit confidential client documents.

## What belongs here

The initial corpus (`../pdf`, `../docx`, …) is clean synthetic Western
contracts. This regression set stresses what those don't:

- **OCR-noisy scans** — photocopies, phone-captured PDFs, low-DPI scans where
  the detector must recover misread digits (see `recover_fuzzy_checksums`).
- **Non-US addresses** — UK/DE/JP postal formats, no ZIP.
- **Non-Western names** — Cyrillic, CJK, transliterated names NER may miss.
- **Korean / KO–EN hybrid** — `ko_*.md` covers admin notices, employment/NDA,
  lease, OCR form transcription, bilingual services, litigation complaints,
  and payroll/payment notices (이하 aliases, RRN/FRN/BRN, fullwidth digits,
  admin vs DOB vs payment-deadline dates).
- **Messy DOCX** — tracked changes, embedded tables, mixed scripts.

## Format

One document + one `.gt.json` per pair, same stem, e.g.
`lease_messy.pdf` + `lease_messy.gt.json`. The GT schema matches the rest of
the corpus (`{"spans": [{"text","category"}], "negatives": [...]}`). Any
document extension supported by `evaluation.read_canonical_text` works.

## Gate

`tests/test_detection.py::test_held_out_recall_floor` retains its historical
name and enforces deterministic recall ≥ 0.85, precision ≥ 0.70.
Add docs, then run:

    python -m pytest tests/test_detection.py -k held_out -q

to check regression coverage.
