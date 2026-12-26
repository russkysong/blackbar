"""Embedded raster images in office files: list, OCR, and pixel-redact.

Office files (.docx/.pptx/.xlsx) are zips; embedded images live under
word/media/, ppt/media/, xl/media/. Text inside those images (scanned
signature blocks, screenshots, pasted exhibits) is invisible to the
text-layer detectors and — because LibreOffice rasterizes images straight
into the PDF proof — would otherwise survive in the "redacted" output.

This module OCRs each raster image and, on export, paints solid black
rectangles over accepted regions in the image bytes, writing the image back
into the zip so the pixels are destroyed in both the censored file and the
proof. Image content is always boxed (pixels destroyed); in Label and
Replace styles the box carries the Label-style alias, never a stand-in.
"""

from __future__ import annotations

import io
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from posixpath import dirname, join as posix_join, normpath

# Raster formats tesseract/Pillow can read; vector (emf/wmf) is skipped.
_RASTER_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif")
_IMAGE_REL_SUFFIXES = ("/image",)
_CHART_REL_SUFFIXES = ("/chart",)


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def resolve_opc_target(rels_path: str, target: str) -> str:
    """Resolve a relationship Target against the part that owns the .rels file."""
    target = (target or "").replace("\\", "/").strip()
    if not target or "://" in target:
        return ""
    if target.startswith("/"):
        return target.lstrip("/")
    rels_path = rels_path.replace("\\", "/")
    base = dirname(rels_path)
    if base.endswith("/_rels") or base.endswith("_rels"):
        base = dirname(base)
    resolved = normpath(posix_join(base, target) if base else target)
    return resolved.lstrip("./")


def _is_visual_reltype(reltype: str) -> bool:
    lower = reltype.lower()
    return any(lower.endswith(suffix) for suffix in _IMAGE_REL_SUFFIXES + _CHART_REL_SUFFIXES)


def list_unrendered_visuals(path: str | Path) -> list[str]:
    """Embedded images/charts a text-only native proof cannot draw.

    Discovery is by OPC image/chart relationships, not ZIP folder names.
    HWPX packages list their pictures in the content.hpf manifest instead.
    """
    if Path(path).suffix.lower() == ".hwpx":
        from redactor.hwpx.document import list_visuals

        return list_visuals(path)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        zip_names = {name.replace("\\", "/") for name in names if not name.endswith("/")}
        found: set[str] = set()
        for name in names:
            rels_path = name.replace("\\", "/")
            if not rels_path.endswith(".rels"):
                continue
            try:
                root = ET.fromstring(z.read(name))
            except ET.ParseError:
                continue
            for el in root.iter():
                if _local_tag(el.tag) != "Relationship":
                    continue
                if (el.attrib.get("TargetMode") or "").lower() == "external":
                    continue
                if not _is_visual_reltype(el.attrib.get("Type") or ""):
                    continue
                resolved = resolve_opc_target(rels_path, el.attrib.get("Target") or "")
                if resolved in zip_names:
                    found.add(resolved)
    return sorted(found)


def is_raster_media(name: str) -> bool:
    return name.replace("\\", "/").lower().endswith(_RASTER_EXT)


def list_media(path: str | Path) -> list[str]:
    """Names of raster image parts inside the office zip, sorted."""
    return [name for name in list_unrendered_visuals(path) if is_raster_media(name)]


def read_media(path: str | Path, part: str) -> bytes:
    with zipfile.ZipFile(path) as z:
        return z.read(part)


@dataclass(frozen=True)
class ImageWord:
    """An OCR word from an embedded image; bbox in the image's pixel space."""

    part: str
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    confidence: float


def ocr_media(path: str | Path) -> list[ImageWord]:
    """OCR every embedded raster image. Returns words across all images, in
    (part, reading) order."""
    from redactor.ocr.engine import ocr_image

    out: list[ImageWord] = []
    parts = list_media(path)
    with zipfile.ZipFile(path) as z:
        for part in parts:
            data = z.read(part)
            with tempfile.NamedTemporaryFile(
                suffix=Path(part).suffix, delete=True
            ) as tmp:
                tmp.write(data)
                tmp.flush()
                try:
                    words = ocr_image(tmp.name)
                except Exception:
                    continue  # an unreadable image must not break detection
            for w in words:
                out.append(
                    ImageWord(part, w.text, *w.redact_rect, w.confidence)
                )
    return out


