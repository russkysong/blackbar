"""Optional PaddleOCR backend: detect+recognize → OcrWord.

PaddleOCR is not a Blackbar hard dependency. When selected via
``REDACTOR_OCR_BACKEND=paddle`` it must still return the same word boxes the
Tesseract path feeds into the PDF index. Detection, locate, and visual
redaction never see Paddle types.

Installed PaddleOCR 3.x keeps the full line in ``rec_texts`` / ``rec_boxes``.
Word geometry, when requested with ``return_word_box=True``, lives in
``text_word`` plus ``text_word_boxes`` / ``text_word_region``. Mapping only
``rec_texts`` would paint a whole-line redaction for a target inside the line.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from functools import lru_cache
from importlib.util import find_spec
import logging
import math
from pathlib import Path
from statistics import median
import tempfile
import threading

import fitz
from PIL import Image, ImageChops, ImageFilter, ImageOps

from redactor.config import get_settings
from redactor.ocr.engine import (
    OcrError,
    OcrQualityError,
    OcrWord,
    _contrast_stretch_gray,
    _resolve_ocr_lang,
    cover_cut_words,
    ocr_quality_ok,
    tesseract_available,
)

_log = logging.getLogger(__name__)
_LOCK = threading.RLock()
_ENGINES: dict[tuple[str, str, str], object] = {}

_TESS_TO_PADDLE = {
    "eng": "en",
    "en": "en",
    "english": "en",
    "kor": "korean",
    "korean": "korean",
    "jpn": "japan",
    "japan": "japan",
    "japanese": "japan",
    "chi_sim": "ch",
    "ch": "ch",
    "chinese": "ch",
    "chi_tra": "chinese_cht",
    "chinese_cht": "chinese_cht",
}

_V3_KEYS = (
    "rec_texts",
    "rec_boxes",
    "rec_polys",
    "dt_polys",
    "text_word",
    "text_word_boxes",
    "text_word_region",
)


@lru_cache(maxsize=1)
def paddle_available() -> bool:
    if find_spec("paddleocr") is None:
        return False
    return find_spec("onnxruntime") is not None or find_spec("paddle") is not None


def paddle_lang_from_ocr_lang(lang: str) -> str:
    """Map Tesseract / settings language ids onto PaddleOCR ``lang`` values."""
    key = lang.strip().lower()
    if not key or key == "auto":
        raise OcrError(
            "Paddle OCR language is auto and was not resolved. "
            "Set REDACTOR_OCR_LANG explicitly (kor or eng)."
        )
    return _TESS_TO_PADDLE.get(key, key)


def words_from_paddle_result(
    result: object, scale: float, image: Image.Image | None = None
) -> list[OcrWord]:
    """Turn Paddle 2.x / 3.x page output into OcrWord boxes in caller space.

    ``image`` is the recognized raster; with it, neighbouring words are divided
    at the blank gap in the pixels instead of at Paddle's estimated positions.
    """
    if result is None:
        raise OcrError("Paddle OCR returned unsupported output.")
    if result == [] or result == ():
        return []
    words: list[OcrWord] = []
    used_line_boxes = False
    for block, page in enumerate(_iter_pages(result)):
        if _is_v2_page(page):
            words.extend(_words_from_v2_page(page, scale, block))
            continue
        mapping = _as_mapping(page)
        if mapping is None:
            raise OcrError("Paddle OCR returned unsupported output.")
        page_words, line_level = _words_from_v3_page(mapping, scale, block, image)
        words.extend(page_words)
        used_line_boxes = used_line_boxes or line_level
    if used_line_boxes:
        _log.warning(
            "Paddle OCR returned line-level boxes; a target inside a line "
            "receives the whole line's redaction box."
        )
    return words


def ocr_page(
    page: fitz.Page, lang: str | None = None, *, enforce_quality: bool = True
) -> list[OcrWord]:
    """Rasterize one page and run PaddleOCR. Boxes are in PDF points."""
    _require_paddle()
    with tempfile.TemporaryDirectory(prefix="blackbar_paddle_") as tmp:
        png = Path(tmp) / "page.png"
        scale = _write_page_png(page, png)
        resolved = _resolve_lang(png, lang)
        return _recognize(png, scale, resolved, enforce_quality=enforce_quality)


def ocr_page_auto_shared(page: fitz.Page) -> tuple[str, list[OcrWord]]:
    """One pixmap for language detect + Paddle recognition (lang=auto)."""
    _require_paddle()
    with tempfile.TemporaryDirectory(prefix="blackbar_paddle_") as tmp:
        png = Path(tmp) / "page.png"
        scale = _write_page_png(page, png)
        resolved = _resolve_lang(png, None)
        words = _recognize(png, scale, resolved, enforce_quality=True)
        return resolved, words


def ocr_image(path: str | Path, *, enforce_quality: bool = True) -> list[OcrWord]:
    """OCR an image file. Bboxes stay in the image's pixel space."""
    _require_paddle()
    image = Path(path)
    resolved = _resolve_lang(image, None)
    return _recognize(image, 1.0, resolved, enforce_quality=enforce_quality)


