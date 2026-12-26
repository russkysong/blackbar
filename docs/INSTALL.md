# Install Blackbar

Blackbar runs on your own computer and opens in your browser. Documents never
leave the machine.

## Prerequisites

| Tool | Required? | Notes |
|------|-----------|--------|
| Python 3.10+ | Yes | |
| Node 20.19+ (20.x), or 22.12+ | Yes | Frontend build; matches the installed Vite engine requirement |
| spaCy model `en_core_web_md` | Yes | Name and organization detection |
| spaCy model `ko_core_news_sm` | For Korean | Korean name and organization detection |
| LibreOffice | Only for `.doc`/`.hwp`/`.hwpx` and Word-faithful PPTX/XLSX proofs | `.docx` uses dxpdf when installed (`pip install -e '.[proof]'`); HTML print and native text PDFs still work without LibreOffice |
| tesseract | Optional | Scanned pages / embedded images. Required for automatic OCR language selection even if Paddle is the recognizer |
| PaddleOCR | Optional | `pip install -e '.[ocr-paddle]'` then `REDACTOR_OCR_BACKEND=paddle` with an explicit `REDACTOR_OCR_LANG` (`eng` or `kor`). Default remains Tesseract. There is no automatic quality-triggered fallback. |
| Presidio / GLiNER | Optional | Thorough level only (not the default) |

## Setup (once)

macOS and Linux:

```bash
git clone https://github.com/russkysong/blackbar.git
cd blackbar
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m spacy download en_core_web_md
.venv/bin/python -m spacy download ko_core_news_sm
cd frontend && npm ci && npm run build && cd ..
.venv/bin/redactor doctor
```

Windows (PowerShell). The console script is `redactor.exe` under `Scripts`:

```powershell
git clone https://github.com/russkysong/blackbar.git
cd blackbar
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m spacy download en_core_web_md
.\.venv\Scripts\python.exe -m spacy download ko_core_news_sm
cd frontend; npm ci; npm run build; cd ..
.\.venv\Scripts\redactor.exe doctor
```

Optional parts (Tesseract, LibreOffice, HwpForge, the multi-language model,
Presidio, GLiNER, dxpdf, PaddleOCR) are listed in the app, behind the green
“Running on this computer” dot. On a Mac with an Apple chip, **Install** there
downloads that one part, checks it against a pinned checksum and puts it in
Blackbar's own folder (`~/Library/Application Support/Blackbar/parts`; change it
with `REDACTOR_PARTS_DIR`). Delete that folder to remove them all. On other
computers the button opens the maker's download page, or install by hand:

```bash
.venv/bin/python -m spacy download xx_ent_wiki_sm
.venv/bin/pip install presidio-analyzer gliner
.venv/bin/pip install -e '.[ocr-paddle]'   # optional PaddleOCR backend (CPU ONNX)
# Then: REDACTOR_OCR_BACKEND=paddle REDACTOR_OCR_LANG=eng
```

Blackbar keeps model libraries offline. If you installed GLiNER or PaddleOCR by
hand, start once with `REDACTOR_ALLOW_MODEL_DOWNLOADS=1` so their models
can download, then start normally again.

On Windows, run those three `pip` / `spacy` lines with `.\.venv\Scripts\python.exe -m` instead of `.venv/bin/`.

Tesseract and LibreOffice, when you need OCR or legacy Office import:

- Linux: `sudo apt-get install tesseract-ocr libreoffice`
- macOS: `brew install tesseract`, and LibreOffice in `/Applications`
- On a Mac, a LibreOffice or dxpdf that you installed by hand also needs
  `REDACTOR_PROOF_APP_CONVERTERS=true` when you start Blackbar. Without it, a Word
  file that contains a picture does not open. macOS may show a crash window if a
  converter fails. The same parts installed from inside the app need no setting.
- Windows: `winget install UB-Mannheim.TesseractOCR` and `winget install TheDocumentFoundation.LibreOffice` (or the LibreOffice installer). If `soffice` is not on `PATH`, Blackbar uses `C:\Program Files\LibreOffice\program\soffice.exe`.

## Run

macOS and Linux: `.venv/bin/redactor serve`

Windows: `.\.venv\Scripts\redactor.exe serve`

Your browser opens `http://127.0.0.1:23175` by itself. If another program uses that port, Blackbar opens on a free one and the terminal prints it.

Upload → detect (starts automatically) → review → export. Prefer the **redacted PDF proof** for cloud AI. Never share the **manifest or legend**: both contain originals. The separate **verification receipt** contains no original text.

## First practice review

Before opening a confidential matter, choose `tests/corpus/pdf/nda_two_party.pdf`
from the cloned repository. It is a made-up contract and needs neither
LibreOffice nor OCR. Wait for Standard detection, review the findings, and use
search-and-redact for a term you want removed. Preview, export, and open the
downloaded PDF to check the result. Change a decision and confirm that a fresh
export is required. Keep the manifest and legend private, even during practice.

## Dependency status in the UI

The upload screen and top bar show local environment status:

- **Local · ready** — OCR available (LibreOffice optional except `.doc`/`.hwp`/`.hwpx`)
- **OCR missing** — scanned pages need manual boxes or acknowledgement
- **Extra detectors optional** — GLiNER/Presidio not installed (Thorough still runs Standard layers)

## More documentation

- [Detection levels](DETECTION.md) — Standard vs Thorough  
- [Counsel workflow](COUNSEL_WORKFLOW.md) — review → export → what to share  
- [Threat model](THREAT_MODEL.md) — localhost, sessions, vault, legend  
- [Limitations](LIMITATIONS.md) — format and OCR honesty  

## Headless CLI (unattended)

```bash
.venv/bin/redactor redact contract.pdf
```

Accepts **all** detections without review. Prefer the browser UI for confidential counsel work.
