"""Blackbar's own folder of installed parts, and which of them are turned on.

Layout: ``<folder>/<part>/part.json`` marks a finished install; importable
packages sit in ``<part>/site``. ``<folder>/settings.json`` lists the parts the
user turned on. Nothing outside this folder is written.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import sys
import threading
from pathlib import Path

from redactor.parts.catalogue import PARTS, python_tag

SWITCHABLE = frozenset({"presidio", "gliner", "paddleocr", "libreoffice", "dxpdf"})
_LOCK = threading.RLock()


def folder() -> Path:
    configured = os.environ.get("REDACTOR_PARTS_DIR", "").strip()
    if configured:
        return Path(configured).expanduser().absolute()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Blackbar" / "parts"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Blackbar" / "parts"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "blackbar" / "parts"


def installed(name: str) -> Path | None:
    """The part's folder when Blackbar installed it for this Python, else None."""
    home = folder() / name
    try:
        tag = json.loads((home / "part.json").read_text(encoding="utf-8"))["tag"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return home if tag == python_tag() or str(tag).startswith("any-") else None


def tesseract_command() -> Path | None:
    home = installed("tesseract")
    return home / "tesseract" if home else None


def soffice_command() -> Path | None:
    home = installed("libreoffice")
    return home / "LibreOffice.app" / "Contents" / "MacOS" / "soffice" if home else None


def turned_on() -> set[str]:
    try:
        names = json.loads((folder() / "settings.json").read_text(encoding="utf-8"))["on"]
        return {name for name in names if name in SWITCHABLE}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def switch(name: str, on: bool) -> None:
    if name not in SWITCHABLE:
        raise ValueError(f"{name} has no switch")
    with _LOCK:
        names = turned_on() | {name} if on else turned_on() - {name}
        folder().mkdir(parents=True, exist_ok=True)
        target = folder() / "settings.json"
        draft = target.with_suffix(".tmp")
        draft.write_text(json.dumps({"on": sorted(names)}) + "\n", encoding="utf-8")
        os.replace(draft, target)
    refresh()


def activate() -> None:
    """Let this process, and the helpers it starts, import the installed parts.

    Appended after everything else, so a part never replaces a package Blackbar
    already uses.
    """
    sys.path.extend(site for site in site_folders() if site not in sys.path)
    for name in PARTS:
        if home := installed(name):
            os.environ.update(environment(name, home))


def environment(name: str, home: Path) -> dict[str, str]:
    """Where a part's libraries must look for the model files that came with it."""
    if name == "gliner":
        return {"HF_HUB_CACHE": str(home / "hf")}
    if name == "paddleocr":
        return {"PADDLE_PDX_CACHE_HOME": str(home / "models")}
    return {}


def site_folders() -> list[str]:
    """Import folders of the installed parts, for a helper process to append."""
    return [str(home / "site") for name in PARTS if (home := installed(name)) and (home / "site").is_dir()]


def setting_changes(chosen: set[str]) -> dict:
    """Settings the installed parts supply, except any the operator set (``chosen``)."""
    changes: dict = {}
    on = turned_on()
    if "presidio" in on:
        changes["presidio_enabled"] = True
    if "gliner" in on:
        changes["gliner_enabled"] = True
    if "paddleocr" in on:
        changes["ocr_backend"] = "paddle"
    if on & {"libreoffice", "dxpdf"}:
        changes["proof_app_converters"] = True
    command = tesseract_command()
    if command and shutil.which("tesseract") is None:
        changes["tesseract_bin"] = str(command)
    return {key: value for key, value in changes.items() if key not in chosen}


def recheck() -> None:
    """Look again for parts that were added or removed outside Blackbar."""
    from redactor.ocr import engine, paddle
    from redactor.office import convert

    importlib.invalidate_caches()
    _forget(
        engine.tesseract_available, engine._tesseract_languages, paddle.paddle_available, convert.soffice_status
    )


def refresh() -> None:
    """Start using what was just installed or switched, without a restart."""
    from redactor import config, service

    activate()
    _forget(config.get_settings, service._cached_engine)
    recheck()


def _forget(*remembered) -> None:
    for function in remembered:
        # Tests replace some of these with plain functions.
        clear = getattr(function, "cache_clear", None)
        if clear:
            clear()