def _require_paddle() -> None:
    if not paddle_available():
        raise OcrError(
            "paddleocr not found. Install it (pip install 'blackbar[ocr-paddle]')."
        )


def _resolve_lang(image_path: Path, lang: str | None) -> str:
    if lang and lang.strip() and lang.strip().lower() != "auto":
        return lang
    configured = get_settings().ocr_lang.strip()
    if configured and configured.lower() != "auto":
        return configured
    if not tesseract_available():
        raise OcrError(
            "Paddle OCR language is auto and Tesseract OSD is unavailable. "
            "Set REDACTOR_OCR_LANG explicitly (kor or eng)."
        )
    return _resolve_ocr_lang(image_path)


def _recognize(
    image_path: Path, scale: float, lang: str, *, enforce_quality: bool
) -> list[OcrWord]:
    settings = get_settings()
    paddle_lang = paddle_lang_from_ocr_lang(lang)
    raw = _predict(image_path, paddle_lang)
    with Image.open(image_path) as source:
        # Paddle reads the file with its EXIF orientation applied.
        page_image = ImageOps.exif_transpose(source).convert("L")
    words = cover_cut_words(words_from_paddle_result(raw, scale, page_image), page_image, scale)
    # The 0.50 median is the Tesseract-calibrated gate, applied after Paddle
    # scores are normalized to 0..1. Live Paddle rec_scores are often ~0.99,
    # so this is not evidence that the gate rejects fluent-but-wrong Paddle
    # recognition. There is no automatic Tesseract fallback.
    if (
        enforce_quality
        and len(words) >= 5
        and not ocr_quality_ok(words, settings.ocr_min_median_confidence)
    ):
        score = median(w.confidence for w in words)
        raise OcrQualityError(
            f"OCR quality is too low to detect safely (language {lang}, median "
            f"confidence {score:.0%}). Choose the correct OCR language or use "
            "a clearer scan. No automatic proposals were created."
        )
    return words


def _predict(image_path: Path, paddle_lang: str) -> object:
    timeout = get_settings().ocr_timeout_seconds

    def run() -> object:
        engine = _get_engine(paddle_lang)
        path = str(image_path)
        try:
            try:
                return engine.predict(path, return_word_box=True)
            except TypeError:
                try:
                    return engine.predict(path)
                except TypeError:
                    return engine.ocr(path)
        except OcrError:
            raise
        except Exception as exc:
            raise OcrError(f"Paddle OCR failed: {exc}") from exc

    # Pages share one engine. Taking the lock before submitting keeps time spent
    # queued behind other pages out of this page's timeout.
    with _LOCK, ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run)
        try:
            return future.result(timeout=timeout)
        except FuturesTimeoutError as exc:
            raise OcrError(
                f"paddleocr timed out after {timeout:.0f}s"
            ) from exc


