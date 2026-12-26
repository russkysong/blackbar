"""What the optional-parts list shows: is each part here, is it on, what can be done."""

from __future__ import annotations

import sys
from importlib.util import find_spec
from typing import Literal

from pydantic import BaseModel

from redactor.config import get_settings
from redactor.parts import store
from redactor.parts.catalogue import PARTS, Part, pins_for
from redactor.parts.installer import Installer

State = Literal["installed", "off", "missing", "downloading", "installing"]

_CRASH_WINDOWS = (
    "Installed, but off: on this Mac it can make macOS show “quit unexpectedly” windows. "
    "Blackbar carries on when that happens."
)


class PartStatus(BaseModel):
    name: str
    title: str
    line: str
    link: str
    state: State
    # Bytes to download here; None means only the maker's own page can help.
    size: int | None = None
    done: int = 0
    official_download: str
    note: str = ""
    error: str = ""
    can_turn_on: bool = False
    can_turn_off: bool = False


def _found(name: str) -> bool:
    if name == "tesseract":
        from redactor.ocr.engine import tesseract_available

        return tesseract_available()
    if name == "libreoffice":
        from redactor.office.convert import _soffice_binary_present

        return _soffice_binary_present()
    if name == "multilingual":
        import spacy.util

        return spacy.util.is_package(get_settings().multilingual_model)
    if name == "paddleocr":
        from redactor.ocr.paddle import paddle_available

        return paddle_available()
    return find_spec({"presidio": "presidio_analyzer"}.get(name, name)) is not None


def _off_note(name: str) -> str:
    """Why an installed part is not being used; empty when it is."""
    from redactor.office import convert

    settings = get_settings()
    if name == "libreoffice" and convert.soffice_held_by_crash_guard():
        return _CRASH_WINDOWS
    if name == "dxpdf" and not convert._app_converter_allowed(sys.executable):
        return _CRASH_WINDOWS
    if name == "presidio" and not settings.presidio_enabled:
        return "Installed, but off."
    if name == "gliner" and not settings.gliner_enabled:
        return "Installed, but off."
    if name == "paddleocr" and settings.ocr_backend != "paddle":
        if not _found("tesseract"):
            return "Installed, but off. It also needs Tesseract, to tell which language a page is in."
        return "Installed, but off: Tesseract reads your scans. Turn on to use PaddleOCR instead."
    return ""


def part_status(part: Part, installer: Installer | None = None) -> PartStatus:
    pins = pins_for(part.name)
    status = PartStatus(
        name=part.name, title=part.title, line=part.line, link=part.link,
        official_download=part.official_download, state="missing",
        size=sum(pin.size for pin in pins[1]) if pins else None,
    )
    job = installer.job(part.name) if installer else None
    if job and job.active:
        status.state = "installing" if job.state == "installing" else "downloading"
        status.done = job.done
        return status
    if not _found(part.name):
        if job and job.state == "failed":
            status.error = job.message
        return status
    status.note = _off_note(part.name)
    status.state = "off" if status.note else "installed"
    status.can_turn_on = bool(status.note) and not (part.name == "paddleocr" and not _found("tesseract"))
    status.can_turn_off = not status.note and part.name in store.turned_on()
    return status


def all_parts(installer: Installer | None = None) -> list[PartStatus]:
    return [part_status(part, installer) for part in PARTS.values()]
