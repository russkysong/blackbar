"""The eight optional parts, and the pinned files each one is made of.

``pins.json`` fixes each part's address, version and checksum. A computer without
pins for a part gets a link to the maker's own page instead of a button that
was never tried there.
"""

from __future__ import annotations

import json
import platform
import sys
import sysconfig
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Literal

Kind = Literal["wheel", "sdist", "conda", "unpacker", "file", "dmg"]


@dataclass(frozen=True)
class Pin:
    kind: Kind
    url: str
    sha256: str
    size: int
    to: str | None = None


@dataclass(frozen=True)
class Part:
    name: str
    title: str
    line: str
    link: str
    official_download: str


PARTS: dict[str, Part] = {
    part.name: part
    for part in (
        Part(
            "tesseract", "Tesseract", "Reads text in scanned pages and photos.",
            "https://tesseract-ocr.github.io/",
            "https://tesseract-ocr.github.io/tessdoc/Installation.html",
        ),
        Part(
            "libreoffice", "LibreOffice",
            "Opens older Word files (.doc); draws slides and sheets as Office shows them.",
            "https://www.libreoffice.org/",
            "https://www.libreoffice.org/download/download-libreoffice/",
        ),
        Part(
            "hwpforge", "HwpForge", "Opens Hangul (.hwp) files.",
            "https://ai-scream.ai/HwpForge/", "https://pypi.org/project/hwpforge/",
        ),
        Part(
            "multilingual", "spaCy multi-language model",
            "Finds names in languages other than English and Korean.",
            "https://spacy.io/models/xx", "https://spacy.io/models/xx",
        ),
        Part(
            "presidio", "Presidio", "Finds more kinds of personal details, for “Find more”.",
            "https://github.com/microsoft/presidio", "https://microsoft.github.io/presidio/installation/",
        ),
        Part(
            "gliner", "GLiNER", "Finds more names with a language model, for “Find more”.",
            "https://github.com/urchade/GLiNER", "https://github.com/urchade/GLiNER#installation",
        ),
        Part(
            "dxpdf", "dxpdf", "Draws Word files as pages, the way Word lays them out.",
            "https://pypi.org/project/dxpdf/", "https://pypi.org/project/dxpdf/",
        ),
        Part(
            "paddleocr", "PaddleOCR", "A second reader for scanned pages. Experimental.",
            "https://www.paddleocr.com/", "https://www.paddleocr.ai/latest/en/version3.x/installation.html",
        ),
    )
}


def python_tag() -> str:
    """Which computer and Python a downloaded part fits, e.g. ``cp313-darwin-arm64``."""
    flavour = "t" if sysconfig.get_config_var("Py_GIL_DISABLED") else ""
    return f"cp{sys.version_info[0]}{sys.version_info[1]}{flavour}-{sys.platform}-{platform.machine().lower()}"


def _any_python_tag() -> str:
    return f"any-{sys.platform}-{platform.machine().lower()}"


@lru_cache(maxsize=1)
def _all_pins() -> dict:
    return json.loads(files(__package__).joinpath("pins.json").read_text(encoding="utf-8"))


def pins_for(name: str) -> tuple[str, list[Pin]] | None:
    """(tag, files) to install ``name`` here, or None when nothing is pinned for this computer."""
    by_tag = _all_pins().get(name, {})
    for tag in (python_tag(), _any_python_tag()):
        if tag in by_tag:
            pins = [Pin(**pin) for pin in by_tag[tag]]
            return (tag, pins) if all(_fits(pin) for pin in pins) else None
    return None


def _fits(pin: Pin) -> bool:
    """A wheel can need a newer macOS than this one."""
    if pin.kind not in ("wheel", "unpacker"):
        return True
    from packaging.utils import parse_wheel_filename

    return bool(parse_wheel_filename(pin.url.rsplit("/", 1)[1])[3] & _supported_tags())


@lru_cache(maxsize=1)
def _supported_tags() -> frozenset:
    from packaging.tags import sys_tags

    return frozenset(sys_tags())
