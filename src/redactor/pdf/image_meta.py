"""Strip EXIF, XMP and other metadata from rasters and PDF image streams."""

from __future__ import annotations

import io

import fitz
from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

# JPEG COM and APPn other than APP0 (JFIF) and APP2 (ICC profile).
_JPEG_DROP_MARKERS = frozenset((*range(0xE1, 0xF0), 0xFE)) - {0xE2}
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_DROP_CHUNKS = frozenset({b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME"})
_METADATA_BLOB_MARKERS = (
    b"Exif",
    b"http://ns.adobe.com/xap/",
    b"http://ns.adobe.com/exif/",
    b"Photoshop 3.0",
)


def _jpeg_segments(data: bytes) -> list[tuple[int, int, int]] | None:
    """Return (marker, start, end) for each segment before SOS, or None if invalid.

    `start` points at the 0xFF that begins the segment; `end` is exclusive.
    The SOS segment, when present, runs through the end of `data`.
    """
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    segments: list[tuple[int, int, int]] = []
    i = 2
    n = len(data)
    while i < n:
        if data[i] != 0xFF:
            return None
        j = i
        while j < n and data[j] == 0xFF:
            j += 1
        if j >= n:
            return None
        marker = data[j]
        if marker == 0xD9:  # EOI
            segments.append((marker, i, j + 1))
            return segments
        if marker == 0xD8 or marker == 0x01 or 0xD0 <= marker <= 0xD7:
            segments.append((marker, i, j + 1))
            i = j + 1
            continue
        if j + 2 >= n:
            return None
        length = int.from_bytes(data[j + 1 : j + 3], "big")
        if length < 2:
            return None
        end = j + 1 + length
        if end > n:
            return None
        if marker == 0xDA:  # SOS: length covers the header only; scan follows
            segments.append((marker, i, n))
            return segments
        segments.append((marker, i, end))
        i = end
    return segments


def strip_jpeg_metadata(data: bytes) -> bytes:
    """Remove EXIF, XMP, IPTC and COM segments from a JPEG bitstream."""
    segments = _jpeg_segments(data)
    if segments is None:
        return data
    out = bytearray(data[:2])
    changed = False
    for marker, start, end in segments:
        if marker in _JPEG_DROP_MARKERS:
            changed = True
            continue
        out.extend(data[start:end])
    return bytes(out) if changed else data


def jpeg_has_app1(data: bytes) -> bool:
    segments = _jpeg_segments(data)
    if segments is None:
        return data.startswith(b"\xff\xd8") and b"\xff\xe1" in data
    return any(marker == 0xE1 for marker, _, _ in segments)


def strip_png_metadata(data: bytes) -> bytes:
    """Remove eXIf and textual/time chunks from a PNG file."""
    if not data.startswith(_PNG_SIGNATURE):
        return data
    out = bytearray(_PNG_SIGNATURE)
    i = 8
    n = len(data)
    changed = False
    while i + 12 <= n:
        length = int.from_bytes(data[i : i + 4], "big")
        typ = data[i + 4 : i + 8]
        end = i + 12 + length
        if end > n:
            return data
        if typ in _PNG_DROP_CHUNKS:
            changed = True
        else:
            out.extend(data[i:end])
        i = end
        if typ == b"IEND":
            break
    return bytes(out) if changed else data


def stream_carries_image_metadata(*payloads: bytes) -> bool:
    """True if any payload is a JPEG with APP1 or contains EXIF/XMP/IPTC markers."""
    for data in payloads:
        if not data:
            continue
        if any(marker in data for marker in _METADATA_BLOB_MARKERS):
            return True
        if jpeg_has_app1(data):
            return True
    return False


def strip_raster_bytes(content: bytes, ext: str) -> tuple[bytes, str]:
    """Apply EXIF orientation and return a metadata-free raster plus a file ext.

    JPEGs stay JPEG (high quality, no APP1). Other formats are written as PNG
    so TIFF/WebP/GIF metadata cannot ride along.
    """
    ext = ext.lower().lstrip(".")
    with Image.open(io.BytesIO(content)) as src:
        src = ImageOps.exif_transpose(src) or src
        src.load()
        image = src.copy()
    if ext in {"jpg", "jpeg"}:
        if image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=95, subsampling=0, optimize=True)
        return strip_jpeg_metadata(buf.getvalue()), "jpg"
    if image.mode == "CMYK":
        image = image.convert("RGB")
    buf = io.BytesIO()
    image.save(buf, format="PNG", pnginfo=PngInfo(), optimize=True)
    return buf.getvalue(), "png"


def _stream_pair(doc: fitz.Document, xref: int) -> tuple[bytes, bytes] | None:
    """Return (raw, decoded) stream bytes, or None if this xref is not a stream."""
    try:
        if not doc.xref_is_stream(xref):
            return None
        raw = doc.xref_stream_raw(xref)
        try:
            decoded = doc.xref_stream(xref)
        except Exception:
            decoded = b""
        return raw or b"", decoded or b""
    except Exception:
        return None


def _jpeg_payload(raw: bytes, decoded: bytes) -> tuple[bytes, bool] | None:
    """Return (jpeg_bytes, stored_as_raw_jpeg) when a stream holds a JPEG file."""
    if raw.startswith(b"\xff\xd8"):
        return raw, True
    if decoded.startswith(b"\xff\xd8"):
        return decoded, False
    return None


def strip_document_image_metadata(doc: fitz.Document) -> None:
    """Drop image XObject /Metadata and EXIF/XMP/IPTC inside image streams."""
    for xref in range(1, doc.xref_length()):
        try:
            if doc.xref_get_key(xref, "Subtype")[1] == "/Image":
                kind, _ = doc.xref_get_key(xref, "Metadata")
                if kind != "null":
                    doc.xref_set_key(xref, "Metadata", "null")
        except Exception:
            pass
        pair = _stream_pair(doc, xref)
        if pair is None:
            continue
        raw, decoded = pair
        jpeg = _jpeg_payload(raw, decoded)
        if jpeg is not None:
            source, stored_as_raw_jpeg = jpeg
            cleaned = strip_jpeg_metadata(source)
            if cleaned != source:
                # Keep /DCTDecode: compress=True would flate-wrap the JPEG
                # and break the image. compress=False clears the filter, so
                # restore /DCTDecode for a raw JPEG bitstream.
                doc.update_stream(xref, cleaned, new=True, compress=False)
                if stored_as_raw_jpeg:
                    doc.xref_set_key(xref, "Filter", "/DCTDecode")
            continue
        if decoded.startswith(_PNG_SIGNATURE) or raw.startswith(_PNG_SIGNATURE):
            source = decoded if decoded.startswith(_PNG_SIGNATURE) else raw
            cleaned = strip_png_metadata(source)
            if cleaned != source:
                doc.update_stream(xref, cleaned)
