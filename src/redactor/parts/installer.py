"""Install one optional part: download, check, unpack, try, then move into place.

Everything happens in a temporary folder next to the finished parts. The last
step is a rename, so a cancelled or failed install leaves nothing behind.
"""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import httpx

from redactor.parts import store
from redactor.parts.catalogue import PARTS, Pin, pins_for
from redactor.parts.unpack import unpack, write_model_refs, write_tesseract_command

log = logging.getLogger(__name__)

_CHUNK = 256 * 1024
# Unpacked files next to the downloads they came from.
_SPACE_FACTOR = 4
# Pressing Install is the decision to use these. LibreOffice and dxpdf can make
# macOS show crash windows, and PaddleOCR replaces the usual reader, so those
# keep a switch of their own.
_ON_AFTER_INSTALL = frozenset({"presidio", "gliner"})

OFFLINE = "Couldn’t download. Is this computer online? Nothing was changed."
UNAVAILABLE = "The download isn’t available right now. Nothing was changed."
MISMATCH = "The downloaded file is not the one Blackbar expects, so nothing was installed."
UNUSABLE = "It downloaded, but it doesn’t work on this computer. Nothing was changed."
BROKEN = "Couldn’t install it. Nothing was changed."

# Run in a helper process with only the new part added; must finish without an error.
_TRY = {
    "hwpforge": "import hwpforge; hwpforge.convert_hwp5",
    "multilingual": "import xx_ent_wiki_sm; xx_ent_wiki_sm.load()",
    "presidio": "from presidio_analyzer import AnalyzerEngine",
    "dxpdf": "import dxpdf; dxpdf.convert_file",
    "paddleocr": (
        "from redactor.ocr.paddle import _get_engine; _get_engine('korean'); _get_engine('en')"
    ),
    "gliner": (
        "from gliner import GLiNER; "
        "GLiNER.from_pretrained('urchade/gliner_small-v2.1', local_files_only=True, low_cpu_mem_usage=True)"
    ),
}

# The package itself comes from the new part, even where an older copy is already
# installed; otherwise the older copy would be tried and a broken part kept.
_TRY_PACKAGE = {"multilingual": "xx_ent_wiki_sm", "presidio": "presidio_analyzer"}
_LOAD_FROM_PART = """
import json, sys
from importlib.machinery import PathFinder
from importlib.util import module_from_spec
sys.path[:] = json.loads(sys.argv[1])
spec = PathFinder.find_spec(sys.argv[2], [sys.path[-1]])
if spec:
    sys.modules[spec.name] = package = module_from_spec(spec)
    spec.loader.exec_module(package)
"""


class InstallFailed(Exception):
    """Carries the sentence shown on the part's row."""


class Cancelled(Exception):
    pass


def _require_https(request: httpx.Request) -> None:
    if request.url.scheme != "https":
        raise InstallFailed(UNAVAILABLE)


def _client() -> httpx.Client:
    return httpx.Client(
        follow_redirects=True,
        timeout=httpx.Timeout(30.0),
        headers={"User-Agent": "python-httpx", "Accept-Encoding": "identity"},
    )


class Job:
    def __init__(self, name: str, pins: list[Pin], tag: str) -> None:
        self.name = name
        self.pins = pins
        self.tag = tag
        self.total = sum(pin.size for pin in pins)
        self.done = 0
        self.state = "downloading"
        self.message = ""
        self._cancel = threading.Event()

    @property
    def active(self) -> bool:
        return self.state in ("downloading", "installing")

    def cancel(self) -> None:
        self._cancel.set()

    def check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise Cancelled


