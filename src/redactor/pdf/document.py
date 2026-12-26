"""Canonical document text and its offset → page/rect index.

Everything downstream (detection, locating, redaction) operates on the
canonical string built here. Detection layers never see the PDF; they see
this string and return character offsets into it. The index maps any offset
range back to exact word rectangles, so duplicate text is inherently
unambiguous — each occurrence has distinct offsets.

Word granularity is deliberate: redaction boxes snap outward to whole words
(over-covering punctuation or word remainders is safe; under-covering is a
leak). Words come from page.get_text("words") in reading order; separators
are a single space within a line, a newline between lines, and a form feed
between pages.
"""

from __future__ import annotations

import bisect
import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import fitz

from redactor.models import DocumentMeta


def _join_adjacent_ocr_hangul(
    previous: str,
    current: str,
    gap: float,
    previous_confidence: float,
    current_confidence: float,
    height: float = 0.0,
) -> bool:
    """Undo Tesseract's false spaces between nearby Korean syllable boxes.

    The 6-point limit is for text-sized pages. An uploaded image becomes a
    page measured in pixels (a 200-dpi scan's syllable gaps are ~3x larger),
    so the limit grows with the glyph height: half a line height.
    """
    is_syllable = lambda value: len(value) == 1 and "가" <= value <= "힣"
    return (
        previous_confidence < 1.0
        and current_confidence < 1.0
        and is_syllable(previous)
        and is_syllable(current)
        # Tesseract's boxes for neighbouring syllables can overlap slightly
        # ("하" ends at 133.2, "합" starts at 133.0), which is no gap at all.
        and -max(1.0, 0.15 * height) <= gap <= max(6.0, 0.5 * height)
    )


@dataclass(frozen=True)
class Word:
    """One PDF word and its position in the canonical string."""

    page: int
    rect: tuple[float, float, float, float]  # x0, y0, x1, y1 in PDF points, y-down
    start: int  # inclusive offset into canonical text
    end: int  # exclusive
    block: int
    line: int
    confidence: float = 1.0  # < 1.0 only for OCR words (tesseract per-word)


# Session-scoped word-index cache: search/detect/locate reopen the same PDF
# repeatedly. Keyed by (resolved path, mtime, ocr flag, OCR runtime fingerprint).
# Cleared on delete.
_INDEX_CACHE: dict[tuple, tuple[str, list[Word], set[int], dict[int, str]]] = {}
_INDEX_CACHE_LOCK = threading.Lock()
_INDEX_CACHE_MAX = 16


def clear_pdf_index_cache(path: str | Path | None = None) -> None:
    """Drop cached indexes for one PDF, or all when path is None."""
    with _INDEX_CACHE_LOCK:
        if path is None:
            _INDEX_CACHE.clear()
            return
        resolved = str(Path(path).resolve())
        for key in [k for k in _INDEX_CACHE if k[0] == resolved]:
            del _INDEX_CACHE[key]


def _ocr_words_or_empty(pdf_path: str | Path, page) -> tuple[list, str | None]:
    """OCR one page; unreadable scans become [] so the empty-word fallback runs."""
    import subprocess

    from redactor.ocr.engine import OcrError, classify_ocr_skip, ocr_available, ocr_page_cached

    try:
        words = ocr_page_cached(pdf_path, page)
    except OcrError as exc:
        return [], classify_ocr_skip(exc)
    except subprocess.TimeoutExpired as exc:
        return [], classify_ocr_skip(OcrError(f"tesseract timed out after {exc.timeout}s"))
    if not words:
        return [], "empty"
    return words, None


def _ocr_page_number(pdf_path: str, page_no: int) -> tuple[int, list, str | None]:
    """Worker: reopen PDF and OCR one page (fitz Page is not thread-safe)."""
    import fitz

    doc = fitz.open(pdf_path)
    try:
        words, reason = _ocr_words_or_empty(pdf_path, doc[page_no])
        return page_no, words, reason
    finally:
        doc.close()