def _infer_engine_name() -> str:
    return (get_settings().ocr_paddle_engine or "onnxruntime").strip() or "onnxruntime"


def _get_engine(paddle_lang: str) -> object:
    device = get_settings().ocr_paddle_device.strip() or "cpu"
    infer = _infer_engine_name()
    key = (paddle_lang, device, infer)
    cached = _ENGINES.get(key)
    if cached is not None:
        return cached
    from paddleocr import PaddleOCR

    # Bound the validated Korean CPU path; recognition keeps original-resolution crops.
    limits = ({"text_det_limit_side_len": 960, "text_det_limit_type": "max"}
              if paddle_lang == "korean" and device.lower() == "cpu" and infer == "onnxruntime" else {})
    try:
        try:
            engine = PaddleOCR(
                lang=paddle_lang,
                device=device,
                engine=infer,
                return_word_box=True,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
                **limits,
            )
        except TypeError:
            engine = PaddleOCR(
                lang=paddle_lang,
                use_angle_cls=False,
                use_gpu=device.lower() in {"gpu", "cuda"},
            )
    except OcrError:
        raise
    except Exception as exc:
        raise OcrError(
            f"Paddle OCR failed to start ({infer}): {exc}"
        ) from exc
    _ENGINES[key] = engine
    return engine


def _write_page_png(page: fitz.Page, dest: Path, dpi: int | None = None) -> float:
    settings = get_settings()
    dpi = dpi if dpi is not None else settings.ocr_dpi
    scale = 72.0 / dpi
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
    samples = bytes(pix.samples)
    if settings.ocr_contrast_stretch:
        samples = _contrast_stretch_gray(samples)
    dest.write_bytes(_png_gray_bytes(pix.width, pix.height, samples))
    return scale


def _png_gray_bytes(width: int, height: int, samples: bytes) -> bytes:
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = bytearray()
    for y in range(height):
        raw.append(0)
        start = y * width
        raw.extend(samples[start : start + width])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def _iter_pages(result: object) -> list[object]:
    mapping = _as_mapping(result)
    if mapping is not None and _looks_v3(mapping):
        return [mapping]
    if isinstance(result, (list, tuple)):
        if result and _is_v2_page(result[0]):
            return list(result)
        pages: list[object] = []
        for item in result:
            mapped = _as_mapping(item)
            if mapped is not None and _looks_v3(mapped):
                pages.append(mapped)
            elif _is_v2_page(item):
                pages.append(item)
            else:
                raise OcrError("Paddle OCR returned unsupported output.")
        return pages
    raise OcrError("Paddle OCR returned unsupported output.")


def _as_mapping(item: object) -> dict | None:
    if item is None:
        return None
    if isinstance(item, dict):
        inner = item.get("res")
        if inner is not None and _as_mapping(inner) is not None:
            return _as_mapping(inner)
        return item
    getter = getattr(item, "__getitem__", None)
    if getter is None:
        return None
    try:
        inner = item["res"]  # type: ignore[index]
    except Exception:
        inner = None
    if inner is not None:
        mapped = _as_mapping(inner)
        if mapped is not None:
            return mapped
    try:
        keys = list(item.keys())  # type: ignore[union-attr]
    except Exception:
        return None
    return {key: item[key] for key in keys}  # type: ignore[index]


def _looks_v3(page: dict) -> bool:
    return any(key in page for key in _V3_KEYS)


def _is_v2_item(item: object) -> bool:
    return (
        isinstance(item, (list, tuple))
        and len(item) == 2
        and isinstance(item[1], (list, tuple))
        and len(item[1]) >= 1
    )


def _is_v2_page(page: object) -> bool:
    if not isinstance(page, (list, tuple)):
        return False
    if not page:
        return True
    return _is_v2_item(page[0])


