# Threat model (local-first)

Blackbar is a **single-user localhost** tool. It is not multi-tenant SaaS.

## Assets

| Asset | Where | Sensitivity |
|-------|--------|-------------|
| Original upload | `.redactor-sessions/{id}/` | High |
| Proposals / decisions | `state.json` | High |
| Redacted export | `export/redacted.pdf` | Medium (should be safe) |
| Manifest | `export/manifest.json` | **Equal to original** (detected text, decisions, aliases) |
| Verification receipt | `export/receipt.json` | No original text; output PDF hash and review/check summary |
| Legend (replace mode) | `export/legend.json` mode 0600 | **Equal to original** |
| Pseudonym vault | `~/.config/blackbar/pseudonyms.json` | High (originals → fakes) |
| Watchlist | sessions dir `watchlist.json` | Medium |

## Trust boundary

![Redaction pipeline and its trust boundary](redaction-pipeline.svg)

- API binds to `127.0.0.1` by default. Do not expose it on a LAN without a strong app token and understanding residual risk.  
- Browser talks only to the local API.  
- Query-string tokens for PDF frames can appear in browser history — treat the machine as trusted.

## What we defend against

- **Accidental cloud upload of secrets** — human review + extraction-safety gate  
- **Cover-only “redaction”** — content removal + independent re-extract  
- **Sharing originals in audit files** — manifest and legend separated and UI-gated; a receipt omits original text, filenames, mappings, and free-form notes
- **PDF attachment/bookmark/link leakage** — those carriers and annotations are removed, then structurally checked before export
- **Stale or partial downloads** — review changes revoke exports; failed export attempts discard partial artifacts; API responses use `Cache-Control: no-store`
- **Installing optional parts** — Blackbar goes online only when the user presses Install, and only for that part's files. Addresses, versions, sizes and SHA-256 checksums are fixed in `src/redactor/parts/pins.json`; a mismatch installs nothing. The request accepts only a known part name, from Blackbar's own page, on this computer. No document data is part of any request

## What we do not defend against

- Malware or admin access on the same machine  
- User who deliberately exports incomplete review or acknowledges unscanned pages  
- Headless CLI accept-all without review  
- Side-channel leakage via OS backups of `~/.config/blackbar` or session dirs  

## Session directory modes

`SessionStore` creates `.redactor-sessions/` and each `{doc_id}/` as `0700`, and
writes `original.*`, `state.json`, proof/export artifacts, and `watchlist.json`
as `0600` (same posture as the pseudonym vault). Older sessions created before
this hardening may still be world-readable until re-saved or deleted.

## Parser isolation

Hostile input is parsed **in-process**: PyMuPDF for PDFs, LibreOffice
(`soffice`) for Office documents, Tesseract for OCR, and spaCy/GLiNER for
detection. A malformed or adversarial document can therefore affect the whole
process — e.g. a pathological PDF can drive memory use, and a conversion crash
takes the server down with it. This is accepted for a localhost single-user
tool: the alternative is per-document child processes (isolated memory,
restartable workers) with a conversion-time limit, which is the natural next
step if a hostile-document incident ever shows up. Detection itself never runs
in a child process; only parsing/conversion touches hostile bytes.

## Operational hygiene

- Use **New** / DELETE session when finished with a matter  
- Do not copy `manifest.json`, `legend.json`, or the vault into cloud drives
- Prefer disk encryption on laptops that hold client files  
- Prefer the app-token header over `bb_token` query params (query tokens can land in history/logs)  
