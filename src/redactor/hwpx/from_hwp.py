"""Convert binary Hangul .hwp (HWP5) to .hwpx with hwpforge, no LibreOffice.

hwpforge (MIT OR Apache-2.0, Rust with Python bindings) is optional: install
the ``hwp`` extra. Its report lists what the conversion could not carry. Any
warning outside a short list of formatting-only codes refuses the upload, so
a picture or control the conversion dropped can never vanish unnoticed from
review, redaction and the proof. Blackbar lays HWPX out itself, so the
line-break cache and font classification codes do not matter.
"""

from __future__ import annotations

import importlib.util

# Formatting metadata only; the text, tables and pictures are unaffected.
_BENIGN_CODES = frozenset({"PROJECTION_FALLBACK", "LAYOUT_CACHE_DROPPED"})


class HwpConversionError(RuntimeError):
    """The .hwp could not be converted without losing content."""


def hwp_converter_available() -> bool:
    return importlib.util.find_spec("hwpforge") is not None


def convert_hwp_to_hwpx(content: bytes) -> bytes:
    import hwpforge

    try:
        result = hwpforge.convert_hwp5(content, carry_layout_cache=False)
        data = result.document.to_bytes()
    except BaseException as exc:  # pyo3 panics derive from BaseException
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        raise HwpConversionError(f"could not read this .hwp file ({type(exc).__name__})") from exc
    data = getattr(data, "value", data)
    report = result.report or {}
    lost = [w for w in report.get("warnings", []) if w.get("code") not in _BENIGN_CODES]
    if lost:
        kinds = sorted({w.get("code", "UNKNOWN") for w in lost})
        raise HwpConversionError(
            f"converting this .hwp would drop {len(lost)} item(s) ({', '.join(kinds)}), "
            "such as pictures in a format the converter cannot read"
        )
    if not isinstance(data, (bytes, bytearray)) or not data.startswith(b"PK"):
        raise HwpConversionError("the .hwp converter returned no HWPX package")
    return bytes(data)
