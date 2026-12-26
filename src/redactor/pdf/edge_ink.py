"""Find letters that a redaction box on a scanned page cuts through.

Clearing the pixels under a box proves nothing about the part of a letter that
sticks out beside it, which can still give the first or last letter away.
"""

from __future__ import annotations

import fitz
import numpy as np

from redactor.models import RedactionBox

_MAX_PIXELS = 20_000_000
# Faint scan grain and the antialiased rim of a letter are not readable ink.
_MIN_CONTRAST = 40


def cut_letters(
    page: fitz.Page,
    checked: list[RedactionBox],
    covering: list[RedactionBox],
    *,
    dpi: int,
) -> list[tuple[str, ...]]:
    """For each box in ``checked``, the sides where part of a letter stays visible.

    ``covering`` is every box that will be burned into the page: ink outside one
    box is fine when a neighbouring box removes it.
    """
    if not checked:
        return []
    area = page.rect.width * page.rect.height / 72**2
    dpi = max(36, min(dpi, int((_MAX_PIXELS / max(area, 1e-6)) ** 0.5)))
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    gray = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : pix.width]
    return cut_letters_in_raster(gray, dpi / 72, checked, covering)


def cut_letters_in_raster(
    gray: np.ndarray, scale: float, checked: list[RedactionBox], covering: list[RedactionBox]
) -> list[tuple[str, ...]]:
    cleared = np.zeros(gray.shape, bool)
    for box in covering:
        x0, y0, x1, y1 = _pixels(box, scale, gray.shape)
        cleared[y0:y1, x0:x1] = True
    return [_cut_sides(gray, cleared, _pixels(box, scale, gray.shape)) for box in checked]


def _pixels(box: RedactionBox, scale: float, shape: tuple[int, ...]) -> tuple[int, int, int, int]:
    height, width = shape
    return (
        max(0, int(np.floor(box.x0 * scale))),
        max(0, int(np.floor(box.y0 * scale))),
        min(width, int(np.ceil(box.x1 * scale))),
        min(height, int(np.ceil(box.y1 * scale))),
    )


def cover_cut_letters(
    gray: np.ndarray, rect: tuple[float, float, float, float]
) -> tuple[float, float, float, float]:
    """Grow a word box, in pixels, over the rest of any letter it cuts through.

    OCR engines place some word edges inside a letter; Tesseract does it on
    nearly every Korean line.
    """
    height, width = gray.shape
    x0, y0 = max(0, int(np.floor(rect[0]))), max(0, int(np.floor(rect[1])))
    x1, y1 = min(width, int(np.ceil(rect[2]))), min(height, int(np.ceil(rect[3])))
    grown = (x0, y0, x1, y1)
    # A grown edge can meet the next stroke of the same letter.
    for _ in range(3):
        cut = _cut_ink(gray, None, grown)
        if cut is None:
            break
        part, top, left, _size = cut
        rows, columns = np.nonzero(part)
        if not rows.size:
            break
        grown = (
            min(grown[0], left + int(columns.min())),
            min(grown[1], top + int(rows.min())),
            max(grown[2], left + int(columns.max()) + 1),
            max(grown[3], top + int(rows.max()) + 1),
        )
    if grown == (x0, y0, x1, y1):
        return rect
    return (
        min(rect[0], float(grown[0])),
        min(rect[1], float(grown[1])),
        max(rect[2], float(grown[2])),
        max(rect[3], float(grown[3])),
    )


