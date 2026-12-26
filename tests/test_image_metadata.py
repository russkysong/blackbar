"""Image EXIF/XMP must not survive import or PDF export."""

from __future__ import annotations

import io
import struct

import fitz
from PIL import Image

import redactor.service as service
from redactor.models import Proposal, ProposalStatus, RedactionBox
from redactor.pdf.image_meta import (
    jpeg_has_app1,
    stream_carries_image_metadata,
    strip_jpeg_metadata,
    strip_raster_bytes,
)
from redactor.session.store import SessionStore

ARTIST = "Synthetic Artist"
MAKE = "BlackBarTestMake"
SECRET_TEXT = "AstraReviewSecret8472"


def _ifd_entry(tag: int, typ: int, count: int, value: int) -> bytes:
    return struct.pack("<HHII", tag, typ, count, value)


def _exif_app1() -> bytes:
    """Minimal little-endian TIFF EXIF with Artist, Make and a GPS IFD."""
    artist = ARTIST.encode("ascii") + b"\x00"
    make = MAKE.encode("ascii") + b"\x00"
    ifd0 = 8
    n0 = 3
    data_start = ifd0 + 2 + n0 * 12 + 4
    make_off = data_start
    artist_off = make_off + len(make)
    gps_off = artist_off + len(artist)
    gps_n = 2
    gps_data = gps_off + 2 + gps_n * 12 + 4
    buf = bytearray(b"II" + struct.pack("<HI", 42, ifd0))
    buf += struct.pack("<H", n0)
    buf += _ifd_entry(0x010F, 2, len(make), make_off)
    buf += _ifd_entry(0x013B, 2, len(artist), artist_off)
    buf += _ifd_entry(0x8825, 4, 1, gps_off)
    buf += b"\x00\x00\x00\x00"
    buf += make
    buf += artist
    buf += struct.pack("<H", gps_n)
    buf += _ifd_entry(0x0001, 2, 2, int.from_bytes(b"N\x00\x00\x00", "little"))
    buf += _ifd_entry(0x0002, 5, 3, gps_data)
    buf += b"\x00\x00\x00\x00"
    buf += struct.pack("<IIIIII", 37, 1, 34, 1, 0, 1)
    payload = b"Exif\x00\x00" + bytes(buf)
    return b"\xff\xe1" + struct.pack(">H", 2 + len(payload)) + payload


def _synthetic_jpeg_with_exif() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (160, 100), (200, 210, 220)).save(buf, format="JPEG", quality=90)
    jpeg = buf.getvalue()
    assert jpeg[:2] == b"\xff\xd8"
    out = b"\xff\xd8" + _exif_app1() + jpeg[2:]
    assert jpeg_has_app1(out)
    assert ARTIST.encode() in out
    assert MAKE.encode() in out
    return out


def _assert_no_image_exif(doc: fitz.Document) -> None:
    payloads: list[bytes] = []
    for xref in range(1, doc.xref_length()):
        if not doc.xref_is_stream(xref):
            continue
        payloads.append(doc.xref_stream(xref))
        payloads.append(doc.xref_stream_raw(xref))
    blob = b"".join(payloads)
    assert ARTIST.encode() not in blob
    assert MAKE.encode() not in blob
    assert not stream_carries_image_metadata(*payloads)
    for data in payloads:
        if data and data[:2] == b"\xff\xd8":
            assert not jpeg_has_app1(data)


def test_strip_jpeg_metadata_drops_app1():
    jpeg = _synthetic_jpeg_with_exif()
    clean = strip_jpeg_metadata(jpeg)
    assert not jpeg_has_app1(clean)
    assert ARTIST.encode() not in clean
    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == (160, 100)


def test_strip_raster_bytes_drops_exif_and_keeps_pixels():
    jpeg = _synthetic_jpeg_with_exif()
    clean, ext = strip_raster_bytes(jpeg, "jpg")
    assert ext == "jpg"
    assert not jpeg_has_app1(clean)
    assert ARTIST.encode() not in clean
    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == (160, 100)
        assert img.getexif() is None or not dict(img.getexif())


def test_jpeg_import_export_strips_exif(tmp_path):
    jpeg = _synthetic_jpeg_with_exif()
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("photo.jpg", jpeg)
    with fitz.open(store.original_pdf(doc_id)) as original:
        assert original.page_count == 1
        assert original[0].get_images()
        _assert_no_image_exif(original)
    state = store.load(doc_id)
    # A tiny corner box lets export run without rewriting the whole frame as
    # the only gate; the wrapped original is already clean, and so is the
    # export.
    state.proposals.append(
        Proposal(
            id="corner",
            boxes=[RedactionBox(page=0, x0=0, y0=0, x1=2, y1=2)],
            status=ProposalStatus.ACCEPTED,
        )
    )
    store.save(doc_id, state)
    out, _, result = service.export_document(
        store, doc_id, mode="box", acknowledge_scanned=True
    )
    assert result.safe
    with fitz.open(out) as exported:
        assert exported[0].get_images()
        _assert_no_image_exif(exported)


def test_export_strips_exif_from_embedded_jpeg(tmp_path):
    jpeg = _synthetic_jpeg_with_exif()
    source = tmp_path / "with-photo.pdf"
    with fitz.open() as doc:
        page = doc.new_page(width=400, height=500)
        page.insert_text((72, 80), f"Confidential contract for {SECRET_TEXT}.")
        page.insert_image(fitz.Rect(40, 200, 360, 460), stream=jpeg)
        doc.save(source)
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(source.name, source.read_bytes())
    with fitz.open(store.original_pdf(doc_id)) as original:
        payloads = []
        for xref in range(1, original.xref_length()):
            if original.xref_is_stream(xref):
                payloads.append(original.xref_stream(xref))
                payloads.append(original.xref_stream_raw(xref))
        assert stream_carries_image_metadata(*payloads)
    service.redact_text_everywhere(store, doc_id, SECRET_TEXT)
    out, _, result = service.export_document(store, doc_id, mode="box")
    assert result.safe
    with fitz.open(out) as exported:
        assert exported[0].get_images()
        _assert_no_image_exif(exported)
        assert SECRET_TEXT not in "".join(page.get_text() for page in exported)
