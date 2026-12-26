"""OCR for scanned pages.

One page in, word boxes out — in PDF points, so OCR words slot into the same
word index extractable text uses. Tesseract is the default CPU backend
(subprocess, TSV confidence). PaddleOCR is an optional detect+recognize
backend selected with REDACTOR_OCR_BACKEND=paddle. Automatic language
selection still uses Tesseract OSD even when Paddle is the recognizer;
set REDACTOR_OCR_LANG explicitly to run Paddle without Tesseract.

Limitation (documented): coordinates assume unrotated pages; rotated scans
come out usable but boxes may be offset — review catches them, and the
re-OCR verification still guards the export.
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
import re
from statistics import fmean, median

import fitz
import numpy as np
from PIL import Image

from redactor.config import get_settings
from redactor.ocr.mixed_script import combine_readings, join_underscored, replace_runs, unsure_runs
from redactor.ocr.skipped import believable, insert_rows, unread_ink
from redactor.ocr.spacing import mark_false_spaces, split_run_on_lines
from redactor.pdf.edge_ink import cover_cut_letters, cover_missing_digits


@lru_cache(maxsize=1)
def tesseract_available() -> bool:
    try:
        subprocess.run(
            [get_settings().tesseract_bin, "--version"], capture_output=True, timeout=20
        )
        return True
    except Exception:
        return False


def _ocr_backend() -> str:
    return get_settings().ocr_backend.strip().lower()


def ocr_available() -> bool:
    """True when the configured OCR backend can run."""
    if _ocr_backend() == "paddle":
        from redactor.ocr.paddle import paddle_available

        return paddle_available()
    return tesseract_available()


class OcrError(RuntimeError):
    pass


class OcrQualityError(OcrError):
    """The page was read, but too poorly to trust."""


def classify_ocr_skip(exc: OcrError) -> str:
    """Stable skip token for session/UI; not a free-form exception string."""
    msg = str(exc).lower()
    if "timed out" in msg:
        return "timeout"
    if "not found" in msg or "install it" in msg:
        return "unavailable"
    if "quality is too low" in msg:
        return "low_quality"
    return "error"


@dataclass(frozen=True)
class OcrWord:
    """One recognized word, rect in PDF points (top-left origin, y-down)."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    confidence: float  # 0.0-1.0
    block: int = 0  # tesseract block number (line grouping for the index)
    line: int = 0
    # The box grown over letters its edge cuts through. Kept apart from the box
    # above, because the gaps between those decide which syllables form a word.
    cover: tuple[float, float, float, float] | None = None
    # Printed without a space before it, or None where the page was not measured.
    joined: bool | None = None

    @property
    def redact_rect(self) -> tuple[float, float, float, float]:
        return self.cover or (self.x0, self.y0, self.x1, self.y1)


_SCRIPT_LANG = {
    "Korean": "kor",
    "Japanese": "jpn",
    "Han": "chi_sim",
    "HanS": "chi_sim",
    "HanT": "chi_tra",
    "Latin": "eng",
    "Cyrillic": "rus",
}


def script_to_ocr_lang(script: str, available: set[str]) -> str:
    """Map Tesseract OSD's script name to an installed OCR model.

    Non-Latin scripts fail closed when their model is missing. Silently
    falling back to English is what turned a Korean contract into plausible-
    looking garbage and poisoned every detector downstream.
    """
    lang = _SCRIPT_LANG.get(script, "eng")
    if lang not in available:
        raise OcrError(
            f"OCR detected {script or 'an unknown script'}, but the required "
            f"Tesseract language data ({lang}) is not installed. Install that "
            "language pack or set REDACTOR_OCR_LANG explicitly."
        )
    # Russian contracts carry Latin e-mail addresses, IBANs and brand names.
    return "rus+eng" if lang == "rus" and "eng" in available else lang


def ocr_quality_ok(words: list[OcrWord], minimum: float) -> bool:
    """True when recognized words are reliable enough to enter detection."""
    if not words:
        return True
    return median(w.confidence for w in words) >= minimum