class PdfDocument:
    """A loaded PDF with its canonical text and word index.

    With ocr=True (detection/search paths), image-only pages are OCR'd
    and their words join the same index — so locating, detection,
    search, and replace-all treat scanned content exactly like extractable
    text. `ocr_pages` records which pages that happened on.
    """

    def __init__(self, path: str | Path, ocr: bool = False):
        self.path = Path(path)
        self.doc = fitz.open(self.path)
        self.text: str = ""
        self.words: list[Word] = []
        self.ocr_pages: set[int] = set()
        self.ocr_skip_reasons: dict[int, str] = {}
        self._ocr = ocr
        self._word_starts: list[int] = []
        self._native_chars: dict[int, dict[tuple[int, int], list[dict]]] = {}
        cache_key = None
        try:
            mtime = self.path.stat().st_mtime
            fingerprint: tuple = ()
            if ocr:
                from redactor.ocr.engine import ocr_runtime_fingerprint

                fingerprint = ocr_runtime_fingerprint()
            cache_key = (str(self.path.resolve()), mtime, ocr, *fingerprint)
            with _INDEX_CACHE_LOCK:
                hit = _INDEX_CACHE.get(cache_key)
            if hit is not None:
                self.text, self.words, self.ocr_pages = hit[0], list(hit[1]), set(hit[2])
                self.ocr_skip_reasons = dict(hit[3]) if len(hit) > 3 else {}
                self._word_starts = [w.start for w in self.words]
                return
        except OSError:
            cache_key = None
        self._build_index()
        if cache_key is not None:
            with _INDEX_CACHE_LOCK:
                if len(_INDEX_CACHE) >= _INDEX_CACHE_MAX:
                    _INDEX_CACHE.clear()
                _INDEX_CACHE[cache_key] = (
                    self.text,
                    list(self.words),
                    set(self.ocr_pages),
                    dict(self.ocr_skip_reasons),
                )

    def close(self) -> None:
        self.doc.close()

    def __enter__(self) -> "PdfDocument":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _extractable_page_words(self, page) -> list[tuple]:
        """Native PDF words with confidence 1.0, reading order."""
        raw = page.get_text("words")
        raw.sort(key=lambda w: (w[5], w[6], w[7]))
        return [(*w, 1.0) for w in raw]

    def _page_looks_scanned(self, raw_with_conf: list[tuple]) -> bool:
        if not self._ocr:
            return False
        from redactor.config import get_settings

        settings = get_settings()
        if not settings.ocr_enabled:
            return False
        extractable_chars = sum(len(w[4]) for w in raw_with_conf)
        return extractable_chars < settings.scanned_page_min_chars

    @staticmethod
    def _ocr_words_as_tuples(ocr_words) -> list[tuple]:
        return [
            (w.x0, w.y0, w.x1, w.y1, w.text, w.block, w.line, i, w.confidence, w.redact_rect,
             w.joined)
            for i, w in enumerate(ocr_words)
        ]

    def _collect_page_word_lists(self) -> list[list[tuple]]:
        """Per-page word tuples; OCR pages resolved (possibly in parallel)."""
        from redactor.config import get_settings
        from redactor.ocr.engine import ocr_available

        native: list[list[tuple]] = []
        ocr_needed: list[int] = []
        engine_ok: bool | None = None

        def engine_is_available() -> bool:
            nonlocal engine_ok
            if engine_ok is None:
                engine_ok = ocr_available()
            return engine_ok

        for page_no, page in enumerate(self.doc):
            raw = self._extractable_page_words(page)
            if not self._page_looks_scanned(raw):
                native.append(raw)
                continue
            if not engine_is_available():
                native.append(raw)
                self.ocr_skip_reasons[page_no] = "unavailable"
                continue
            native.append([])
            ocr_needed.append(page_no)

        if not ocr_needed:
            return native

        ocr_results: dict[int, list] = {}
        workers = max(1, min(int(getattr(get_settings(), "ocr_max_workers", 4)), len(ocr_needed)))
        if workers == 1 or len(ocr_needed) == 1:
            for page_no in ocr_needed:
                words, reason = _ocr_words_or_empty(self.path, self.doc[page_no])
                ocr_results[page_no] = words
                if reason:
                    self.ocr_skip_reasons[page_no] = reason
        else:
            # Parallel OCR workers; each worker reopens the PDF.
            path_str = str(self.path)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [
                    pool.submit(_ocr_page_number, path_str, page_no)
                    for page_no in ocr_needed
                ]
                for fut in as_completed(futures):
                    page_no, words, reason = fut.result()
                    ocr_results[page_no] = words
                    if reason:
                        self.ocr_skip_reasons[page_no] = reason

        for page_no in ocr_needed:
            words = ocr_results.get(page_no) or []
            if words:
                self.ocr_pages.add(page_no)
                native[page_no] = self._ocr_words_as_tuples(words)
            else:
                # Fall back to whatever extractable words existed (usually none).
                native[page_no] = self._extractable_page_words(self.doc[page_no])
        return native

    def _build_index(self) -> None:
        from redactor.config import get_settings

        join_tesseract_syllables = get_settings().ocr_backend.strip().lower() != "paddle"
        parts: list[str] = []
        offset = 0
        page_word_lists = self._collect_page_word_lists()
        for page_no, page_words in enumerate(page_word_lists):
            prev_key: tuple[int, int] | None = None
            prev_text = ""
            prev_x1 = 0.0
            prev_conf = 1.0
            for x0, y0, x1, y1, word_text, block_no, line_no, _word_no, conf, *cover in page_words:
                if not word_text:
                    continue
                if prev_key is not None:
                    same_line = prev_key == (block_no, line_no)
                    joined = cover[1] if len(cover) > 1 else None
                    if joined is None:
                        joined = join_tesseract_syllables and _join_adjacent_ocr_hangul(
                            prev_text, word_text, x0 - prev_x1, prev_conf, conf, y1 - y0
                        )
                    join = same_line and joined
                    sep = "" if join else (" " if same_line else "\n")
                    if sep:
                        parts.append(sep)
                        offset += 1
                start = offset
                parts.append(word_text)
                offset += len(word_text)
                self.words.append(
                    Word(
                        page=page_no,
                        rect=cover[0] if cover else (x0, y0, x1, y1),
                        start=start,
                        end=offset,
                        block=block_no,
                        line=line_no,
                        confidence=conf,
                    )
                )
                prev_key = (block_no, line_no)
                prev_text = word_text
                prev_x1 = x1
                prev_conf = conf
            if page_no < len(self.doc) - 1:
                parts.append("\f")
                offset += 1
                prev_key = None
        self.text = "".join(parts)
        self._word_starts = [w.start for w in self.words]
        assert len(self.text) == offset

    def word_characters(self, word: Word) -> list[dict] | None:
        """Return glyph geometry only when it exactly matches the canonical word."""
        if word.page in self.ocr_pages:
            return None
        if word.page not in self._native_chars:
            lines = {}
            for block in self.doc[word.page].get_text("rawdict")["blocks"]:
                for line_no, line in enumerate(block.get("lines", [])):
                    if tuple(line["dir"]) != (1, 0):
                        continue
                    lines[(block["number"], line_no)] = [c for s in line["spans"] for c in s["chars"]]
            self._native_chars[word.page] = lines
        x0, y0, x1, y1 = word.rect
        chars = [c for c in self._native_chars[word.page].get((word.block, word.line), [])
                 if x0 <= (c["bbox"][0] + c["bbox"][2]) / 2 < x1
                 and y0 <= (c["bbox"][1] + c["bbox"][3]) / 2 < y1]
        if "".join(c["c"] for c in chars) != self.text[word.start:word.end]:
            return None
        return chars

    def words_in_range(self, start: int, end: int) -> list[Word]:
        """All words overlapping the half-open offset range [start, end)."""
        if start >= end:
            return []
        # First word whose end is past `start`:
        i = bisect.bisect_right(self._word_starts, start) - 1
        if i < 0:
            i = 0
        out: list[Word] = []
        for w in self.words[i:]:
            if w.start >= end:
                break
            if w.end > start:
                out.append(w)
        return out

    def meta(self, doc_id: str, filename: str) -> DocumentMeta:
        from redactor.pdf.scanned import find_scanned_pages

        return DocumentMeta(
            id=doc_id,
            filename=filename,
            page_count=len(self.doc),
            page_sizes=[(p.rect.width, p.rect.height) for p in self.doc],
            sha256=sha256_file(self.path),
            scanned_pages=find_scanned_pages(self.doc),
        )


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