def cover_missing_digits(
    gray: np.ndarray, rect: tuple[float, float, float, float], count: int
) -> tuple[float, float, float, float]:
    """Grow the box of a printed number, in pixels, until ``count`` characters are in it.

    Between two scripts Tesseract can hand the first digit to the word before:
    "金850,000" is boxed as "金8" and "50,000", and the 8 would stay readable.
    """
    height, width = gray.shape
    x0, y0 = max(0, int(np.floor(rect[0]))), max(0, int(np.floor(rect[1])))
    x1, y1 = min(width, int(np.ceil(rect[2]))), min(height, int(np.ceil(rect[3])))
    size = y1 - y0
    if x1 <= x0 or size < 8:
        return rect
    left = max(0, x0 - 3 * size)
    band = gray[y0:y1, left:min(width, x1 + 3 * size)].astype(np.int16)
    background = int(np.bincount(band.ravel(), minlength=256).argmax())
    distance = np.abs(band - background)
    ink = distance > max(_MIN_CONTRAST, int(distance.max()) // 2)
    edges = np.flatnonzero(np.diff(np.concatenate(([0], ink.any(axis=0).astype(np.int8), [0]))))
    glyphs = []
    for start, end in zip(edges[::2], edges[1::2]):
        rows = np.flatnonzero(ink[:, start:end].any(axis=1))
        glyphs.append((left + int(start), left + int(end), int(rows[-1] - rows[0]) + 1))
    inside = [i for i, (a, b, _) in enumerate(glyphs) if x0 <= (a + b) / 2 < x1]
    if not inside:
        return rect
    # Commas and hyphens are low, so the taller half of the glyphs are digits.
    tall = float(np.percentile([glyphs[i][2] for i in inside], 75))
    wide = float(np.median([b - a for a, b, high in (glyphs[i] for i in inside) if high > 0.8 * tall]))
    if wide > tall:  # touching digits cannot be counted
        return rect

    def is_digit(i: int) -> bool:
        a, b, high = glyphs[i]
        return b - a <= 1.25 * wide and 0.85 * tall <= high <= 1.15 * tall

    # The box may also reach over a comma or a letter of the next word.
    while inside and not is_digit(inside[0]):
        inside.pop(0)
    while inside and not is_digit(inside[-1]):
        inside.pop()
    if not inside:
        return rect
    first, last = inside[0], inside[-1]
    for _ in range(min(2, count - len(inside))):
        if first > 0 and is_digit(first - 1) and glyphs[first][0] - glyphs[first - 1][1] <= 0.5 * wide:
            first -= 1
        elif (last + 1 < len(glyphs) and is_digit(last + 1)
                and glyphs[last + 1][0] - glyphs[last][1] <= 0.5 * wide):
            last += 1
        else:
            break
    return (min(rect[0], float(glyphs[first][0] - 1)), rect[1],
            max(rect[2], float(glyphs[last][1] + 1)), rect[3])


def _cut_ink(
    gray: np.ndarray, cleared: np.ndarray | None, rect: tuple[int, int, int, int]
) -> tuple[np.ndarray, int, int, int] | None:
    """Visible ink that continues a stroke inside ``rect``: (mask, top, left, size)."""
    x0, y0, x1, y1 = rect
    size = min(y1 - y0, x1 - x0) if y1 - y0 > 1.5 * (x1 - x0) else y1 - y0
    if x1 <= x0 or size < 4:
        return None
    reach = int(1.2 * size) + 1
    top, left = max(0, y0 - reach), max(0, x0 - reach)
    window = gray[top : y1 + reach, left : x1 + reach].astype(np.int16)
    if cleared is None:
        removed = np.zeros(window.shape, bool)
        removed[y0 - top : y1 - top, x0 - left : x1 - left] = True
    else:
        removed = cleared[top : y1 + reach, left : x1 + reach]
    background = int(np.bincount(window.ravel(), minlength=256).argmax())
    distance = np.abs(window - background)
    inside = distance[y0 - top : y1 - top, x0 - left : x1 - left]
    ink = distance > max(_MIN_CONTRAST, int(inside.max()) // 2)
    ink &= ~_rules(ink, int(1.5 * size))
    # Visible ink touching removed ink is the rest of one stroke.
    visible = ink & ~removed
    part = _connected(visible, _grow(ink & removed))
    # A stroke running off the window is a signature, stamp or drawing, not a letter.
    rim = np.ones(part.shape, bool)
    rim[1:-1, 1:-1] = False
    part &= ~_connected(part, rim)
    return part, top, left, size


def _cut_sides(
    gray: np.ndarray, cleared: np.ndarray, rect: tuple[int, int, int, int]
) -> tuple[str, ...]:
    cut = _cut_ink(gray, cleared, rect)
    if cut is None:
        return ()
    x0, y0, x1, y1 = rect
    part, top, left, size = cut
    height, width = part.shape
    sides = []
    for name, region, across in (
        ("left", (slice(None), slice(0, x0 - left)), 0),
        ("right", (slice(None), slice(x1 - left, width)), 0),
        ("top", (slice(0, y0 - top), slice(None)), 1),
        ("bottom", (slice(y1 - top, height), slice(None)), 1),
    ):
        if _readable(part[region], across, size):
            sides.append(name)
    return tuple(sides)


def _readable(part: np.ndarray, across: int, size: int) -> bool:
    """Whether any one piece is larger than a scanner speck on the edge."""
    left_over = part.copy()
    while left_over.any():
        seed = np.zeros(part.shape, bool)
        seed[np.unravel_index(int(left_over.argmax()), part.shape)] = True
        piece = _connected(left_over, seed)
        if (
            int(piece.any(axis=across).sum()) >= max(2, round(0.04 * size))
            and int(piece.sum()) >= 0.005 * size**2
        ):
            return True
        left_over &= ~piece
    return False


def _connected(ink: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    """All ink reachable from the seeds through touching pixels."""
    part = ink & seeds
    while True:
        larger = ink & _grow(part)
        if (larger == part).all():
            return part
        part = larger


def _grow(mask: np.ndarray) -> np.ndarray:
    padded = np.pad(mask, 1)
    rows = padded[:-2] | padded[1:-1] | padded[2:]
    return rows[:, :-2] | rows[:, 1:-1] | rows[:, 2:]


def _rules(ink: np.ndarray, length: int) -> np.ndarray:
    """Underlines and table borders: straight runs longer than any letter."""
    return _long_runs(ink, length) | _long_runs(ink.T, length).T


def _long_runs(ink: np.ndarray, length: int) -> np.ndarray:
    height, width = ink.shape
    length = max(2, min(length, width))
    sums = np.cumsum(np.pad(ink, ((0, 0), (1, 0))), axis=1, dtype=np.int32)
    starts = sums[:, length:] - sums[:, :-length] == length
    marks = np.zeros((height, width + 1), np.int32)
    marks[:, : starts.shape[1]] += starts
    marks[:, length : length + starts.shape[1]] -= starts[:, : width + 1 - length]
    return np.cumsum(marks, axis=1)[:, :width] > 0
