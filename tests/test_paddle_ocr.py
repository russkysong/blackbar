"""PaddleOCR optional backend: map detect+recognize output onto OcrWord.

Tests that build Paddle dicts/lists by hand are mocked-output contracts.
They do not prove that a real Paddle run covers the intended pixels.
Live geometry tests are at the bottom and skip when the runtime is missing.
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

import fitz
from PIL import Image
import pytest

from redactor.config import Settings
from redactor.ocr import engine as ocr_engine
from redactor.ocr import paddle as paddle_module
from redactor.ocr.engine import OcrError, OcrWord


def test_default_ocr_backend_is_tesseract():
    assert Settings().ocr_backend == "tesseract"


# --- mocked output: conversion and confidence contracts ---


def test_mocked_v3_boxes_scale_to_pdf_points():
    from redactor.ocr.paddle import words_from_paddle_result

    result = {
        "rec_texts": ["Caldera", "Robotics"],
        "rec_scores": [0.97, 0.88],
        "rec_boxes": [[10, 20, 40, 36], [42, 20, 90, 36]],
    }
    words = words_from_paddle_result(result, scale=0.24)
    assert [w.text for w in words] == ["Caldera", "Robotics"]
    assert words[0].x0 == 10 * 0.24
    assert words[0].y0 == 20 * 0.24
    assert words[0].x1 == 40 * 0.24
    assert words[0].y1 == 36 * 0.24
    assert words[0].confidence == 0.97
    assert words[1].confidence == 0.88
    assert words[0].line == 0
    assert words[1].line == 1


def test_mocked_v3_polys_use_axis_aligned_bounds():
    from redactor.ocr.paddle import words_from_paddle_result

    result = {
        "rec_texts": ["Nimbus"],
        "rec_scores": [0.91],
        "rec_polys": [[[5, 8], [25, 7], [26, 18], [4, 19]]],
    }
    word = words_from_paddle_result(result, scale=1.0)[0]
    assert word.text == "Nimbus"
    assert word.x0 == 4
    assert word.y0 == 7
    assert word.x1 == 26
    assert word.y1 == 19


def test_mocked_v2_list_and_percent_scores():
    from redactor.ocr.paddle import words_from_paddle_result

    result = [
        [
            [[[0, 0], [10, 0], [10, 8], [0, 8]], ("Hello", 96.0)],
            [[[12, 0], [40, 0], [40, 8], [12, 8]], ("World", 0.5)],
        ]
    ]
    words = words_from_paddle_result(result, scale=2.0)
    assert [w.text for w in words] == ["Hello", "World"]
    assert words[0].confidence == 0.96
    assert words[1].confidence == 0.5
    assert words[0].x1 == 20.0


def test_mocked_unwrap_res_and_skip_empty():
    from redactor.ocr.paddle import words_from_paddle_result

    result = {
        "res": {
            "rec_texts": ["", "Keep"],
            "rec_scores": [0.9, 0.8],
            "rec_boxes": [[0, 0, 1, 1], [2, 2, 8, 9]],
        }
    }
    words = words_from_paddle_result(result, scale=1.0)
    assert [w.text for w in words] == ["Keep"]
    assert words[0].x0 == 2


def test_mocked_empty_v3_page_is_valid_empty():
    from redactor.ocr.paddle import words_from_paddle_result

    assert words_from_paddle_result(
        {"rec_texts": [], "rec_scores": [], "rec_boxes": []}, scale=1.0
    ) == []
    assert words_from_paddle_result([], scale=1.0) == []


def test_mocked_confidence_one_is_not_percent():
    from redactor.ocr.paddle import _confidence

    assert _confidence(1.0) == 1.0
    assert _confidence(0.96) == 0.96
    assert _confidence(96) == 0.96
    assert _confidence(100) == 1.0


def test_mocked_text_word_glues_pieces_and_keeps_neighbors():
    """Installed Paddle 3.x keeps the line in rec_texts; words are text_word."""
    from redactor.ocr.paddle import words_from_paddle_result

    result = {
        "rec_texts": ["SECRET_NAME nearby PUBLIC_TEXT"],
        "rec_scores": [0.99],
        "rec_boxes": [[10, 20, 400, 40]],
        "text_word": [["SECRET", "_", "NAME", " ", "nearby", " ", "PUBLIC", "_", "TEXT"]],
        "text_word_boxes": [
            [
                [10, 20, 80, 40],
                [80, 20, 90, 40],
                [90, 20, 160, 40],
                [160, 20, 168, 40],
                [170, 20, 230, 40],
                [230, 20, 238, 40],
                [240, 20, 320, 40],
                [320, 20, 328, 40],
                [328, 20, 400, 40],
            ]
        ],
    }
    words = words_from_paddle_result(result, scale=1.0)
    assert [w.text for w in words] == ["SECRET_NAME", "nearby", "PUBLIC_TEXT"]
    assert words[0].x0 == 10 and words[0].x1 == 165  # Line cells split the whitespace gap.
    assert words[2].x0 == 235 and words[2].x1 == 400
    assert words[0].confidence == 0.99
    assert words[0].line == words[2].line == 0


def test_mocked_korean_text_word_keeps_space_separated_tokens():
    from redactor.ocr.paddle import words_from_paddle_result

    result = {
        "rec_texts": ["한빛로펌", "비밀대상 nearby PUBLIC"],
        "rec_scores": [0.97, 0.95],
        "rec_boxes": [[10, 10, 90, 30], [10, 40, 300, 60]],
        "text_word": [["한빛로펌"], ["비밀대상 ", "nearby", " ", "PUBLIC"]],
        "text_word_boxes": [
            [[10, 10, 90, 30]],
            [[10, 40, 90, 60], [100, 40, 170, 60], [170, 40, 178, 60], [180, 40, 300, 60]],
        ],
    }
    words = words_from_paddle_result(result, scale=1.0)
    assert [w.text for w in words] == ["한빛로펌", "비밀대상", "nearby", "PUBLIC"]
    assert words[1].x1 == 95
    assert words[3].x0 == 175


def test_mocked_line_rec_texts_keep_whole_line_box():
    from redactor.ocr.paddle import words_from_paddle_result

    words = words_from_paddle_result(
        {
            "rec_texts": ["SECRET_NAME nearby PUBLIC_TEXT"],
            "rec_scores": [0.99],
            "rec_boxes": [[10, 20, 400, 40]],
        },
        scale=1.0,
    )
    assert [w.text for w in words] == ["SECRET_NAME nearby PUBLIC_TEXT"]
    assert (words[0].x0, words[0].x1) == (10, 400)


def test_mocked_unsupported_output_raises():
    from redactor.ocr.paddle import words_from_paddle_result

    with pytest.raises(OcrError, match="unsupported"):
        words_from_paddle_result({"unrelated": True}, scale=1.0)
    with pytest.raises(OcrError, match="unsupported"):
        words_from_paddle_result(None, scale=1.0)
    with pytest.raises(OcrError, match="unsupported"):
        words_from_paddle_result("not-ocr", scale=1.0)


def test_mocked_mismatched_text_and_box_counts_raise():
    from redactor.ocr.paddle import words_from_paddle_result

    with pytest.raises(OcrError, match="do not match"):
        words_from_paddle_result(
            {
                "rec_texts": ["SECRET", "PUBLIC"],
                "rec_scores": [0.9, 0.9],
                "rec_boxes": [[0, 0, 10, 10]],
            },
            scale=1.0,
        )
    with pytest.raises(OcrError, match="do not match"):
        words_from_paddle_result(
            {
                "rec_texts": ["SECRET"],
                "rec_scores": [0.9],
                "text_word": [["SECRET", "NAME"]],
                "text_word_boxes": [[[0, 0, 10, 10]]],
            },
            scale=1.0,
        )


def test_paddle_lang_maps_tesseract_ids():
    from redactor.ocr.paddle import paddle_lang_from_ocr_lang

    assert paddle_lang_from_ocr_lang("kor") == "korean"
    assert paddle_lang_from_ocr_lang("eng") == "en"
    assert paddle_lang_from_ocr_lang("jpn") == "japan"
    assert paddle_lang_from_ocr_lang("chi_sim") == "ch"
    assert paddle_lang_from_ocr_lang("chi_tra") == "chinese_cht"
    assert paddle_lang_from_ocr_lang("korean") == "korean"


def test_paddle_auto_lang_without_tesseract_raises(monkeypatch):
    from redactor.ocr import paddle as paddle_ocr

    monkeypatch.setattr(paddle_ocr, "tesseract_available", lambda: False)
    monkeypatch.setattr(
        paddle_ocr, "get_settings", lambda: Settings(ocr_backend="paddle", ocr_lang="auto")
    )
    with pytest.raises(OcrError, match="REDACTOR_OCR_LANG"):
        paddle_ocr.paddle_lang_from_ocr_lang("auto")
    with pytest.raises(OcrError, match="Tesseract OSD"):
        paddle_ocr._resolve_lang(Path("unused.png"), None)


def test_mocked_quality_gate_uses_normalized_confidence(monkeypatch, tmp_path):
    from redactor.ocr import paddle as paddle_ocr

    png = tmp_path / "page.png"
    Image.new("L", (200, 60), 255).save(png)
    low = {
        "rec_texts": ["a", "b", "c", "d", "e"],
        "rec_scores": [40, 40, 40, 40, 40],
        "rec_boxes": [[0, 0, 1, 1]] * 5,
    }
    high = {
        "rec_texts": ["a", "b", "c", "d", "e"],
        "rec_scores": [96, 96, 96, 96, 96],
        "rec_boxes": [[0, 0, 1, 1]] * 5,
    }
    monkeypatch.setattr(
        paddle_ocr, "get_settings", lambda: Settings(ocr_min_median_confidence=0.50)
    )
    monkeypatch.setattr(paddle_ocr, "_predict", lambda *_a, **_k: low)
    with pytest.raises(OcrError, match="quality is too low"):
        paddle_ocr._recognize(png, 1.0, "eng", enforce_quality=True)
    monkeypatch.setattr(paddle_ocr, "_predict", lambda *_a, **_k: high)
    words = paddle_ocr._recognize(png, 1.0, "eng", enforce_quality=True)
    assert all(w.confidence == 0.96 for w in words)


def test_mocked_missing_engine_is_a_clear_failure(monkeypatch):
    import sys
    import types

    from redactor.ocr import paddle as paddle_ocr

    paddle_ocr._ENGINES.clear()
    fake = types.ModuleType("paddleocr")

    class Boom:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("paddlepaddle is not installed")

    fake.PaddleOCR = Boom
    monkeypatch.setitem(sys.modules, "paddleocr", fake)
    monkeypatch.setattr(
        paddle_ocr, "get_settings", lambda: Settings(ocr_backend="paddle", ocr_lang="eng")
    )
    with pytest.raises(OcrError, match="failed to start"):
        paddle_ocr._get_engine("en")


# --- mocked output: backend separation ---


def test_ocr_available_follows_paddle_backend(monkeypatch):
    monkeypatch.setattr(
        ocr_engine, "get_settings", lambda: Settings(ocr_backend="paddle")
    )
    monkeypatch.setattr("redactor.ocr.paddle.paddle_available", lambda: True)
    assert ocr_engine.ocr_available() is True
    monkeypatch.setattr("redactor.ocr.paddle.paddle_available", lambda: False)
    assert ocr_engine.ocr_available() is False


def test_ocr_page_dispatches_to_paddle_backend(monkeypatch):
    called = {}

    def fake_paddle(page, lang=None, *, enforce_quality=True):
        called["page"] = page
        called["lang"] = lang
        called["enforce_quality"] = enforce_quality
        return [OcrWord("Hello", 0, 0, 10, 10, 0.9)]

    monkeypatch.setattr(
        ocr_engine, "get_settings", lambda: Settings(ocr_backend="paddle")
    )
    monkeypatch.setattr("redactor.ocr.paddle.ocr_page", fake_paddle)
    page = object()
    words = ocr_engine.ocr_page(page, lang="kor")
    assert called["page"] is page
    assert called["lang"] == "kor"
    assert called["enforce_quality"] is True
    assert words[0].text == "Hello"


def test_missing_paddle_is_unavailable_skip(monkeypatch):
    monkeypatch.setattr(
        ocr_engine, "get_settings", lambda: Settings(ocr_backend="paddle")
    )
    monkeypatch.setattr("redactor.ocr.paddle.paddle_available", lambda: False)
    with pytest.raises(OcrError, match="paddleocr not found"):
        ocr_engine.ocr_page(object())
    assert (
        ocr_engine.classify_ocr_skip(
            OcrError(
                "paddleocr not found. Install it (pip install 'blackbar[ocr-paddle]')."
            )
        )
        == "unavailable"
    )


def test_page_cache_does_not_reuse_tesseract_words_for_paddle(monkeypatch, tmp_path):
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"cache-key-only")
    page = type("Page", (), {"number": 0})()
    ocr_engine._PAGE_CACHE.clear()
    ocr_engine._DOCUMENT_LANG_CACHE.clear()

    monkeypatch.setattr(
        ocr_engine, "get_settings", lambda: Settings(ocr_backend="tesseract", ocr_lang="eng")
    )
    monkeypatch.setattr(
        ocr_engine,
        "ocr_page",
        lambda _page, lang=None, **_k: [OcrWord("tess", 0, 0, 1, 1, 0.9)],
    )
    tess_words = ocr_engine.ocr_page_cached(pdf, page)
    assert tess_words[0].text == "tess"

    monkeypatch.setattr(
        ocr_engine, "get_settings", lambda: Settings(ocr_backend="paddle", ocr_lang="eng")
    )
    monkeypatch.setattr(
        ocr_engine,
        "ocr_page",
        lambda _page, lang=None, **_k: [OcrWord("paddle", 0, 0, 1, 1, 0.9)],
    )
    paddle_words = ocr_engine.ocr_page_cached(pdf, page)
    assert paddle_words[0].text == "paddle"


def test_page_cache_does_not_reuse_across_lang_or_dpi(monkeypatch, tmp_path):
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"cache-key-only")
    page = type("Page", (), {"number": 0})()
    ocr_engine._PAGE_CACHE.clear()
    ocr_engine._DOCUMENT_LANG_CACHE.clear()
    seen: list[str] = []

    def fake_ocr(_page, lang=None, **_k):
        settings = ocr_engine.get_settings()
        token = f"{lang or settings.ocr_lang}:{settings.ocr_dpi}"
        seen.append(token)
        return [OcrWord(token, 0, 0, 1, 1, 0.9)]

    monkeypatch.setattr(ocr_engine, "ocr_page", fake_ocr)
    monkeypatch.setattr(
        ocr_engine,
        "get_settings",
        lambda: Settings(ocr_backend="paddle", ocr_lang="eng", ocr_dpi=150),
    )
    first = ocr_engine.ocr_page_cached(pdf, page)
    monkeypatch.setattr(
        ocr_engine,
        "get_settings",
        lambda: Settings(ocr_backend="paddle", ocr_lang="eng", ocr_dpi=300),
    )
    second = ocr_engine.ocr_page_cached(pdf, page)
    monkeypatch.setattr(
        ocr_engine,
        "get_settings",
        lambda: Settings(ocr_backend="paddle", ocr_lang="kor", ocr_dpi=300),
    )
    third = ocr_engine.ocr_page_cached(pdf, page)
    assert first[0].text != second[0].text
    assert second[0].text != third[0].text
    assert seen == ["eng:150", "eng:300", "kor:300"]


def test_pdf_index_cache_does_not_reuse_across_ocr_backend(monkeypatch, tmp_path):
    from redactor.pdf.document import PdfDocument, clear_pdf_index_cache

    pdf = _image_only_pdf(tmp_path / "scan.pdf", "SECRET_NAME nearby PUBLIC_TEXT")
    clear_pdf_index_cache()
    monkeypatch.setattr("redactor.ocr.engine.ocr_available", lambda: True)

    def fake_cached(_path, _page):
        backend = ocr_engine.get_settings().ocr_backend
        return [OcrWord(backend, 10, 10, 80, 30, 0.9)]

    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", fake_cached)
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_backend="tesseract", ocr_lang="eng", ocr_enabled=True),
    )
    monkeypatch.setattr(
        ocr_engine,
        "get_settings",
        lambda: Settings(ocr_backend="tesseract", ocr_lang="eng", ocr_enabled=True),
    )
    with PdfDocument(pdf, ocr=True) as doc:
        tess_text = doc.text
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_backend="paddle", ocr_lang="eng", ocr_enabled=True),
    )
    monkeypatch.setattr(
        ocr_engine,
        "get_settings",
        lambda: Settings(ocr_backend="paddle", ocr_lang="eng", ocr_enabled=True),
    )
    with PdfDocument(pdf, ocr=True) as doc:
        paddle_text = doc.text
    assert tess_text == "tesseract"
    assert paddle_text == "paddle"
    clear_pdf_index_cache()


def test_mocked_line_token_locate_and_export_cover_the_whole_line(monkeypatch, tmp_path):
    from redactor.pdf.document import PdfDocument, clear_pdf_index_cache
    from redactor.pdf.locate import find_all_occurrences, locate
    from redactor.pdf.redact import apply_redactions

    pdf = _image_only_pdf(tmp_path / "scan.pdf", "SECRET_NAME nearby PUBLIC_TEXT")
    digital = fitz.open()
    page = digital.new_page(width=500, height=160)
    page.insert_text((40, 80), "SECRET_NAME nearby PUBLIC_TEXT", fontsize=16)
    secret = tuple(page.search_for("SECRET_NAME")[0])
    public = tuple(page.search_for("PUBLIC_TEXT")[0])
    line = (
        min(secret[0], public[0]),
        min(secret[1], public[1]),
        max(secret[2], public[2]),
        max(secret[3], public[3]),
    )
    digital.close()

    clear_pdf_index_cache()
    monkeypatch.setattr("redactor.ocr.engine.ocr_available", lambda: True)
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_backend="paddle", ocr_lang="eng", ocr_enabled=True),
    )
    monkeypatch.setattr(
        ocr_engine,
        "get_settings",
        lambda: Settings(ocr_backend="paddle", ocr_lang="eng", ocr_enabled=True),
    )

    def fake_cached(_path, _page):
        return [
            OcrWord(
                "SECRET_NAME nearby PUBLIC_TEXT",
                line[0],
                line[1],
                line[2],
                line[3],
                0.99,
            )
        ]

    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", fake_cached)
    with PdfDocument(pdf, ocr=True) as doc:
        hits = find_all_occurrences(doc.text, "SECRET_NAME")
        assert hits
        boxes = locate(doc, *hits[0])
    assert len(boxes) == 1
    painted = (boxes[0].x0, boxes[0].y0, boxes[0].x1, boxes[0].y1)
    assert painted[0] <= public[0] + 1
    assert painted[2] >= public[2] - 1

    out = tmp_path / "redacted.pdf"
    apply_redactions(pdf, boxes, out)
    exported = fitz.open(out)
    try:
        assert _mean_gray(exported[0], secret) < 40
        assert _mean_gray(exported[0], public) < 40
    finally:
        exported.close()
    clear_pdf_index_cache()


# --- live Paddle geometry: skip when the runtime cannot predict ---


def _paddle_live_ready() -> bool:
    from importlib.util import find_spec

    return find_spec("paddleocr") is not None and (
        find_spec("onnxruntime") is not None or find_spec("paddle") is not None
    )


def _korean_font() -> str | None:
    for path in (
        "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    ):
        if Path(path).exists():
            return path
    return None


def _image_only_pdf(dest: Path, text: str, *, fontfile: str | None = None, fontname: str = "helv", fontsize: int = 16, rotate: int = 0, clip: fitz.Rect | None = None) -> Path:
    src = fitz.open()
    page = src.new_page(width=520, height=180)
    if fontfile:
        page.insert_font(fontname="ko", fontfile=fontfile)
        fontname = "ko"
    page.insert_text((40, 80), text, fontsize=fontsize, fontname=fontname)
    dpi = 200
    if rotate:
        pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72).prerotate(rotate), clip=clip)
    else:
        pix = page.get_pixmap(dpi=dpi, clip=clip)
    src.close()
    out = fitz.open()
    width = pix.width * 72 / dpi
    height = pix.height * 72 / dpi
    image_page = out.new_page(width=width, height=height)
    image_page.insert_image(image_page.rect, pixmap=pix)
    out.save(dest)
    out.close()
    return dest


def _mean_gray(page, rect: tuple[float, float, float, float]) -> float:
    clip = fitz.Rect(rect)
    pix = page.get_pixmap(clip=clip, dpi=72, colorspace=fitz.csGRAY)
    samples = pix.samples
    return sum(samples) / max(len(samples), 1)


def _ink(rect: tuple[float, float, float, float], pad: float = 5.0) -> tuple[float, float, float, float]:
    """Interior of a font bbox; search_for includes side bearings Paddle does not."""
    return (rect[0] + pad, rect[1] + pad, rect[2] - pad, rect[3] - pad)


def _coverage_fraction(box: tuple[float, float, float, float], target: tuple[float, float, float, float]) -> float:
    ix0, iy0 = max(box[0], target[0]), max(box[1], target[1])
    ix1, iy1 = min(box[2], target[2]), min(box[3], target[3])
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    area = max(0.0, target[2] - target[0]) * max(0.0, target[3] - target[1])
    return inter / area if area else 0.0


def _word_surface(doc, word) -> str:
    return doc.text[word.start:word.end]


def _paint_secret(doc, secret_needle: str, secret_rect: tuple[float, float, float, float]):
    from redactor.pdf.locate import find_all_occurrences, locate

    exact = find_all_occurrences(doc.text, secret_needle)
    if exact:
        return locate(doc, *exact[0])
    overlapping = [
        word
        for word in doc.words
        if _coverage_fraction(word.rect, secret_rect) >= 0.3
        or _coverage_fraction(secret_rect, word.rect) >= 0.5
    ]
    assert overlapping, (doc.text, [_word_surface(doc, word) for word in doc.words])
    return locate(doc, overlapping[0].start, overlapping[-1].end)


def _paddle_settings(**overrides) -> Settings:
    values = dict(
        ocr_backend="paddle",
        ocr_lang="eng",
        ocr_enabled=True,
        ocr_dpi=150,
        ocr_timeout_seconds=120.0,
        ocr_max_workers=1,
        scanned_page_min_chars=24,
    )
    values.update(overrides)
    return Settings(**values)


def _use_paddle_settings(monkeypatch, settings: Settings) -> None:
    monkeypatch.setenv("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    monkeypatch.setattr("redactor.config.get_settings", lambda: settings)
    monkeypatch.setattr("redactor.ocr.engine.get_settings", lambda: settings)
    monkeypatch.setattr("redactor.ocr.paddle.get_settings", lambda: settings)
    ocr_engine._PAGE_CACHE.clear()
    ocr_engine._DOCUMENT_LANG_CACHE.clear()


def _truth_rects(text: str, secret: str, public: str, **draw) -> tuple[tuple, tuple]:
    doc = fitz.open()
    page = doc.new_page(width=520, height=180)
    fontfile = draw.get("fontfile")
    fontname = "helv"
    if fontfile:
        page.insert_font(fontname="ko", fontfile=fontfile)
        fontname = "ko"
    page.insert_text((40, 80), text, fontsize=draw.get("fontsize", 16), fontname=fontname)
    secret_rect = tuple(page.search_for(secret)[0])
    public_rect = tuple(page.search_for(public)[0])
    doc.close()
    return secret_rect, public_rect


@pytest.mark.skipif(not _paddle_live_ready(), reason="PaddleOCR runtime is not installed")
def test_live_paddle_english_boxes_cover_target_and_preserve_neighbor(monkeypatch, tmp_path):
    from redactor.pdf.document import PdfDocument, clear_pdf_index_cache
    from redactor.pdf.redact import apply_redactions

    text = "SECRET_NAME nearby PUBLIC_TEXT"
    pdf = _image_only_pdf(tmp_path / "en.pdf", text)
    secret, public = _truth_rects(text, "SECRET_NAME", "PUBLIC_TEXT")
    clear_pdf_index_cache()
    _use_paddle_settings(monkeypatch, _paddle_settings(ocr_dpi=150))
    with PdfDocument(pdf, ocr=True) as doc:
        tokens = [_word_surface(doc, word) for word in doc.words]
        # Installed Paddle 3.7 keeps the line in rec_texts; the adapter must
        # emit word tokens so PUBLIC is not the same box as SECRET.
        assert "SECRET_NAME" in tokens, tokens
        assert "PUBLIC_TEXT" in tokens, tokens
        assert not any("SECRET_NAME" in token and "PUBLIC" in token for token in tokens)
        boxes = _paint_secret(doc, "SECRET_NAME", secret)
        painted = (boxes[0].x0, boxes[0].y0, boxes[0].x1, boxes[0].y1)
        assert _coverage_fraction(painted, _ink(secret)) >= 0.9, (painted, secret, tokens)
        assert _coverage_fraction(painted, public) < 0.15, (painted, public, tokens)

    out = tmp_path / "en-redacted.pdf"
    apply_redactions(pdf, boxes, out)
    exported = fitz.open(out)
    try:
        assert _mean_gray(exported[0], _ink(secret, 4)) < 20
        assert _mean_gray(exported[0], public) > 140
    finally:
        exported.close()
    clear_pdf_index_cache()


@pytest.mark.skipif(not _paddle_live_ready(), reason="PaddleOCR runtime is not installed")
def test_live_paddle_english_second_resolution_and_rotated_crop(monkeypatch, tmp_path):
    from redactor.pdf.document import PdfDocument, clear_pdf_index_cache
    from redactor.pdf.locate import find_all_occurrences, locate
    from redactor.pdf.redact import apply_redactions

    text = "SECRET_NAME nearby PUBLIC_TEXT"
    pdf_300 = _image_only_pdf(tmp_path / "en300.pdf", text)
    secret, public = _truth_rects(text, "SECRET_NAME", "PUBLIC_TEXT")
    clear_pdf_index_cache()
    _use_paddle_settings(monkeypatch, _paddle_settings(ocr_dpi=300))
    with PdfDocument(pdf_300, ocr=True) as doc:
        boxes = _paint_secret(doc, "SECRET_NAME", secret)
        painted = (boxes[0].x0, boxes[0].y0, boxes[0].x1, boxes[0].y1)
        assert _coverage_fraction(painted, _ink(secret)) >= 0.9, (painted, secret, doc.text)
        assert _coverage_fraction(painted, public) < 0.15, (painted, public, doc.text)
    out = tmp_path / "en300-redacted.pdf"
    apply_redactions(pdf_300, boxes, out)
    exported = fitz.open(out)
    try:
        assert _mean_gray(exported[0], _ink(secret, 4)) < 20
        assert _mean_gray(exported[0], public) > 140
    finally:
        exported.close()

    rotated = _image_only_pdf(tmp_path / "en-rot.pdf", text, rotate=90)
    _use_paddle_settings(monkeypatch, _paddle_settings(ocr_dpi=150))
    with PdfDocument(rotated, ocr=True) as doc:
        tokens = [_word_surface(doc, word) for word in doc.words]
        assert doc.words, "rotated scan produced no OCR words"
        assert any("SECRET" in token for token in tokens), tokens
        page_rect = doc.doc[0].rect
        for word in doc.words:
            assert 0 <= word.rect[0] < word.rect[2] <= page_rect.width + 2
            assert 0 <= word.rect[1] < word.rect[3] <= page_rect.height + 2
        exact = find_all_occurrences(doc.text, "SECRET_NAME")
        assert exact, doc.text
        rot_boxes = locate(doc, *exact[0])
        public_hits = find_all_occurrences(doc.text, "PUBLIC_TEXT")
        assert public_hits, doc.text
        public_box = locate(doc, *public_hits[0])[0]
        secret_box = rot_boxes[0]
        assert secret_box.x1 <= public_box.x0 + 2 or secret_box.y1 <= public_box.y0 + 2 or public_box.x1 <= secret_box.x0 + 2
    rot_out = tmp_path / "en-rot-redacted.pdf"
    apply_redactions(rotated, rot_boxes, rot_out)
    exported = fitz.open(rot_out)
    try:
        secret_rect = (secret_box.x0, secret_box.y0, secret_box.x1, secret_box.y1)
        public_rect = (public_box.x0, public_box.y0, public_box.x1, public_box.y1)
        assert _mean_gray(exported[0], secret_rect) < 40
        assert _mean_gray(exported[0], public_rect) > 140
    finally:
        exported.close()

    cropped = _image_only_pdf(
        tmp_path / "en-crop.pdf",
        text,
        clip=fitz.Rect(20, 40, 500, 140),
    )
    crop_secret = (
        secret[0] - 20,
        secret[1] - 40,
        secret[2] - 20,
        secret[3] - 40,
    )
    crop_public = (
        public[0] - 20,
        public[1] - 40,
        public[2] - 20,
        public[3] - 40,
    )
    with PdfDocument(cropped, ocr=True) as doc:
        boxes = _paint_secret(doc, "SECRET_NAME", crop_secret)
        painted = (boxes[0].x0, boxes[0].y0, boxes[0].x1, boxes[0].y1)
        assert _coverage_fraction(painted, _ink(crop_secret)) >= 0.9, (painted, crop_secret, doc.text)
        assert _coverage_fraction(painted, crop_public) < 0.15, (painted, crop_public, doc.text)
    out = tmp_path / "en-crop-redacted.pdf"
    apply_redactions(cropped, boxes, out)
    exported = fitz.open(out)
    try:
        assert _mean_gray(exported[0], _ink(crop_secret, 4)) < 20
        assert _mean_gray(exported[0], crop_public) > 140
    finally:
        exported.close()
    clear_pdf_index_cache()


@pytest.mark.skipif(not _paddle_live_ready(), reason="PaddleOCR runtime is not installed")
@pytest.mark.skipif(_korean_font() is None, reason="Korean test font is not installed")
def test_live_paddle_korean_explicit_lang_without_osd(monkeypatch, tmp_path):
    from redactor.pdf.document import PdfDocument, clear_pdf_index_cache
    from redactor.pdf.redact import apply_redactions

    font = _korean_font()
    text = "한빛로펌    공개조항"
    pdf = _image_only_pdf(tmp_path / "ko.pdf", text, fontfile=font, fontsize=18)
    secret, public = _truth_rects(text, "한빛로펌", "공개조항", fontfile=font, fontsize=18)
    clear_pdf_index_cache()
    _use_paddle_settings(monkeypatch, _paddle_settings(ocr_lang="kor", ocr_dpi=150))
    with PdfDocument(pdf, ocr=True) as doc:
        tokens = [_word_surface(doc, word) for word in doc.words]
        boxes = _paint_secret(doc, "한빛로펌", secret)
        painted = (boxes[0].x0, boxes[0].y0, boxes[0].x1, boxes[0].y1)
        assert _coverage_fraction(painted, _ink(secret)) >= 0.9, (painted, secret, doc.text, tokens)
        assert _coverage_fraction(painted, public) < 0.15, (painted, public, tokens)
        monkeypatch.setattr("redactor.ocr.paddle.tesseract_available", lambda: False)
        from redactor.ocr.paddle import paddle_lang_from_ocr_lang

        assert paddle_lang_from_ocr_lang("kor") == "korean"
    out = tmp_path / "ko-redacted.pdf"
    apply_redactions(pdf, boxes, out)
    exported = fitz.open(out)
    try:
        assert _mean_gray(exported[0], _ink(secret, 4)) < 20
        assert _mean_gray(exported[0], public) > 140
    finally:
        exported.close()
    clear_pdf_index_cache()


def _slow_engine(monkeypatch, seconds: float, timeout: float) -> None:
    class Engine:
        def predict(self, path, **kwargs):
            time.sleep(seconds)
            return []

    monkeypatch.setattr(paddle_module, "_get_engine", lambda lang: Engine())
    monkeypatch.setattr(
        paddle_module, "get_settings", lambda: Settings(ocr_timeout_seconds=timeout)
    )


def test_page_timeout_excludes_time_queued_behind_other_pages(monkeypatch, tmp_path):
    _slow_engine(monkeypatch, seconds=0.3, timeout=0.8)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: paddle_module._predict(tmp_path, "en"), range(4)))
    assert results == [[]] * 4


def test_page_slower_than_its_own_timeout_still_fails(monkeypatch, tmp_path):
    _slow_engine(monkeypatch, seconds=0.3, timeout=0.05)
    with pytest.raises(OcrError, match="timed out"):
        paddle_module._predict(tmp_path, "en")