def media_size(path: str | Path, part: str) -> tuple[int, int]:
    """Pixel (width, height) of one embedded raster image."""
    from PIL import Image

    with Image.open(io.BytesIO(read_media(path, part))) as img:
        return img.size


def redact_media(
    src: str | Path,
    out: str | Path,
    boxes_by_part: dict[str, list[tuple[float, float, float, float]]],
    labels_by_part: dict[str, list[tuple[tuple[float, float, float, float], str]]] | None = None,
) -> int:
    """Copy src→out, painting black rectangles into the named image parts.

    `boxes_by_part` maps a media part name to pixel-space (x0,y0,x1,y1) rects.
    `labels_by_part` optionally adds white label text inside chosen rects
    (Label style), drawn after the pixels underneath are painted black.
    Untouched parts are written back byte-identical. Returns the number of
    images modified."""
    from PIL import Image, ImageDraw

    labels_by_part = labels_by_part or {}
    src, out = Path(src), Path(out)
    modified = 0
    with tempfile.NamedTemporaryFile(suffix=out.suffix, dir=out.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                rects = boxes_by_part.get(item.filename)
                if rects:
                    data = _paint_black(Image, ImageDraw, data, Path(item.filename).suffix, rects,
                                        labels_by_part.get(item.filename, []))
                    modified += 1
                zout.writestr(item, data)
        tmp.replace(out)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return modified


_MIN_LABEL_PX = 8


def _label_font(size: int):
    """The engine's CJK-capable font (Hangul + Latin), sized in pixels."""
    import fitz
    from PIL import ImageFont

    return ImageFont.truetype(io.BytesIO(fitz.Font("cjk").buffer), size)


def _draw_label(draw, rect, text: str, fill) -> bool:
    """Centre `text` inside rect at the largest size that fits; False if none does."""
    x0, y0, x1, y1 = rect
    width, height = x1 - x0, y1 - y0
    size = int(min(height * 0.7, 96))
    while size >= _MIN_LABEL_PX:
        font = _label_font(size)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        if right - left <= width - 2 and bottom - top <= height - 2:
            draw.text((x0 + (width - (right - left)) / 2 - left,
                       y0 + (height - (bottom - top)) / 2 - top), text, font=font, fill=fill)
            return True
        size -= 1
    return False


def _paint_black(Image, ImageDraw, data: bytes, suffix: str, rects, labels=()) -> bytes:
    img = Image.open(io.BytesIO(data))
    fmt = img.format  # preserve the original encoding
    work = img.convert("RGB") if img.mode not in ("RGB", "L") else img
    draw = ImageDraw.Draw(work)
    black, white = ((0, 0, 0), (255, 255, 255)) if work.mode == "RGB" else (0, 255)
    for x0, y0, x1, y1 in rects:
        draw.rectangle([x0, y0, x1, y1], fill=black)
    for rect, text in labels:
        _draw_label(draw, rect, text, white)
    buf = io.BytesIO()
    save_fmt = fmt or {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}.get(
        suffix.lower(), "PNG"
    )
    work.save(buf, format=save_fmt)
    return buf.getvalue()


def verify_whole_images(path: str | Path, parts: list[str], *, labeled: bool) -> list[str]:
    """Each wiped picture must equal a freshly drawn black frame (plus its
    label in Label style), within lossy-encoding noise. Nothing of the
    original picture may remain."""
    from PIL import Image, ImageChops, ImageDraw, ImageStat

    from redactor.models import REGION_LABELS

    leaks = []
    for part in parts:
        with Image.open(io.BytesIO(read_media(path, part))) as img:
            actual = img.convert("L")
        expected = Image.new("L", actual.size, 0)
        if labeled:
            _draw_label(ImageDraw.Draw(expected), (0, 0, *actual.size), REGION_LABELS["image"], 255)
        diff = ImageStat.Stat(ImageChops.difference(actual, expected)).mean[0]
        if diff > 6:
            leaks.append(f"whole-image redaction: {part} still differs from a blank frame")
    return leaks
