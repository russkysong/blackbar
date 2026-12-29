# Blackbar

Blackbar redacts sensitive documents on your own computer, whether you plan to
share them, publish them, or use them with cloud AI tools. It handles PDF,
images, Word, PowerPoint, Excel, HTML, Markdown, and Hangul files. Document
processing, detection, OCR, and export verification all run locally.

[Website](https://blackbar.russkysong.com/) ·
[Try online (fixed sample)](https://blackbar.russkysong.com/walkthrough/) ·
[Installation guide](docs/INSTALL.md)

This is an alpha release (v0.2). You review everything in your browser at
`127.0.0.1`, or use the command line for unattended jobs.

## What you can redact

| Input | Output |
| --- | --- |
| Digital or scanned PDF | Redacted PDF with accepted text removed from the file and pixels destroyed in accepted image regions |
| PNG, JPEG, TIFF, BMP, GIF, WebP | Single-page PDF with pixels destroyed in accepted image regions |
| Word (`.docx`), PowerPoint (`.pptx`), Excel (`.xlsx`), HTML, Markdown | Editable censored file plus a verified redacted PDF proof |
| Legacy Word (`.doc`) and Hangul (`.hwp`, `.hwpx`) | LibreOffice converts the source to DOCX for review and export as censored DOCX plus PDF proof |

For external sharing or cloud AI, use the redacted PDF. Proof layout depends
on the renderer and document. For example, PowerPoint notes are checked in the
censored file, and editing part of an Excel formula cell can turn it into text.
[Format and OCR limitations](docs/LIMITATIONS.md)

## How it works

[![Blackbar redaction pipeline: source PDF, detect and review, redact, scrub metadata, verify, redacted PDF, all on one machine with zero network calls](docs/redaction-pipeline.svg)](docs/redaction-pipeline.svg)

1. **Detect.** Uploading starts a Standard scan using pattern and checksum
   rules, contract structure, and local spaCy name and organization detection.
   The detection focus is English, Korean, and mixed English–Korean documents.
   The watchlist flags recurring terms. Find more runs Thorough detection,
   which can add local GLiNER or Presidio when installed and explicitly enabled.
2. **Review.** Accept or reject proposals, search for matter-specific terms
   and redact their occurrences, draw or resize boxes, and preview the result
   next to the original.
3. **Choose a style.** Use Black out for visual removal in PDFs and
   `[REDACTED]` in editable text, Label for labels such as
   “Person 1,” or Replace for realistic stand-ins. The local
   pseudonym vault keeps replacements consistent across documents. Accepted
   regions in embedded Office images are box-redacted in every style.
4. **Export.** PyMuPDF and pdfminer.six check for accepted text in the PDF.
   Export strips PDF metadata, attachments, bookmarks, links, and annotations.
   Blackbar also re-reads censored Office and web files and re-runs OCR on
   applicable image content. Export refuses results that fail verification.
   If accepted text also appears somewhere you have not reviewed, export stops
   and lists those places as open changes, including copies split by a line
   break, hyphen or spacing. Pictures are read again, and one that still shows
   accepted text becomes an open change to black out or keep. On scanned pages it also stops when
   a box would leave part of a letter showing. These checks cover the text you
   accepted, not text that was never found.

Keep `manifest.json` and `legend.json` private. They contain original
sensitive values. The shareable `receipt.json` records the PDF hash and a
summary of the checks and review counts. It omits source text and filename.

[Detection levels](docs/DETECTION.md) · [Counsel workflow](docs/COUNSEL_WORKFLOW.md)
· [Local data and threat model](docs/THREAT_MODEL.md)

## Install

You need Git, Python 3.10+, and Node.js 20.19+ (20.x) or 22.12+.

```bash
git clone https://github.com/russkysong/blackbar.git
cd blackbar
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m spacy download en_core_web_md
.venv/bin/python -m spacy download ko_core_news_sm
(cd frontend && npm ci && npm run build)
.venv/bin/redactor doctor
.venv/bin/redactor serve
```

Those commands are for macOS and Linux. On Windows (PowerShell):

```powershell
git clone https://github.com/russkysong/blackbar.git
cd blackbar
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m spacy download en_core_web_md
.\.venv\Scripts\python.exe -m spacy download ko_core_news_sm
cd frontend; npm ci; npm run build; cd ..
.\.venv\Scripts\redactor.exe doctor
.\.venv\Scripts\redactor.exe serve
```

Your browser opens `http://127.0.0.1:23175` by itself. If that port is taken, the
terminal prints the address Blackbar uses instead. For a first run, try the
made-up [example NDA](tests/corpus/pdf/nda_two_party.pdf).

To start Blackbar again later, run the `serve` line from the `blackbar` folder.
Press Ctrl-C in the terminal to stop it. To update, run `git pull`, then repeat
the `pip install` line and the frontend build.

### Optional parts

Scanned pages need OCR, and some Office files need LibreOffice. On a Mac with an
Apple chip, press Install in the app (behind the green “Running on this computer”
dot). Otherwise:

- Linux: `sudo apt-get install tesseract-ocr libreoffice` (`soffice` on `PATH`).
- macOS: `brew install tesseract`, and LibreOffice in `/Applications`. Then start with `REDACTOR_PROOF_APP_CONVERTERS=true .venv/bin/redactor serve`; Word files with pictures need this.
- Windows: install Tesseract and LibreOffice (`winget install UB-Mannheim.TesseractOCR` and `winget install TheDocumentFoundation.LibreOffice`, or the LibreOffice installer). If `soffice` is not on `PATH`, Blackbar uses `C:\Program Files\LibreOffice\program\soffice.exe`.

- **Scans and images.** Tesseract is the default local OCR engine. Install
  the relevant language data, such as `kor` for Korean. PaddleOCR is an
  explicit opt-in through `.[ocr-paddle]`, `REDACTOR_OCR_BACKEND=paddle`, and
  an explicit `REDACTOR_OCR_LANG` such as `eng` or `kor`. The app flags pages
  it could not OCR and requires acknowledgement before exporting them.
- **Office and web proofs.** LibreOffice is required for legacy Word and
  Hangul imports. Modern Office and web formats have a built-in text-based
  PDF proof fallback. Install `.[proof]` for the optional dxpdf DOCX renderer,
  or use LibreOffice for higher-fidelity PowerPoint and Excel proofs.

[Installation guide with optional parts](docs/INSTALL.md)

### Headless CLI

The CLI accepts all detection proposals automatically. For interactive review,
use `redactor serve`.

```bash
.venv/bin/redactor redact contract.pdf
.venv/bin/redactor redact contract.pdf --thorough
.venv/bin/redactor redact contract.pdf --alias-labels
.venv/bin/redactor redact contract.pdf --replace
```

## Development

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest
(cd frontend && npm test)
```

The tests for Word files with pictures need LibreOffice or `.[proof]`. On a Mac,
also set `REDACTOR_PROOF_APP_CONVERTERS=true`. Two tests that open real Hangul files run only when
`REDACTOR_TEST_LOCAL_DOCUMENTS` is set to the folder that holds them.

The Python engine and CLI live in `src/redactor/`, and the React review UI
lives in `frontend/`. The regression corpus tracks detection and export behavior.

The Rust redaction engine is being ported into `crates/blackbar-core/`. Starting
work there? Read `CLAUDE.md` and `docs/HANDOFF.md` first — they carry the round-10
plan, hard rules, and the verified source map.

## License

[MIT](LICENSE). The checksum and identifier validation code draws on Microsoft
Presidio (MIT). See [NOTICE](NOTICE) for attributions.