def _words_from_v3_page(
    page: dict, scale: float, block: int, image: Image.Image | None = None
) -> tuple[list[OcrWord], bool]:
    word_lines = _as_list(page.get("text_word"))
    word_boxes = page.get("text_word_boxes")
    if word_boxes is None or _is_empty(word_boxes):
        word_boxes = page.get("text_word_region")
    word_boxes = _as_list(word_boxes)
    if word_lines and word_boxes:
        return (
            _words_from_text_word(word_lines, word_boxes, page, scale, block, image),
            False,
        )

    texts = _as_list(page.get("rec_texts"))
    scores = _as_list(page.get("rec_scores"))
    boxes = page.get("rec_boxes")
    if boxes is None or _is_empty(boxes):
        boxes = page.get("rec_polys")
    if boxes is None or _is_empty(boxes):
        boxes = page.get("dt_polys")
    boxes = _as_list(boxes)
    nonempty = [(index, text) for index, text in enumerate(texts) if str(text).strip()]
    if any(index >= len(boxes) for index, _ in nonempty):
        raise OcrError(
            f"Paddle OCR texts and boxes do not match "
            f"({len(texts)} texts, {len(boxes)} boxes)."
        )
    words: list[OcrWord] = []
    for index, text in nonempty:
        score = scores[index] if index < len(scores) else 0.0
        x0, y0, x1, y1 = _axis_aligned(boxes[index], scale)
        words.append(
            OcrWord(
                text=str(text).strip(),
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                confidence=_confidence(score),
                block=block,
                line=index,
            )
        )
    line_level = any(" " in word.text for word in words)
    return words, line_level


def _words_from_text_word(
    word_lines: list,
    word_boxes: list,
    page: dict,
    scale: float,
    block: int,
    image: Image.Image | None = None,
) -> list[OcrWord]:
    if len(word_lines) != len(word_boxes):
        raise OcrError(
            f"Paddle OCR texts and boxes do not match "
            f"({len(word_lines)} word lines, {len(word_boxes)} box lines)."
        )
    scores = _as_list(page.get("rec_scores"))
    parents = page.get("rec_polys")
    if parents is None or _is_empty(parents):
        parents = page.get("rec_boxes")
    if parents is None or _is_empty(parents):
        parents = page.get("dt_polys")
    parents = _as_list(parents)
    words: list[OcrWord] = []
    line_bounds: list[tuple[float, float, float, float]] = []
    for line_no, (tokens, boxes) in enumerate(zip(word_lines, word_boxes)):
        token_list = _as_list(tokens)
        box_list = _as_list(boxes)
        if len(token_list) != len(box_list):
            raise OcrError(
                f"Paddle OCR texts and boxes do not match "
                f"({len(token_list)} words, {len(box_list)} boxes)."
            )
        if len(parents) != len(word_lines):
            raise OcrError("Paddle word geometry has no matching detected line bounds")
        score = scores[line_no] if line_no < len(scores) else 0.0
        confidence = _confidence(score)
        groups = _glue_word_tokens(token_list, box_list)
        rects = [_union_axis_aligned(shapes, scale) for _, shapes in groups]
        parent = _absorb_trailing_spill(_axis_aligned(parents[line_no], scale), rects)
        if (
            not all(math.isfinite(v) for rect in [parent, *rects] for v in rect)
            or parent[0] >= parent[2] or parent[1] >= parent[3]
            or any(
                r[0] >= r[2] or r[1] >= r[3]
                or r[0] < parent[0] or r[1] < parent[1]
                or r[2] > parent[2] or r[3] > parent[3]
                for r in rects
            )
        ):
            raise OcrError("Paddle word geometry is invalid or has ambiguous line ownership")
        if not rects:
            continue
        if any(
            max(parent[0], other[0]) < min(parent[2], other[2])
            and max(parent[1], other[1]) < min(parent[3], other[3])
            for other in line_bounds
        ):
            raise OcrError("Paddle word geometry has overlapping detected lines")
        line_bounds.append(parent)
        spread = [
            max((r[a] + r[a + 2]) / 2 for r in rects)
            - min((r[a] + r[a + 2]) / 2 for r in rects)
            for a in (0, 1)
        ]
        axis = 0 if spread[0] >= spread[1] else 1
        order = sorted(range(len(rects)), key=lambda i: rects[i][axis])
        if any(rects[left][axis + 2] > rects[right][axis] for left, right in zip(order, order[1:])):
            raise OcrError("Paddle word geometry has ambiguous line ownership")
        cuts = [
            _word_cut(rects[left], rects[right], parent, axis, scale, image)
            for left, right in zip(order, order[1:])
        ]
        # Detected lines can end two pixels short of descenders and final marks.
        pad = 2 * scale if image is not None else 0.0
        line = [parent[0] - pad, parent[1] - pad, parent[2] + pad, parent[3] + pad]
        edges = [line[axis], *cuts, line[axis + 2]]
        cells = {}
        for position, index in enumerate(order):
            cell = list(line)
            cell[axis], cell[axis + 2] = edges[position], edges[position + 1]
            cells[index] = cell
        # CTC word boxes can clip glyphs; partition their detected line at inter-word gaps.
        for index, (text, _) in enumerate(groups):
            x0, y0, x1, y1 = cells[index]
            words.append(
                OcrWord(
                    text=text,
                    x0=x0,
                    y0=y0,
                    x1=x1,
                    y1=y1,
                    confidence=confidence,
                    block=block,
                    line=line_no,
                )
            )
    return words