def ocr_psm_for_lang(lang: str) -> str:
    """Korean contracts OCR more accurately as one uniform text block."""
    return "6" if "kor" in lang.split("+") else "3"


@lru_cache(maxsize=1)
def _tesseract_languages() -> set[str]:
    settings = get_settings()
    try:
        result = subprocess.run(
            [settings.tesseract_bin, "--list-langs"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except subprocess.TimeoutExpired as exc:
        raise OcrError("tesseract timed out after 20s") from exc
    if result.returncode != 0:
        raise OcrError("could not list installed Tesseract language data")
    return {
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip() and not line.startswith("List of available languages")
    }


def _detect_script(image_path: Path) -> str:
    settings = get_settings()
    try:
        result = subprocess.run(
            [
                settings.tesseract_bin,
                str(image_path),
                "stdout",
                "-l",
                "osd",
                "--psm",
                "0",
            ],
            capture_output=True,
            text=True,
            timeout=settings.ocr_timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise OcrError(
            f"tesseract timed out after {settings.ocr_timeout_seconds:.0f}s"
        ) from exc
    output = "\n".join((result.stdout, result.stderr))
    match = re.search(r"^Script:\s*(\S+)", output, re.MULTILINE)
    if result.returncode != 0 or not match:
        # Sparse/redacted pages may not contain enough characters for OSD.
        # Use English provisionally; the median-confidence gate below still
        # rejects a non-English page when that fallback produces garbage.
        return "Latin"
    return match.group(1)


def _resolve_ocr_lang(image_path: Path) -> str:
    configured = get_settings().ocr_lang.strip()
    if configured and configured.lower() != "auto":
        return configured
    installed = _tesseract_languages()
    lang = script_to_ocr_lang(_detect_script(image_path), installed)
    if lang.startswith("chi_") and "jpn" in installed and _has_kana(image_path):
        return "jpn"
    return lang


def _has_kana(image_path: Path) -> bool:
    """Japanese text full of kanji is easily taken for Chinese, which has no kana."""
    try:
        words = _read_once(image_path, 1.0, "jpn", enforce_quality=False, retry_cjk=False)
    except OcrError:
        return False
    sure = "".join(w.text for w in words if w.confidence >= 0.7)
    kana = sum("\u3041" <= c <= "\u30fa" for c in sure)
    return kana >= 5 and kana >= 0.1 * sum(c.isalpha() for c in sure)


_CJK_MODELS = ("kor", "jpn", "chi_sim", "chi_tra")


_PRINTED_NUMBER_RE = re.compile(r"(?=(?:\D*\d){3})[\d,.\-]+")


def cover_cut_words(words: list[OcrWord], image: Image.Image, scale: float) -> list[OcrWord]:
    """Give each word a redaction box over the rest of any letter its edge cuts."""
    gray = np.asarray(image)
    grown = []
    for word in words:
        rect = (word.x0 / scale, word.y0 / scale, word.x1 / scale, word.y1 / scale)
        covered = cover_cut_letters(gray, rect)
        number = word.text.rstrip("、。，")
        if _PRINTED_NUMBER_RE.fullmatch(number):
            grown_rect = cover_missing_digits(gray, covered, len(number))
            covered = covered if grown_rect == covered else grown_rect
        if covered is not rect:
            x0, y0, x1, y1 = (value * scale for value in covered)
            word = replace(word, cover=(min(word.x0, x0), min(word.y0, y0),
                                        max(word.x1, x1), max(word.y1, y1)))
        grown.append(word)
    return grown


def _reread_as_english(image_path: Path, scale: float, words: list[OcrWord]) -> list[OcrWord]:
    """Read the doubtful bits of a Korean page again, cut out and stacked on one strip."""
    with Image.open(image_path) as image:
        page = image.convert("L")
    gray = np.asarray(page)
    runs = unsure_runs(words)
    if not runs:
        return join_underscored(words, gray, scale)
    margin = 24
    cuts = []
    top = margin
    for run in runs:
        rects = [words[i].redact_rect for i in run]
        cut = (max(int(min(r[0] for r in rects) / scale) - 3, 0),
               max(int(min(r[1] for r in rects) / scale) - 3, 0),
               min(int(max(r[2] for r in rects) / scale) + 4, page.width),
               min(int(max(r[3] for r in rects) / scale) + 4, page.height))
        cuts.append((cut, top))
        top += cut[3] - cut[1] + 2 * margin
    strip = Image.new("L", (max(c[2] - c[0] for c, _ in cuts) + 2 * margin, top), 255)
    for cut, y in cuts:
        strip.paste(page.crop(cut), (margin, y))
    with tempfile.TemporaryDirectory(prefix="blackbar_latin_") as tmp:
        path = Path(tmp) / "strip.pgm"
        strip.save(path)
        found = _run_tesseract(path, 1.0, "eng", enforce_quality=False)
    english = []
    for run, (cut, y) in zip(runs, cuts):
        dx, dy = cut[0] - margin, cut[1] - y
        here = [
            replace(w, x0=(w.x0 + dx) * scale, y0=(w.y0 + dy) * scale,
                    x1=(w.x1 + dx) * scale, y1=(w.y1 + dy) * scale, cover=None)
            for w in found if y <= (w.y0 + w.y1) / 2 < y + cut[3] - cut[1]
        ]
        english.append((run, cover_cut_words(here, page, scale)))
    return join_underscored(replace_runs(words, english), gray, scale)


def _run_tesseract(
    image_path: Path,
    scale: float,
    lang: str | None = None,
    *,
    enforce_quality: bool = True,
    retry_cjk: bool = True,
) -> list[OcrWord]:
    """OCR an image file and return words with bboxes scaled by `scale`."""
    lang = lang or _resolve_ocr_lang(image_path)
    words = _read_once(image_path, scale, lang, enforce_quality=enforce_quality, retry_cjk=retry_cjk)
    if not (enforce_quality and retry_cjk):
        return words
    if lang == "eng" and get_settings().ocr_lang.strip().lower() in ("", "auto"):
        better = _read_as_korean(image_path, scale, words)
        if better is not None:
            words = better
    words = split_run_on_lines(_with_skipped_text(image_path, scale, lang, words))
    with Image.open(image_path) as image:
        return mark_false_spaces(words, np.asarray(image.convert("L")), scale)


def _read_as_korean(image_path: Path, scale: float, words: list[OcrWord]) -> list[OcrWord] | None:
    """A better reading of a page taken for English that is partly Korean, or None.

    OSD names one script per page. On a bilingual page it can say Latin, and the
    English model then turns every Korean word into plausible junk.
    """
    doubtful = sum(w.confidence < 0.5 for w in words)
    if doubtful < 5 or doubtful < 0.1 * len(words) or "kor" not in _tesseract_languages():
        return None
    try:
        korean = _read_once(image_path, scale, "kor", enforce_quality=True, retry_cjk=False)
    except OcrError:
        return None
    hangul = sum("가" <= c <= "힣" for w in korean if w.confidence >= 0.6 for c in w.text)
    if hangul < 5 or fmean(w.confidence for w in korean) < fmean(w.confidence for w in words) + 0.1:
        return None
    return korean


def _with_skipped_text(image_path: Path, scale: float, lang: str, words: list[OcrWord]) -> list[OcrWord]:
    """Read again whatever ink the first reading left without a word.

    Page layout analysis drops whole rows of a ruled table without a sign, and a
    name nobody read is a name nobody is asked about.
    """
    with Image.open(image_path) as image:
        page = image.convert("L")
    rest = unread_ink(np.asarray(page), words, scale)
    if rest is None:
        return words
    # A poor first reading may have been replaced by one in another language.
    seen = "".join(w.text for w in words)
    if any("가" <= c <= "힣" for c in seen):
        lang = "kor+eng" if "eng" in _tesseract_languages() else "kor"
    elif any("\u3041" <= c <= "\u30fe" for c in seen):
        lang = "jpn"
    with tempfile.TemporaryDirectory(prefix="blackbar_rest_") as tmp:
        path = Path(tmp) / "rest.pgm"
        Image.fromarray(rest).save(path)
        found = _read_once(path, scale, lang, enforce_quality=False, retry_cjk=False, psm="11")
    found = [replace(w, cover=None) for w in found if believable(w)]
    return insert_rows(words, cover_cut_words(found, page, scale)) if found else words


def _read_once(
    image_path: Path,
    scale: float,
    lang: str,
    *,
    enforce_quality: bool,
    retry_cjk: bool,
    psm: str | None = None,
) -> list[OcrWord]:
    settings = get_settings()
    cmd = [
        settings.tesseract_bin,
        str(image_path),
        "stdout",
        "-l",
        lang,
        "--psm",
        psm or ocr_psm_for_lang(lang),
        "tsv",
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=settings.ocr_timeout_seconds
        )
    except subprocess.TimeoutExpired as exc:
        raise OcrError(
            f"tesseract timed out after {settings.ocr_timeout_seconds:.0f}s"
        ) from exc
    except FileNotFoundError as exc:
        raise OcrError(
            "tesseract not found. Install it (brew install tesseract) or set "
            "REDACTOR_TESSERACT_BIN to the full path."
        ) from exc
    if result.returncode != 0:
        err = (result.stderr or "").strip()
        raise OcrError(f"tesseract failed (exit {result.returncode}): {err[:300]}")
    with Image.open(image_path) as image:
        words = cover_cut_words(_parse_tsv(result.stdout, scale), image.convert("L"), scale)
    # A handful of words is too small a sample for a reliable page-level
    # quality verdict (and is common in signatures / embedded exhibits). Let
    # those through; downstream OCR confidence still prevents bulk acceptance.
    if (
        enforce_quality
        and len(words) >= 5
        and not ocr_quality_ok(words, settings.ocr_min_median_confidence)
    ):
        # Auto mode trusts one OSD guess per document. On a page of mostly
        # digits with a little Hangul, OSD says "Japanese" and jpn reads it at
        # 6% confidence. Before refusing, let the other installed CJK models
        # read the page and keep the best one that passes the same gate.
        # The same holds for "eng": a redacted Korean page has too few glyphs
        # left for OSD, which then falls back to English (seen re-reading a
        # blacked-out DART page during export verification).
        configured = settings.ocr_lang.strip().lower()
        if retry_cjk and configured in ("", "auto") and lang in (*_CJK_MODELS, "eng"):
            best: tuple[float, list[OcrWord]] | None = None
            installed = _tesseract_languages()
            candidates = [m for m in _CJK_MODELS if m in installed]
            if {"kor", "eng"} <= installed:
                candidates.append("kor+eng")
            korean_read = False
            for other in (m for m in candidates if m != lang):
                if other == "kor+eng" and korean_read:
                    continue  # "kor" already includes it, without its misread Korean
                try:
                    alt = _run_tesseract(image_path, scale, other,
                                         enforce_quality=True, retry_cjk=False)
                except OcrError:
                    continue
                korean_read |= other == "kor"
                score = median(w.confidence for w in alt) if alt else 0.0
                if best is None or score > best[0]:
                    best = (score, alt)
            if best is not None:
                return best[1]
        score = median(w.confidence for w in words)
        raise OcrQualityError(
            f"OCR quality is too low to detect safely (language {lang}, median "
            f"confidence {score:.0%}). Choose the correct OCR language or use "
            "a clearer scan. No automatic proposals were created."
        )
    if (words and lang == "kor" and settings.ocr_lang.strip().lower() in ("", "auto")
            and {"kor", "eng"} <= _tesseract_languages()):
        try:
            words = combine_readings(
                words, _run_tesseract(image_path, scale, "kor+eng", enforce_quality=False))
            return _reread_as_english(image_path, scale, words)
        except OcrError:
            return words
    return words


def _contrast_stretch_gray(samples: bytes) -> bytes:
    """Expand faded gray range via a 256-entry LUT (C-speed bytes.translate)."""
    if not samples:
        return samples
    lo = min(samples)
    hi = max(samples)
    span = hi - lo
    if span < 32:
        return samples
    # Table lookup beats a per-pixel Python loop on multi-megabyte page pixmaps.
    lut = bytes((i - lo) * 255 // span if lo <= i <= hi else (0 if i < lo else 255)
                for i in range(256))
    return samples.translate(lut)


def _pgm_bytes(width: int, height: int, samples: bytes) -> bytes:
    return f"P5\n{width} {height}\n255\n".encode("ascii") + samples


def _write_page_pgm(page: fitz.Page, pgm: Path, dpi: int | None = None) -> float:
    """Rasterize page once to PGM; return pixels→PDF-points scale."""
    settings = get_settings()
    dpi = dpi if dpi is not None else settings.ocr_dpi
    scale = 72.0 / dpi
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
    samples = pix.samples
    if settings.ocr_contrast_stretch:
        samples = _contrast_stretch_gray(samples)
    pgm.write_bytes(_pgm_bytes(pix.width, pix.height, samples))
    return scale


def ocr_page(
    page: fitz.Page, lang: str | None = None, *, enforce_quality: bool = True
) -> list[OcrWord]:
    """Rasterize one page and OCR it. Returns words in reading order.

    When ``lang`` is None and settings use auto, OSD + OCR share one pixmap.
    """
    if _ocr_backend() == "paddle":
        from redactor.ocr.paddle import ocr_page as paddle_ocr_page

        return paddle_ocr_page(page, lang, enforce_quality=enforce_quality)
    with tempfile.TemporaryDirectory(prefix="blackbar_ocr_") as tmp:
        pgm = Path(tmp) / "page.pgm"
        scale = _write_page_pgm(page, pgm)
        if lang is None:
            lang = _resolve_ocr_lang(pgm)
        return _run_tesseract(pgm, scale, lang, enforce_quality=enforce_quality)


def _resolve_page_ocr_lang(page: fitz.Page) -> str:
    """Resolve a scanned document's language from its first indexed page."""
    with tempfile.TemporaryDirectory(prefix="blackbar_osd_") as tmp:
        pgm = Path(tmp) / "page.pgm"
        _write_page_pgm(page, pgm)
        return _resolve_ocr_lang(pgm)


def page_ocr_lang(page: fitz.Page) -> str | None:
    """Language to pass to ``ocr_page`` for a derived copy of this page."""
    return None if _ocr_backend() == "paddle" else _resolve_page_ocr_lang(page)


def _ocr_page_auto_shared(page: fitz.Page) -> tuple[str, list[OcrWord]]:
    """One pixmap for OSD language detect + OCR (lang=auto first page)."""
    if _ocr_backend() == "paddle":
        from redactor.ocr.paddle import ocr_page_auto_shared

        return ocr_page_auto_shared(page)
    with tempfile.TemporaryDirectory(prefix="blackbar_ocr_") as tmp:
        pgm = Path(tmp) / "page.pgm"
        scale = _write_page_pgm(page, pgm)
        lang = _resolve_ocr_lang(pgm)
        return lang, _run_tesseract(pgm, scale, lang)


def ocr_image(path: str | Path) -> list[OcrWord]:
    """OCR an image file directly. Bboxes stay in the image's own pixel space
    (scale 1.0) — embedded-image redaction draws in that same space."""
    if _ocr_backend() == "paddle":
        from redactor.ocr.paddle import ocr_image as paddle_ocr_image

        return paddle_ocr_image(path)
    return _run_tesseract(Path(path), 1.0)


def _parse_tsv(tsv: str, scale: float) -> list[OcrWord]:
    """Tesseract TSV: level 5 rows are words; conf -1 marks non-word rows."""
    words: list[OcrWord] = []
    lines = tsv.splitlines()
    if not lines:
        return words
    header = lines[0].split("\t")
    idx = {name: i for i, name in enumerate(header)}
    required = (
        "level", "block_num", "line_num", "left", "top", "width", "height",
        "conf", "text",
    )
    if any(k not in idx for k in required):
        raise OcrError(f"unexpected tesseract TSV header: {header!r}")
    for line in lines[1:]:
        cols = line.split("\t")
        if len(cols) < len(header):
            continue
        if cols[idx["level"]] != "5":
            continue
        text = cols[idx["text"]].strip()
        conf = float(cols[idx["conf"]])
        if not text or conf < 0:
            continue
        left = float(cols[idx["left"]])
        top = float(cols[idx["top"]])
        width = float(cols[idx["width"]])
        height = float(cols[idx["height"]])
        words.append(
            OcrWord(
                text=text,
                x0=left * scale,
                y0=top * scale,
                x1=(left + width) * scale,
                y1=(top + height) * scale,
                confidence=conf / 100.0,
                block=int(cols[idx["block_num"]]),
                line=int(cols[idx["line_num"]]),
            )
        )
    return words


# OCR is 1-3s per page; search/replace-all re-open the document per request.
# Small keyed cache so a scanned page is OCR'd once per session.
_PAGE_CACHE: dict[tuple, list[OcrWord]] = {}
_DOCUMENT_LANG_CACHE: dict[tuple, str] = {}
_PAGE_CACHE_MAX = 64


def ocr_runtime_fingerprint() -> tuple:
    """Cache identity for backend, language, raster geometry, and Paddle engine."""
    settings = get_settings()
    backend = settings.ocr_backend.strip().lower()
    device = ""
    infer = ""
    if backend == "paddle":
        device = (settings.ocr_paddle_device or "cpu").strip().lower()
        infer = (settings.ocr_paddle_engine or "onnxruntime").strip().lower()
    return (
        backend,
        settings.ocr_lang,
        int(settings.ocr_dpi),
        bool(settings.ocr_contrast_stretch),
        device,
        infer,
    )


def ocr_page_cached(pdf_path: str | Path, page: fitz.Page) -> list[OcrWord]:
    path = Path(pdf_path)
    mtime = path.stat().st_mtime
    fingerprint = ocr_runtime_fingerprint()
    configured = get_settings().ocr_lang
    lang: str | None = None
    if configured.strip().lower() == "auto":
        document_key = (str(path), mtime, *fingerprint)
        if document_key not in _DOCUMENT_LANG_CACHE:
            # First auto page: share one pixmap between OSD and OCR.
            lang, words = _ocr_page_auto_shared(page)
            _DOCUMENT_LANG_CACHE[document_key] = lang
            key = (str(path), page.number, mtime, lang, *fingerprint)
            if len(_PAGE_CACHE) >= _PAGE_CACHE_MAX:
                _PAGE_CACHE.clear()
            _PAGE_CACHE[key] = words
            return words
        lang = _DOCUMENT_LANG_CACHE[document_key]
    key = (
        str(path),
        page.number,
        mtime,
        lang or configured,
        *fingerprint,
    )
    if key not in _PAGE_CACHE:
        if len(_PAGE_CACHE) >= _PAGE_CACHE_MAX:
            _PAGE_CACHE.clear()
        _PAGE_CACHE[key] = ocr_page(page, lang)
    return _PAGE_CACHE[key]


def lines_of(words: list[OcrWord]) -> str:
    """Words joined line by line: a name wrapped onto the next line stays recognizable."""
    out = ""
    for i, word in enumerate(words):
        if i:
            same = (word.block, word.line) == (words[i - 1].block, words[i - 1].line)
            out += "" if same and word.joined else " " if same else "\n"
        out += word.text
    return out


def ocr_text(page: fitz.Page) -> str:
    """Plain recognized text of one page (verification re-OCR uses this)."""
    try:
        return lines_of(ocr_page(page))
    except subprocess.TimeoutExpired as exc:
        raise OcrError(
            f"tesseract timed out after {get_settings().ocr_timeout_seconds:.0f}s"
        ) from exc