class Installer:
    def __init__(self, make_client: Callable[[], httpx.Client] = _client) -> None:
        self._make_client = make_client
        self._jobs: dict[str, Job] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    def job(self, name: str) -> Job | None:
        return self._jobs.get(name)

    @property
    def busy(self) -> bool:
        return any(job.active for job in self._jobs.values())

    def start(self, name: str) -> Job:
        """Begin installing ``name``; pressing twice returns the install under way."""
        if name not in PARTS:
            raise KeyError(name)
        found = pins_for(name)
        if found is None:
            raise LookupError(name)
        with self._lock:
            current = self._jobs.get(name)
            if current and current.active:
                return current
            job = Job(name, found[1], found[0])
            self._jobs[name] = job
            thread = threading.Thread(target=self._run, args=(job,), daemon=True)
            self._threads[name] = thread
            thread.start()
        return job

    def cancel(self, name: str) -> None:
        job = self._jobs.get(name)
        if job and job.active:
            job.cancel()

    def wait(self, name: str, timeout: float | None = None) -> None:
        self._threads[name].join(timeout)

    def _run(self, job: Job) -> None:
        staging = store.folder() / f".installing-{os.getpid()}-{job.name}"
        try:
            self._install(job, staging)
            job.state = "done"
        except Cancelled:
            job.state = "cancelled"
        except InstallFailed as exc:
            job.message, job.state = str(exc), "failed"
        except httpx.HTTPStatusError:
            job.message, job.state = UNAVAILABLE, "failed"
        except httpx.HTTPError:
            job.message, job.state = OFFLINE, "failed"
        except Exception as exc:
            log.exception("installing %s failed", job.name)
            full = isinstance(exc, OSError) and exc.errno == errno.ENOSPC
            job.message, job.state = _no_space(job.total) if full else BROKEN, "failed"
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def _install(self, job: Job, staging: Path) -> None:
        shutil.rmtree(staging, ignore_errors=True)
        downloads, tools, part = staging / "downloads", staging / "tools", staging / "part"
        for path in (downloads, tools, part):
            path.mkdir(parents=True)
        if shutil.disk_usage(staging).free < job.total * _SPACE_FACTOR:
            raise InstallFailed(_no_space(job.total))

        with self._make_client() as client:
            client.event_hooks = {"request": [_require_https]}
            archives = [_download(client, job, pin, downloads) for pin in job.pins]

        job.state = "installing"
        for pin, archive in zip(job.pins, archives):
            job.check_cancelled()
            if pin.kind == "file":
                target = part / str(pin.to)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(archive, target)
            else:
                unpack(pin.kind, archive, part, tools)
                archive.unlink()
        if job.name == "tesseract":
            write_tesseract_command(part)
        write_model_refs(part)
        try:
            _try_part(job.name, part)
        except (subprocess.SubprocessError, OSError) as exc:
            log.warning("%s did not start: %s", job.name, _reason(exc))
            raise InstallFailed(UNUSABLE) from exc
        job.check_cancelled()
        (part / "part.json").write_text(json.dumps({"tag": job.tag}) + "\n", encoding="utf-8")
        _move_into_place(part, store.folder() / job.name, staging / "replaced")
        if job.name in _ON_AFTER_INSTALL:
            store.switch(job.name, True)
        else:
            store.refresh()


def _download(client: httpx.Client, job: Job, pin: Pin, downloads: Path) -> Path:
    # The page, the server and a redirect have no say in the name on disk.
    target = downloads / pin.url.rsplit("/", 1)[1]
    if target.exists():
        target = downloads / f"{len(list(downloads.iterdir()))}-{target.name}"
    digest, received = hashlib.sha256(), 0
    job.check_cancelled()
    with client.stream("GET", pin.url) as response, target.open("wb") as out:
        response.raise_for_status()
        for chunk in response.iter_raw(_CHUNK):
            job.check_cancelled()
            received += len(chunk)
            if received > pin.size:
                raise InstallFailed(MISMATCH)
            digest.update(chunk)
            out.write(chunk)
            job.done += len(chunk)
    if received != pin.size or digest.hexdigest() != pin.sha256:
        raise InstallFailed(MISMATCH)
    return target


def _try_part(name: str, part: Path) -> None:
    env = {**os.environ, "NO_COLOR": "1", **store.environment(name, part)}
    if name == "tesseract":
        listed = subprocess.run([str(part / "tesseract"), "--list-langs"], check=True,
                                capture_output=True, text=True, timeout=60)
        if not {"eng", "kor", "osd"} <= set(listed.stdout.split()):
            raise subprocess.SubprocessError("language files are missing")
    elif name == "libreoffice":
        # Not started: starting it is what can raise a macOS crash window.
        if not (part / "LibreOffice.app/Contents/MacOS/soffice").is_file():
            raise FileNotFoundError("soffice")
    else:
        current = str(store.folder() / name / "site")
        paths = json.dumps([*(p for p in sys.path if p and p != current), str(part / "site")])
        subprocess.run(
            [sys.executable, "-c", _LOAD_FROM_PART + _TRY[name], paths, _TRY_PACKAGE.get(name, name)],
            check=True, capture_output=True, timeout=300, env=env,
        )


def _reason(exc: Exception) -> str:
    """The last line of what the helper printed: the error itself, without its traceback."""
    printed = getattr(exc, "stderr", None) or b""
    text = printed.decode(errors="replace") if isinstance(printed, bytes) else printed
    return (text.strip().splitlines() or [str(exc)])[-1]


def _move_into_place(part: Path, final: Path, replaced: Path) -> None:
    if final.exists():
        os.replace(final, replaced)
    try:
        os.replace(part, final)
    except OSError:
        if replaced.exists():
            os.replace(replaced, final)
        raise


def _no_space(total: int) -> str:
    needed = total * _SPACE_FACTOR
    size = f"{needed / 1e9:.1f} GB" if needed >= 1e9 else f"{max(1, round(needed / 1e6))} MB"
    return f"Not enough free space: this needs about {size}. Nothing was changed."


def remove_leftovers() -> None:
    """Clear half-finished installs of a Blackbar that was closed mid-way."""
    for staging in store.folder().glob(".installing-*"):
        pid = staging.name.split("-")[1]
        if pid.isdigit() and not _alive(int(pid)):
            shutil.rmtree(staging, ignore_errors=True)


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        return pid == os.getpid()  # os.kill would end the process there
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True