def _absorb_trailing_spill(
    parent: tuple[float, float, float, float],
    rects: list[tuple[float, float, float, float]],
) -> tuple[float, float, float, float]:
    """Grow a line to hold a last word that rounding pushed past its end.

    Paddle divides the line by a fractional column count but places words on whole
    columns, so the last word can overshoot by up to 1.5 columns. The recognizer
    reads 48 px high crops at 8 px per column, so that is a quarter of the line
    height. The line grows rather than the word shrinking, so no target ink is
    left uncovered.
    """
    x0, y0, x1, y1 = parent
    if not rects:
        return parent
    if y1 - y0 > 1.5 * (x1 - x0):  # Paddle's own vertical-line rule
        end = max(rect[3] for rect in rects)
        if y1 < end <= y1 + (x1 - x0) / 4:
            return x0, y0, x1, end
    else:
        end = max(rect[2] for rect in rects)
        if x1 < end <= x1 + (y1 - y0) / 4:
            return x0, y0, end, y1
    return parent


def _word_cut(
    left: tuple[float, float, float, float],
    right: tuple[float, float, float, float],
    parent: tuple[float, float, float, float],
    axis: int,
    scale: float,
    image: Image.Image | None,
) -> float:
    """Where to divide two neighbouring words along the reading axis.

    Paddle spaces characters evenly, so its boxes drift from proportional type and
    their midpoint can slice a letter, leaving part of it outside a redaction.
    """
    estimate = (left[axis + 2] + right[axis]) / 2
    if image is None:
        return estimate
    # Searching only between the two word centres keeps successive cuts ordered.
    start = math.ceil((left[axis] + left[axis + 2]) / 2 / scale)
    stop = math.floor((right[axis] + right[axis + 2]) / 2 / scale)
    cross = 1 - axis
    low = math.floor(parent[cross] / scale)
    high = math.ceil(parent[cross + 2] / scale)
    if stop <= start or high <= low:
        return estimate
    box = (start, low, stop, high) if axis == 0 else (low, start, high, stop)
    line = tuple(round(value / scale) for value in parent)
    histogram = image.crop(line).histogram()
    ink = _ink_per_step(image.crop(box), axis, histogram.index(max(histogram)))
    # The least ink, not zero: an underline or table rule crosses every gap.
    quiet = min(ink)
    runs: list[tuple[int, int]] = []
    begin = None
    for step, amount in enumerate([*ink, quiet + 1]):
        if amount == quiet:
            begin = step if begin is None else begin
        elif begin is not None:
            runs.append((begin, step))
            begin = None
    widest = max(end - begin for begin, end in runs)
    target = estimate / scale - start
    begin, end = min(
        (run for run in runs if run[1] - run[0] >= 0.6 * widest),
        key=lambda run: abs((run[0] + run[1]) / 2 - target),
    )
    return (start + (begin + end) / 2) * scale


