"""Best-effort per-process crash handling for helper Python on Darwin.

python.org's macOS installer is Python.app. abort() in that process shows
\"Python quit unexpectedly\". Mutating the user's global CrashReporter
DialogType is forbidden. This clears selected process Mach exception ports,
but has not been proven to suppress ReportCrash sheets on native aborts.
Do not use successful helper startup as evidence of crash suppression.
"""

from __future__ import annotations

import ctypes
import shlex
import shutil
import sys
from pathlib import Path

_EXC_MASK_CRASH = 1 << 10
_EXC_MASK_CORPSE_NOTIFY = 1 << 13


def is_app_backed_executable(binary: str) -> bool:
    """Recognize Darwin bundles, framework Python launchers, and their scripts.

    Resolve symlinks so virtualenv Python still identifies its Python.app.
    Inspect shebangs without executing scripts such as the WeasyPrint CLI.
    """
    if sys.platform != "darwin":
        return False
    seen: set[Path] = set()
    while binary:
        path = Path(shutil.which(binary) or binary).resolve()
        if path in seen:
            break
        seen.add(path)
        if any(part.suffix.lower() == ".app" for part in (path, *path.parents)):
            return True
        if path.name.lower().startswith("python") and any(
            (parent / "Resources" / "Python.app").is_dir() for parent in path.parents
        ):
            return True
        try:
            with path.open("rb") as stream:
                first_line = stream.readline(512)
            if not first_line.startswith(b"#!"):
                break
            argv = shlex.split(first_line[2:].decode("utf-8").strip())
        except (OSError, UnicodeError, ValueError):
            break
        if not argv:
            break
        if Path(argv[0]).name == "env":
            # Common env python3 and env -S python3 shebangs.
            argv = argv[1:]
            if argv and argv[0] == "-S":
                argv = argv[1:]
        binary = argv[0] if argv else ""
    return False


def silence_helper_crash_dialog() -> None:
    if sys.platform != "darwin":
        return
    libc = ctypes.CDLL("/usr/lib/libSystem.dylib")
    task_set_exception_ports = libc.task_set_exception_ports
    task_set_exception_ports.restype = ctypes.c_int
    task_set_exception_ports.argtypes = [
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_int,
    ]
    task_set_exception_ports(
        libc.mach_task_self(),
        _EXC_MASK_CRASH | _EXC_MASK_CORPSE_NOTIFY,
        0,
        0,
        0,
    )
