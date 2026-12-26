"""Unpack downloaded files into a part that is not in use yet. Runs no install scripts."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

_LAYOUT = {"wheel": "site", "sdist": "site", "conda": "."}


def unpack(kind: str, archive: Path, part: Path, tools: Path) -> None:
    if kind == "dmg":
        _copy_app(archive, part)
        return
    if kind == "unpacker":
        _unpack_wheel(archive, tools)
        return
    target = part / _LAYOUT[kind]
    target.mkdir(parents=True, exist_ok=True)
    if kind == "wheel":
        _unpack_wheel(archive, target)
    elif kind == "sdist":
        _unpack_sdist(archive, target)
    else:
        _unpack_conda(archive, target, tools)


def _unpack_wheel(archive: Path, target: Path) -> None:
    with zipfile.ZipFile(archive) as wheel:
        for member in wheel.infolist():
            path = PurePosixPath(member.filename)
            if path.is_absolute() or ".." in path.parts or "\\" in member.filename:
                raise ValueError(f"unsafe path in {archive.name}")
            parts = path.parts
            if parts and parts[0].endswith(".data"):
                # Command-line scripts and headers are of no use to Blackbar.
                if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
                    continue
                parts = parts[2:]
            if member.is_dir() or not parts:
                continue
            out = target.joinpath(*parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with wheel.open(member) as source, out.open("wb") as copy:
                shutil.copyfileobj(source, copy, 1024 * 1024)
            if (member.external_attr >> 16) & 0o111:
                out.chmod(0o755)


def _unpack_sdist(archive: Path, target: Path) -> None:
    with tarfile.open(archive) as source:
        members = []
        for member in source.getmembers():
            _, _, inner = member.name.partition("/")
            if inner:
                member.name = inner
                members.append(member)
        source.extractall(target, members=members, filter="data")


_CONDA_WORKER = """
import sys, tarfile, zipfile
sys.path.insert(0, sys.argv[1])
import zstandard
with zipfile.ZipFile(sys.argv[2]) as package:
    name = next(n for n in package.namelist() if n.startswith("pkg-") and n.endswith(".tar.zst"))
    with package.open(name) as packed, zstandard.ZstdDecompressor().stream_reader(packed) as plain:
        with tarfile.open(fileobj=plain, mode="r|") as archive:
            archive.extractall(sys.argv[3], filter="data")
"""


def _unpack_conda(archive: Path, target: Path, tools: Path) -> None:
    # A helper process, so the unpacking library is gone again once it exits.
    subprocess.run(
        [sys.executable, "-I", "-c", _CONDA_WORKER, str(tools), str(archive), str(target)],
        check=True, capture_output=True, timeout=600,
    )


def _copy_app(image: Path, part: Path) -> None:
    mount = image.parent / "mounted"
    mount.mkdir()
    subprocess.run(
        ["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen",
         "-mountpoint", str(mount), str(image)],
        check=True, capture_output=True, timeout=600, stdin=subprocess.DEVNULL,
    )
    try:
        app = next(mount.glob("*.app"))
        part.mkdir(parents=True, exist_ok=True)
        subprocess.run(["/usr/bin/ditto", str(app), str(part / app.name)],
                       check=True, capture_output=True, timeout=1800)
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", str(mount), "-force"],
                       capture_output=True, timeout=120)


def write_tesseract_command(part: Path) -> None:
    """The packaged program looks for its language files only where this points it."""
    command = part / "tesseract"
    command.write_text(
        "#!/bin/sh\n"
        'here=$(cd "$(dirname "$0")" && pwd)\n'
        'TESSDATA_PREFIX="$here/share/tessdata" exec "$here/bin/tesseract" "$@"\n',
        encoding="utf-8",
    )
    os.chmod(command, 0o755)


def write_model_refs(part: Path) -> None:
    """Name the pinned commit as each model's current one, as the Hugging Face cache does."""
    for snapshot in part.glob("hf/models--*/snapshots/*"):
        refs = snapshot.parents[1] / "refs"
        refs.mkdir(exist_ok=True)
        (refs / "main").write_text(snapshot.name, encoding="utf-8")