def _ink_per_step(region: Image.Image, axis: int, background: int) -> list[int]:
    """Count pixels that differ from the background in each step along ``axis``."""
    marks = region.point([255 if abs(v - background) > 48 else 0 for v in range(256)])
    # Scanner specks would break up a word gap. Keep only marks with two marked
    # neighbours, which still keeps a stroke one pixel wide.
    supported = marks.filter(ImageFilter.BoxBlur(1)).point(
        [255 if v >= 84 else 0 for v in range(256)]
    )
    marks = ImageChops.darker(marks, supported)
    if axis == 0:
        marks = marks.transpose(Image.Transpose.TRANSPOSE)
    width, height = marks.size
    data = marks.tobytes()
    return [data.count(255, row * width, (row + 1) * width) for row in range(height)]


def _glue_word_tokens(tokens: list, boxes: list) -> list[tuple[str, list]]:
    """Join Paddle word pieces; whitespace tokens and edge spaces split."""
    groups: list[tuple[str, list]] = []
    text = ""
    shapes: list = []

    def flush() -> None:
        nonlocal text, shapes
        if text:
            groups.append((text, shapes))
        text = ""
        shapes = []

    for token, box in zip(tokens, boxes):
        raw = str(token)
        if not raw.strip():
            flush()
            continue
        if raw[0].isspace():
            flush()
        text += raw.strip()
        shapes.append(box)
        if raw[-1].isspace():
            flush()
    flush()
    return groups


def _words_from_v2_page(page: object, scale: float, block: int) -> list[OcrWord]:
    words: list[OcrWord] = []
    if not isinstance(page, (list, tuple)):
        return words
    for index, item in enumerate(page):
        if not _is_v2_item(item):
            continue
        box, payload = item
        text = str(payload[0]).strip()
        if not text:
            continue
        score = payload[1] if len(payload) > 1 else 0.0
        x0, y0, x1, y1 = _axis_aligned(box, scale)
        words.append(
            OcrWord(
                text=text,
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                confidence=_confidence(score),
                block=block,
                line=index,
            )
        )
    return words


def _union_axis_aligned(shapes: list, scale: float) -> tuple[float, float, float, float]:
    rects = [_axis_aligned(shape, scale) for shape in shapes]
    return (
        min(rect[0] for rect in rects),
        min(rect[1] for rect in rects),
        max(rect[2] for rect in rects),
        max(rect[3] for rect in rects),
    )


def _axis_aligned(shape: object, scale: float) -> tuple[float, float, float, float]:
    coords = _flatten_xy(shape)
    if not math.isfinite(scale) or not all(math.isfinite(value) for value in coords):
        raise OcrError("Paddle word geometry contains nonfinite coordinates")
    xs = coords[0::2]
    ys = coords[1::2]
    if not xs or not ys:
        return 0.0, 0.0, 0.0, 0.0
    return min(xs) * scale, min(ys) * scale, max(xs) * scale, max(ys) * scale


def _flatten_xy(shape: object) -> list[float]:
    if hasattr(shape, "tolist"):
        shape = shape.tolist()
    flat: list[float] = []

    def walk(node: object) -> None:
        if isinstance(node, (int, float)):
            flat.append(float(node))
            return
        if isinstance(node, (list, tuple)):
            for child in node:
                walk(child)
            return
        try:
            flat.append(float(node))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return

    walk(shape)
    return flat


def _confidence(raw: object) -> float:
    value = float(raw)
    if value > 1.0:
        value /= 100.0
    return max(0.0, min(1.0, value))


def _as_list(value: object) -> list:
    if value is None:
        return []
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return []


def _is_empty(value: object) -> bool:
    try:
        return len(value) == 0  # type: ignore[arg-type]
    except TypeError:
        return False
