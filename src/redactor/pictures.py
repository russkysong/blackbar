"""Re-read the pictures of a finished export for accepted text.

Detection reads a picture once, in one guessed language, and compares exact text.
One misread digit then left an accepted phone number visible in an export reported
as verified. This reads what is left in several ways and allows one wrong letter.
"""

from __future__ import annotations

import hashlib
import io
import re
import subprocess
import tempfile
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

from redactor.config import get_settings
from redactor.detection.broken import is_cjk, letters_of

_BORDER = 40  # tesseract misses text that touches the edge
_SCRIPTS = (
    (re.compile(r"[\uac00-\ud7a3]"), ("kor+eng", "kor")),
    (re.compile(r"[\u3040-\u30ff]"), ("jpn",)),
    (re.compile(r"[\u4e00-\u9fff]"), ("jpn", "chi_sim", "chi_tra")),
    (re.compile(r"[\u0400-\u04ff]"), ("rus",)),
)


@dataclass
class Picture:
    name: str  # shown to the reviewer: "picture on page 2"
    data: bytes
    page_sized: bool = False
    # Accepted text a reviewer knowingly left in this picture, and how often.
    kept: Counter[str] = field(default_factory=Counter)
    boxes: list = field(default_factory=list)
    part: str | None = None


def can_read_pictures() -> bool:
    from redactor.ocr.engine import tesseract_available

    return get_settings().ocr_enabled and tesseract_available()


def _languages(surfaces: Iterable[str]) -> list[str]:
    from redactor.ocr.engine import _tesseract_languages

    text = " ".join(surfaces)
    wanted = dict.fromkeys(lang for script, langs in _SCRIPTS if script.search(text) for lang in langs)
    installed = _tesseract_languages()
    return [lang for lang in (*wanted, "eng") if set(lang.split("+")) <= installed]


def _readings(data: bytes, languages: list[str], page_sized: bool) -> tuple[list[str], float | None]:
    """Text of each reading, and the best median confidence (None: nothing found)."""
    from PIL import Image, ImageOps

    from redactor.ocr.engine import OcrError, _parse_tsv

    settings = get_settings()
    texts: list[str] = []
    best: float | None = None
    with tempfile.TemporaryDirectory(prefix="blackbar_picture_") as tmp:
        path = Path(tmp) / "picture.png"
        with Image.open(io.BytesIO(data)) as image:
            rgba = image.convert("RGBA")
        page = Image.new("RGBA", rgba.size, "white")
        page.alpha_composite(rgba)
        ImageOps.expand(page.convert("L"), _BORDER, 255).save(path)
        for lang in languages:
            for psm in ("3",) if page_sized else ("6", "11"):
                try:
                    result = subprocess.run(
                        [settings.tesseract_bin, str(path), "stdout", "-l", lang, "--psm", psm, "tsv"],
                        capture_output=True, text=True, timeout=settings.ocr_timeout_seconds)
                except subprocess.TimeoutExpired as exc:
                    raise OcrError("tesseract timed out reading a picture") from exc
                if result.returncode != 0:
                    raise OcrError("tesseract could not read a picture")
                words = _parse_tsv(result.stdout, 1.0)
                lines: dict[tuple[int, int], list[str]] = {}
                for word in words:
                    lines.setdefault((word.block, word.line), []).append(word.text)
                texts.append("\n".join(" ".join(line) for line in lines.values()))
                spelled = [w.confidence for w in words if sum(map(str.isalnum, w.text)) >= 2]
                if spelled:
                    best = max(best or 0.0, median(spelled))
    return texts, best


def copies_shown(reading: str, surface: str, *, allow_misread: bool = True) -> int:
    """How often a reader would make out ``surface`` in OCR text."""
    from redactor.survivors import lookalikes, readable_occurrences

    wanted, _ = letters_of(surface)
    count = len(readable_occurrences(reading, surface))
    distinctive = len(wanted) >= (3 if any(map(is_cjk, wanted)) else 6 if wanted.isdigit() else 5)
    if distinctive:
        # An icon or a line read as a digit must not hide the number behind it.
        count = max(count, letters_of(reading)[0].count(wanted))
        if allow_misread:
            count = max(count, len(lookalikes(reading, surface)))
    return count


def check_pictures(pictures: list[Picture], surfaces: Iterable[str]) -> list[tuple[Picture, str]]:
    """Pictures that still show accepted text or cannot be read, with the reason."""
    surfaces = list(dict.fromkeys(s for s in surfaces if s.strip()))
    if not pictures or not surfaces:
        return []
    languages = _languages(surfaces)
    distinct = {hashlib.sha256(p.data).digest(): p for p in pictures}

    def read(picture: Picture):
        try:
            return _readings(picture.data, languages, picture.page_sized)
        except Exception:  # an unreadable picture is the reviewer's decision, not a crash
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        readings = dict(zip(distinct, pool.map(read, distinct.values())))
    found = []
    for picture in pictures:
        result = readings[hashlib.sha256(picture.data).digest()]
        if result is None:
            found.append((picture, "could not be read"))
            continue
        texts, confidence = result
        shown = [s for s in surfaces
                 if any(copies_shown(t, s, allow_misread=not picture.page_sized) > picture.kept[s]
                        for t in texts)]
        found.extend((picture, repr(s)) for s in shown)
        if (not shown and not picture.page_sized and confidence is not None
                and confidence < get_settings().ocr_min_median_confidence):
            found.append((picture, "holds text that could not be read reliably"))
    return found


def pdf_pictures(pdf: str | Path, skip_pages: set[int], kept: dict[int, Counter[str]],
                 decided: list) -> list[Picture]:
    """Pictures left on the text pages of a PDF; ``decided`` boxes were kept on purpose."""
    import fitz

    out: list[Picture] = []
    with fitz.open(pdf) as doc:
        for page in doc:
            if page.number in skip_pages:
                continue
            for info in page.get_image_info(xrefs=True):
                rect = (fitz.Rect(info["bbox"]) * page.rotation_matrix) & page.rect
                if rect.is_empty or rect.width < 12 or rect.height < 6:
                    continue
                if any(b.page == page.number and abs(b.x0 - rect.x0) < 1 and abs(b.y0 - rect.y0) < 1
                       and abs(b.x1 - rect.x1) < 1 and abs(b.y1 - rect.y1) < 1 for b in decided):
                    continue
                # The stored image, not the page: hidden or cropped pixels can be extracted too.
                if info["xref"]:
                    pixels = fitz.Pixmap(doc, info["xref"])
                    if pixels.colorspace is None or pixels.colorspace.n > 3:
                        pixels = fitz.Pixmap(fitz.csRGB, pixels) if pixels.colorspace else pixels
                else:
                    pixels = page.get_pixmap(clip=rect, dpi=300)
                from redactor.models import RedactionBox

                out.append(Picture(
                    name=f"picture on page {page.number + 1}", data=pixels.tobytes("png"),
                    page_sized=rect.get_area() > .5 * page.rect.get_area(),
                    kept=kept.get(page.number, Counter()),
                    boxes=[RedactionBox(page=page.number, x0=rect.x0, y0=rect.y0, x1=rect.x1, y1=rect.y1)]))
    return out


def picture_proposals(found: list[tuple[Picture, str]]) -> list:
    """One open whole-picture change per picture that needs a decision."""
    import uuid

    from redactor.models import Proposal

    unique = {(p.part, *(b.model_dump_json() for b in p.boxes)): p for p, _ in found}
    return [Proposal(id=uuid.uuid4().hex[:10], span=None, boxes=p.boxes, scope="image", part=p.part)
            for p in unique.values()]
