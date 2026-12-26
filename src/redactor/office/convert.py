"""Stable LibreOffice headless PDF conversion.

Ported from the prior-generation implementation (local/task1,
src/ai_redactor/core/libreoffice_convert.py). macOS shows "soffice quit
unexpectedly" when LibreOffice.app SIGABRTs. That is a GUI-bundled binary:
never launch it just to answer skipif/config, never run two soffice processes
(listener plus --convert-to), and never exec it inside a seatbelt sandbox.

Conversions are serialized (thread lock + process lock), use an isolated
UserInstallation, and use the platform font backend. One-shot converts add
``--safe-mode --nolockcheck`` and launch Darwin app bundles through
LaunchServices (``open -W -n -g -a LibreOffice.app``) on the first attempt.
Retrying after an abort cannot undo a Crash Reporter sheet. A ``soffice --accept``
listener is never started for conversion: a second soffice for
``--convert-to`` aborts on Darwin, and that two-process path is the old
method. Caveats: never point UserInstallation at the interactive LibreOffice
profile; code-signing damage still aborts converts (see ``_lo_failure_message``).
"""

from __future__ import annotations

import atexit
import ctypes
import logging
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import sys
import re
import unicodedata
from contextlib import contextmanager
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from redactor.config import get_settings
from redactor.parts.store import soffice_command

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

# One conversion at a time — avoids profile lock / crash on macOS during
# preview spam from the review UI.
_LO_LOCK = threading.Lock()
_log = logging.getLogger(__name__)
_PROCESS_LOCK_PATH = Path(tempfile.gettempdir()) / "blackbar_soffice.lock"
_ABORT_RETURNCODES = frozenset({6, 134})
_SANDBOX_DIAGNOSTIC = (
    "LibreOffice cannot run inside this macOS sandbox; converting would "
    "crash LibreOffice.app and show a system crash dialog. Run outside "
    "the sandbox to convert Office documents."
)
_APP_CONVERTER_DIAGNOSTIC = (
    "macOS app-backed converters are disabled to avoid Crash Reporter sheets. "
    "To explicitly accept that risk, set REDACTOR_PROOF_APP_CONVERTERS=true."
)
_NATIVE_PROOF_PAGE_WIDTH = 612.0
_NATIVE_PROOF_PAGE_HEIGHT = 792.0
_NATIVE_PROOF_MARGIN = 54.0
_NATIVE_PROOF_FONTSIZE = 11.0
_NATIVE_PROOF_LINE_HEIGHT = 14.0
_NATIVE_PROOF_KINDS = {
    ".docx": "docx",
    ".pptx": "pptx",
    ".xlsx": "xlsx",
    ".hwpx": "hwpx",
    ".html": "html",
    ".htm": "html",
    ".md": "md",
    ".markdown": "md",
}


def _macos_sandboxed() -> bool:
    """True when this process is in a macOS seatbelt sandbox."""
    if sys.platform != "darwin":
        return False
    try:
        lib = ctypes.CDLL("/usr/lib/libSystem.dylib")
        sandbox_check = lib.sandbox_check
        sandbox_check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        sandbox_check.restype = ctypes.c_int
        return sandbox_check(os.getpid(), None, 0) == 1
    except Exception:
        return False


def _soffice_env() -> dict[str, str]:
    env = os.environ.copy()
    # macOS needs CoreText fallback fonts; svp can emit invisible Hangul glyphs.
    env["SAL_USE_VCLPLUGIN"] = "osx" if sys.platform == "darwin" else "svp"
    env["SAL_DISABLE_OPENCL"] = "1"
    env["SAL_NO_NAG_DIALOGS"] = "1"
    env["OOO_DISABLE_RECOVERY"] = "1"
    env["SAL_DISABLE_CRASHREPORT"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


@contextmanager
def _soffice_process_lock():
    fd = os.open(str(_PROCESS_LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def _run_soffice(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    with _soffice_process_lock():
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_soffice_env(),
            start_new_session=True,
        )


def _popen_soffice(cmd: list[str], **kwargs) -> subprocess.Popen:
    with _soffice_process_lock():
        return subprocess.Popen(
            cmd,
            stdout=kwargs.get("stdout", subprocess.DEVNULL),
            stderr=kwargs.get("stderr", subprocess.DEVNULL),
            start_new_session=True,
            env=_soffice_env(),
        )


def _reap_orphan_blackbar_soffice() -> None:
    """Terminate leftover Blackbar soffice helpers whose profile dir is gone.

    Never matches the user's interactive LibreOffice (no blackbar_lo_ marker).
    """
    try:
        import psutil
    except ImportError:
        return
    markers = ("blackbar_lo_listener_", "blackbar_lo_profile_")
    try:
        procs = list(psutil.process_iter(["pid", "cmdline"]))
    except (OSError, PermissionError):
        return
    for proc in procs:
        try:
            parts = proc.info.get("cmdline") or []
            cmd = " ".join(parts)
        except (TypeError, psutil.Error, OSError, PermissionError):
            continue
        if not any(marker in cmd for marker in markers):
            continue
        profile_live = False
        for part in parts:
            if not part.startswith("-env:UserInstallation="):
                continue
            uri = part.split("=", 1)[1]
            prefix = "file://"
            path = uri[len(prefix) :] if uri.startswith(prefix) else uri
            if Path(path).exists():
                profile_live = True
                break
        if profile_live:
            continue
        try:
            proc.terminate()
        except (psutil.Error, OSError, PermissionError):
            pass


class _LoListener:
    """Process-local LibreOffice socket listener + private profile.

    Convert jobs still shell out with ``--convert-to``; when the listener is
    up with the same ``UserInstallation``, soffice connects instead of cold
    booting. Disabled via ``REDACTOR_SOFFICE_LISTENER=false`` (one-shot path).
    Default is off on macOS — a second soffice process aborts there.
    """

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._profile: Path | None = None
        self._port: int | None = None
        self._atexit_registered = False

    @property
    def profile_uri(self) -> str:
        assert self._profile is not None
        return self._profile.resolve().as_uri()

    def ensure(self) -> None:
        if self._proc is not None and self._proc.poll() is None and self._profile:
            return
        # Drop any dead process + prior profile so we never orphan lock dirs.
        self.shutdown(clear_profile=True)
        _reap_orphan_blackbar_soffice()
        self._profile = Path(tempfile.mkdtemp(prefix="blackbar_lo_listener_"))
        self._clear_locks(self._profile)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        self._port = sock.getsockname()[1]
        sock.close()
        accept = (
            f"socket,host=127.0.0.1,port={self._port};urp;StarOffice.ServiceManager"
        )
        cmd = [
            _soffice_bin(),
            "--headless",
            "--invisible",
            "--norestore",
            "--nofirststartwizard",
            "--nologo",
            "--nodefault",
            f"-env:UserInstallation={self.profile_uri}",
            f"--accept={accept}",
        ]
        try:
            self._proc = _popen_soffice(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            self.shutdown(clear_profile=True)
            raise
        if not self._atexit_registered:
            atexit.register(self.shutdown)
            self._atexit_registered = True
        # Brief settle so the socket is accepting before the first convert.
        import time

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                break
            try:
                conn = socket.create_connection(("127.0.0.1", self._port), timeout=0.2)
            except OSError:
                time.sleep(0.05)
                continue
            try:
                conn.close()
            except OSError:
                pass
            return
        # Listener may still come up during convert; leave it running if alive.
        if self._proc.poll() is not None:
            self.shutdown(clear_profile=False)
            raise ConversionError(
                "LibreOffice listener failed to start. Retry, or set "
                "REDACTOR_SOFFICE_LISTENER=false for one-shot converts."
            )

    def restart(self) -> None:
        _log.info("Restarting LibreOffice listener after convert failure")
        self.shutdown(clear_profile=True)
        self.ensure()

    def shutdown(self, clear_profile: bool = True) -> None:
        proc, profile = self._proc, self._profile
        self._proc = None
        self._port = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            except Exception:
                _log.debug("LibreOffice listener shutdown race", exc_info=True)
        if profile is not None:
            self._clear_locks(profile)
            if clear_profile:
                shutil.rmtree(profile, ignore_errors=True)
                if self._profile == profile:
                    self._profile = None
            else:
                # Keep directory for restart; wipe lock files only.
                self._profile = profile

    @staticmethod
    def _clear_locks(profile: Path) -> None:
        if not profile.exists():
            return
        for lock in profile.rglob(".~lock.*"):
            try:
                lock.unlink()
            except OSError:
                pass
        for name in (".lock", "lockfile"):
            candidate = profile / name
            try:
                if candidate.is_file():
                    candidate.unlink()
            except OSError:
                pass


_LISTENER = _LoListener()


_MACOS_SOFFICE = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
_WINDOWS_SOFFICE = Path(r"C:\Program Files\LibreOffice\program\soffice.exe")


def _resolve_soffice_bin(
    configured: str,
    *,
    platform: str | None = None,
    app_exists: bool | None = None,
    windows_bin: Path | None = None,
    windows_exists: bool | None = None,
) -> str:
    """Prefer a known LibreOffice install unless the operator chose a binary.

    macOS uses the application bundle. Windows uses Program Files when `soffice`
    is not already a full path. Linux keeps the name `soffice` so `shutil.which`
    finds the distro package.
    """
    platform = platform or sys.platform
    if configured != "soffice":
        return configured
    if platform == "darwin":
        exists = Path(_MACOS_SOFFICE).is_file() if app_exists is None else app_exists
        if exists:
            return _MACOS_SOFFICE
        return configured
    if platform == "win32":
        candidate = _WINDOWS_SOFFICE if windows_bin is None else windows_bin
        exists = candidate.is_file() if windows_exists is None else windows_exists
        if exists:
            return str(candidate)
    return configured


def _soffice_bin() -> str:
    binary = _resolve_soffice_bin(get_settings().soffice_bin)
    if binary == "soffice" and shutil.which(binary) is None:
        own = soffice_command()
        if own is not None:
            return str(own)
    return binary


def _soffice_binary_present() -> bool:
    binary = _soffice_bin()
    if os.path.isfile(binary):
        return True
    return shutil.which(binary) is not None


def _soffice_probe() -> tuple[bool, str | None]:
    """Cheap readiness: binary on disk and environment safe to spawn. No exec."""
    if _macos_sandboxed():
        return False, _SANDBOX_DIAGNOSTIC
    if not _app_converter_allowed(_soffice_bin()):
        return False, _APP_CONVERTER_DIAGNOSTIC
    if not _soffice_binary_present():
        return (
            False,
            "LibreOffice (soffice) not found. Install LibreOffice or set "
            "REDACTOR_SOFFICE_BIN to the full path.",
        )
    return True, None


def soffice_held_by_crash_guard() -> bool:
    """True when LibreOffice is installed but kept off to avoid macOS crash sheets.

    Lets the UI say "turned off" instead of "missing". No exec.
    """
    binary = _soffice_bin()
    return _soffice_binary_present() and not _app_converter_allowed(binary)


def _app_converter_allowed(binary: str) -> bool:
    from redactor.office.macos_crash import is_app_backed_executable

    return get_settings().proof_app_converters or not is_app_backed_executable(binary)


def _require_app_converter_allowed(binary: str) -> None:
    if not _app_converter_allowed(binary):
        raise ConversionError(_APP_CONVERTER_DIAGNOSTIC)


@lru_cache(maxsize=4)
def soffice_status(for_proofs: bool = True) -> tuple[bool, str | None]:
    """Report presence and spawn eligibility without launching LibreOffice.

    Config/doctor/skipif are not conversion requests. Actual rendering and
    proof validation happen only when a document needs conversion.
    """
    if for_proofs and "libreoffice" not in get_settings().proof_backends:
        return False, "LibreOffice is not enabled in REDACTOR_PROOF_BACKENDS"
    return _soffice_probe()


def soffice_available() -> bool:
    """True when the soffice binary exists and this environment may spawn it.

    Does not run LibreOffice. Pytest skipif must stay this cheap.
    """
    return _soffice_probe()[0]


def proof_available_for(suffix: str) -> bool:
    """True when convert_to_pdf has at least one backend for this suffix.

    Native and dxpdf do not need LibreOffice. .doc/.hwp still do.
    """
    from redactor.office.proof_backends import iter_proof_backends

    dummy = Path(f"probe{suffix}")
    return any(backend.available(dummy) for backend in iter_proof_backends(dummy))


def visual_proof_available_for(suffix: str) -> bool:
    """True when a layout backend (not a text transcript) can render this suffix."""
    from redactor.office.proof_backends import iter_proof_backends

    dummy = Path(f"probe{suffix}")
    return any(
        backend.name != "native" and backend.available(dummy)
        for backend in iter_proof_backends(dummy)
    )


class ConversionError(RuntimeError):
    """LibreOffice conversion failed; message is actionable for the user."""


_KOREAN_TOKEN_RE = re.compile(r"[가-힣]{2,8}")


def _normalized_korean_tokens(text: str, limit: int | None = None) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for token in _KOREAN_TOKEN_RE.findall(unicodedata.normalize("NFKC", text)):
        if token in seen:
            continue
        seen.add(token)
        out.append(token)
        if limit is not None and len(out) >= limit:
            break
    return out


def proof_hangul_text_layer_leaks(
    native_text: str,
    proof_pdf: Path,
    *,
    accepted: list[str] | None = None,
    min_expected_tokens: int = 3,
    min_extractable_chars: int = 8,
) -> list[str]:
    """Detect a vacuous LibreOffice proof: Hangul expected, text layer empty.

    Surviving (non-accepted) Hangul in the native file must remain extractable
    from the PDF proof. Near-zero Hangul on the proof means ``verify_redaction``
    can pass without proving secrets are gone from a usable text layer.
    """
    remaining = unicodedata.normalize("NFKC", native_text)
    for surface in accepted or []:
        if surface:
            remaining = remaining.replace(surface, " ")
    expected = _normalized_korean_tokens(remaining)
    if len(expected) < min_expected_tokens:
        return []
    import fitz

    with fitz.open(proof_pdf) as doc:
        extractable = "".join(page.get_text() for page in doc)
    hangul_chars = sum(1 for ch in extractable if "가" <= ch <= "힣")
    if hangul_chars < min_extractable_chars:
        return [
            "proof text-layer unusable: near-zero extractable Hangul "
            f"({hangul_chars} chars; expected surviving tokens like "
            f"{expected[:3]})"
        ]
    return []


def _trimmed_page_text(page) -> str:
    """Read a page cropped to its ink: Tesseract passes over a small table on an
    otherwise empty sheet, although every syllable is drawn."""
    import io

    import fitz
    from PIL import Image, ImageOps

    from redactor.config import get_settings

    settings = get_settings()
    pixels = page.get_pixmap(dpi=200, colorspace=fitz.csGRAY, alpha=False).tobytes("png")
    with Image.open(io.BytesIO(pixels)) as image:
        ink = ImageOps.invert(image.convert("L")).getbbox()
        if ink is None:
            return ""
        with tempfile.TemporaryDirectory(prefix="blackbar_proof_") as tmp:
            path = Path(tmp) / "page.png"
            ImageOps.expand(image.crop(ink), 40, 255).save(path)
            result = subprocess.run(
                [settings.tesseract_bin, str(path), "stdout", "-l", "kor", "--psm", "4"],
                capture_output=True, text=True, timeout=settings.ocr_timeout_seconds)
    return result.stdout if result.returncode == 0 else ""


def validate_korean_proof(
    native_text: str, proof_pdf: Path, *, sample_limit: int = 20
) -> None:
    """Fail when Hangul exists natively but is not recoverable from pixels."""
    # Spread the sample over the opening text instead of its first words:
    # those sit in a bordered header table on DART filings, where Tesseract
    # reads cell lines as glyphs although the proof shows every syllable.
    opening = _normalized_korean_tokens(native_text, sample_limit * 4)
    if not opening:
        return
    import fitz

    from redactor.ocr.engine import OcrError, ocr_page

    # Only words on the pages that get OCR'd (the first three) can be found
    # there: a proof that puts each table cell on its own line runs to many
    # pages, and words from page 10 would always count as missing.
    try:
        with fitz.open(proof_pdf) as doc:
            layer = unicodedata.normalize(
                "NFKC", "".join(doc[i].get_text() for i in range(min(3, doc.page_count))))
    except (OSError, RuntimeError):
        layer = ""
    compact_layer = "".join(layer.split())
    on_pages = [t for t in opening if t in compact_layer]
    pool = on_pages if len(on_pages) >= min(len(opening), sample_limit) // 2 else opening
    step = max(1, len(pool) // sample_limit)
    expected = pool[::step][:sample_limit]

    expected_hangul = "".join(expected)

    def recovery(visible: str) -> tuple[int, float]:
        # Tesseract frequently inserts spaces between Korean syllables even when
        # every glyph is visible. Compare compact Hangul streams as well as exact
        # tokens, and tolerate a small amount of ordinary OCR substitution.
        hangul = "".join(ch for ch in unicodedata.normalize("NFKC", visible) if "가" <= ch <= "힣")
        matched = sum(block.size for block in SequenceMatcher(
            None, expected_hangul, hangul, autojunk=False).get_matching_blocks())
        return sum(token in hangul for token in expected), matched / len(expected_hangul)

    def unreadable() -> bool:
        return recovered / len(expected) < 0.70 and character_ratio < 0.60

    try:
        with fitz.open(proof_pdf) as doc:
            pages = [doc[i] for i in range(min(3, doc.page_count))]
            recovered, character_ratio = recovery(" ".join(
                word.text for page in pages for word in ocr_page(page, lang="kor", enforce_quality=False)))
            if unreadable():
                recovered, character_ratio = recovery(" ".join(map(_trimmed_page_text, pages)))
    except (OcrError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        raise ConversionError(
            f"Korean proof validation could not run safely: {exc}"
        ) from exc
    if unreadable():
        raise ConversionError(
            "Korean text could not be verified safely in the PDF proof "
            f"({recovered}/{len(expected)} sampled tokens; "
            f"{character_ratio:.0%} character recovery). "
            "Check the generated proof, LibreOffice Korean fonts, and Tesseract "
            "Korean language data, then retry."
        )


def _soffice_aborted(returncode: int, output: str = "") -> bool:
    lower = (output or "").lower()
    return (
        returncode < 0
        or returncode in _ABORT_RETURNCODES
        or "abort trap" in lower
        or "quit unexpectedly" in lower
    )


def _macos_app_bundle(soffice_bin: str) -> Path | None:
    """Return the .app bundle that contains this soffice binary, if any."""
    parts = Path(soffice_bin).parts
    for index, part in enumerate(parts):
        if part.endswith(".app"):
            return Path(*parts[: index + 1])
    return None


def _launchservices_convert_cmd(convert_cmd: list[str]) -> list[str] | None:
    """Start a Darwin app bundle through LaunchServices, never raw soffice."""
    if sys.platform != "darwin" or not convert_cmd:
        return None
    app = _macos_app_bundle(convert_cmd[0])
    if app is None:
        return None
    return ["/usr/bin/open", "-W", "-n", "-g", "-a", str(app), "--args", *convert_cmd[1:]]


def _lo_failure_message(returncode: int, output: str) -> str:
    detail = (output or "").strip()
    detail = detail[:500] if detail else "no output"
    crashed = _soffice_aborted(returncode, detail)
    code = f"signal {-returncode}" if returncode < 0 else f"exit {returncode}"
    if not crashed:
        return f"LibreOffice conversion failed ({code}): {detail}"

    advice = (
        "LibreOffice crashed while converting the document. "
        "Reinstall or repair LibreOffice, then retry."
    )
    if sys.platform == "darwin":
        advice += (
            " On macOS this often means /Applications/LibreOffice.app is "
            "damaged or fails code-signing checks; if needed, set "
            "REDACTOR_SOFFICE_BIN to "
            "/Applications/LibreOffice.app/Contents/MacOS/soffice."
        )
    else:
        advice += " If needed, set REDACTOR_SOFFICE_BIN to the soffice binary."
    return f"{advice} LibreOffice returned {code}. Details: {detail}"


def _oneshot_profile() -> Path:
    return Path(tempfile.mkdtemp(prefix="blackbar_lo_profile_"))


def _convert_cmd(
    input_file: Path, outdir: Path, fmt: str, profile_uri: str
) -> list[str]:
    return [
        _soffice_bin(),
        "--headless",
        "--safe-mode",
        "--norestore",
        "--nofirststartwizard",
        "--nologo",
        "--nodefault",
        "--nolockcheck",
        f"-env:UserInstallation={profile_uri}",
        "--convert-to",
        fmt,
        "--outdir",
        str(outdir),
        str(input_file),
    ]


def _run_convert_cmd(cmd: list[str], timeout: float, input_name: str) -> subprocess.CompletedProcess:
    try:
        return _run_soffice(cmd, timeout)
    except subprocess.TimeoutExpired as exc:
        # LaunchServices owns the app outside the `open` process group.
        # subprocess.run kills `open`, but its isolated soffice may survive.
        from redactor.office.proof_backends import _kill_cmdline_matches

        profile_arg = next((arg for arg in cmd if arg.startswith("-env:UserInstallation=")), None)
        _kill_cmdline_matches(profile_arg)
        raise ConversionError(
            f"LibreOffice conversion timed out after {timeout:.0f}s for {input_name}"
        ) from exc
    except FileNotFoundError as exc:
        raise ConversionError(
            "LibreOffice (soffice) not found. Install LibreOffice or set "
            "REDACTOR_SOFFICE_BIN to the full path (e.g. "
            "/Applications/LibreOffice.app/Contents/MacOS/soffice)."
        ) from exc


def _finish_convert(
    result: subprocess.CompletedProcess,
    expected: Path,
    output_file: Path,
    ext: str,
    input_name: str,
) -> Path:
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "").strip()
        raise ConversionError(_lo_failure_message(result.returncode, err))
    if not expected.exists():
        raise ConversionError(
            f"LibreOffice reported success but produced no {ext.upper()} for {input_name}"
        )
    if expected.resolve() != output_file:
        if output_file.exists():
            output_file.unlink()
        shutil.move(str(expected), str(output_file))
    return output_file


def _convert_oneshot(
    input_file: Path, output_file: Path, fmt: str, ext: str, timeout: float
) -> Path:
    outdir = output_file.parent
    expected = outdir / f"{input_file.stem}.{ext}"
    profile_dir = _oneshot_profile()
    try:
        cmd = _convert_cmd(input_file, outdir, fmt, profile_dir.resolve().as_uri())
        cmd = _launchservices_convert_cmd(cmd) or cmd
        result = _run_convert_cmd(cmd, timeout, input_file.name)
        return _finish_convert(result, expected, output_file, ext, input_file.name)
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)


def _convert(input_file: Path, output_file: Path, fmt: str, ext: str, timeout: float | None) -> Path:
    """Headless-LibreOffice convert input -> `fmt`, written to output_file.

    Serialized + isolated one-shot profile. Never starts soffice --accept.
    """
    if _macos_sandboxed():
        raise ConversionError(_SANDBOX_DIAGNOSTIC)
    _require_app_converter_allowed(_soffice_bin())
    settings = get_settings()
    timeout = timeout or settings.soffice_timeout_seconds
    input_file = Path(input_file).resolve()
    output_file = Path(output_file).resolve()
    if not input_file.is_file():
        raise ConversionError(f"no such file: {input_file}")

    output_file.parent.mkdir(parents=True, exist_ok=True)
    with _LO_LOCK:
        return _convert_oneshot(input_file, output_file, fmt, ext, timeout)


def _wrap_native_proof_lines(
    text: str, font, fontsize: float, max_width: float
) -> list[str]:
    lines: list[str] = []
    paragraphs = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for paragraph in paragraphs:
        if not paragraph:
            lines.append("")
            continue
        buf = ""
        for char in paragraph:
            trial = buf + char
            if font.text_length(trial, fontsize=fontsize) <= max_width:
                buf = trial
                continue
            if not buf:
                buf = char
                continue
            break_at = max(buf.rfind(" "), buf.rfind("\t"))
            if break_at >= 0:
                lines.append(buf[:break_at])
                buf = buf[break_at + 1 :] + char
            else:
                lines.append(buf)
                buf = char
            while buf and font.text_length(buf, fontsize=fontsize) > max_width:
                if len(buf) == 1:
                    lines.append(buf)
                    buf = ""
                    break
                take = 1
                while take < len(buf) and font.text_length(
                    buf[: take + 1], fontsize=fontsize
                ) <= max_width:
                    take += 1
                lines.append(buf[:take])
                buf = buf[take:]
        if buf:
            lines.append(buf)
    return lines or [""]


def native_proof_projection(text: str) -> tuple[str, int]:
    """Disclose unrenderable characters instead of silently emitting glyph zero."""
    import fitz

    font = fitz.Font("cjk")
    # U+FFFD stands for bytes the source could not decode (a DART audit report
    # had one); its glyph does not read back as itself, so it is disclosed too.
    missing = {c for c in text if not c.isspace()
               and (c == "\ufffd" or not font.has_glyph(ord(c), fallback=True))}
    return ("".join(f"[U+{ord(c):04X}]" if c in missing else c for c in text),
            sum(c in missing for c in text))


def native_proof_warning(pdf: Path) -> str | None:
    import fitz

    with fitz.open(pdf) as doc:
        meta = doc.metadata
    count = re.fullmatch(r"Unicode escapes: ([0-9]+)", meta.get("subject", ""))
    if meta.get("producer") == "Blackbar native text proof" and count and int(count[1]):
        return (f"Native PDF proof displays {int(count[1])} unsupported source character(s) "
                "as Unicode codes; native document content is unchanged.")
    return None


def verify_native_proof_text(text: str, pdf: Path, *, strict: bool = False) -> None:
    import fitz
    from pdfminer.high_level import extract_text

    compact = lambda value: "".join((value if strict else unicodedata.normalize("NFKC", value)).split())
    expected = compact(native_proof_projection(text)[0])
    with fitz.open(pdf) as doc:
        actual = compact("\n".join(page.get_text() for page in doc))
    if actual != expected or compact(extract_text(pdf)) != expected:
        raise ConversionError("Native proof text differs from its disclosed Unicode projection")


def write_native_proof_pdf(text: str, output_pdf: Path) -> Path:
    """Write a text-layer PDF from native document text (no LibreOffice).

    Layout is not Word-faithful. Hangul stays extractable via PyMuPDF's CJK font.
    """
    import fitz

    output_pdf = Path(output_pdf)
    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    font = fitz.Font("cjk")
    max_width = _NATIVE_PROOF_PAGE_WIDTH - 2 * _NATIVE_PROOF_MARGIN
    projected, escaped = native_proof_projection(text)
    lines = _wrap_native_proof_lines(projected or " ", font, _NATIVE_PROOF_FONTSIZE, max_width)
    doc = fitz.open()
    page = doc.new_page(width=_NATIVE_PROOF_PAGE_WIDTH, height=_NATIVE_PROOF_PAGE_HEIGHT)
    writer = fitz.TextWriter(page.rect)
    y = _NATIVE_PROOF_MARGIN + _NATIVE_PROOF_FONTSIZE
    bottom = _NATIVE_PROOF_PAGE_HEIGHT - _NATIVE_PROOF_MARGIN
    for line in lines:
        if y + _NATIVE_PROOF_LINE_HEIGHT > bottom:
            writer.write_text(page)
            page = doc.new_page(
                width=_NATIVE_PROOF_PAGE_WIDTH, height=_NATIVE_PROOF_PAGE_HEIGHT
            )
            writer = fitz.TextWriter(page.rect)
            y = _NATIVE_PROOF_MARGIN + _NATIVE_PROOF_FONTSIZE
        writer.append(
            (_NATIVE_PROOF_MARGIN, y),
            line,
            font=font,
            fontsize=_NATIVE_PROOF_FONTSIZE,
        )
        y += _NATIVE_PROOF_LINE_HEIGHT
    writer.write_text(page)
    doc.set_metadata({"producer": "Blackbar native text proof",
                      "subject": f"Unicode escapes: {escaped}"})
    doc.save(output_pdf)
    doc.close()
    return output_pdf


def write_native_proof_from_source(input_file: Path, output_pdf: Path) -> Path:
    kind = _NATIVE_PROOF_KINDS.get(Path(input_file).suffix.lower())
    if kind is None:
        raise ConversionError(
            f"Cannot build a native PDF proof for {Path(input_file).suffix}; "
            "LibreOffice is required for this format."
        )
    if kind in ("docx", "pptx", "xlsx", "hwpx"):
        from redactor.office.media import list_unrendered_visuals

        visuals = list_unrendered_visuals(input_file)
        if visuals:
            raise ConversionError(
                f"native proof omits {len(visuals)} embedded visual(s); "
                "a layout engine is required for this file"
            )
    from redactor.office.registry import get_format

    return write_native_proof_pdf(get_format(kind).read_text(Path(input_file)), output_pdf)


def convert_to_pdf(input_file: Path, output_pdf: Path, timeout: float | None = None) -> Path:
    """Convert a document to a PDF proof.

    Tries every local-safe backend in order (dxpdf, LibreOffice, Chromium HTML,
    WeasyPrint, Pandoc+XeLaTeX/LuaLaTeX, optional Pages, native text). Spawn
    backends are skipped inside a macOS sandbox. Legacy .doc / .hwp
    still need LibreOffice.
    """
    from redactor.office.proof_backends import convert_with_backends

    return convert_with_backends(Path(input_file), Path(output_pdf), timeout)


def _convert_md_to_pdf(md_file: Path, output_pdf: Path, timeout: float | None) -> Path:
    """Render Markdown -> HTML -> PDF. The HTML carries the original stem so the
    LibreOffice output name matches what _convert expects."""
    from redactor.web.md_doc import md_to_html

    html = md_to_html(md_file.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        html_file = Path(tmp) / (md_file.stem + ".html")
        html_file.write_text(html, encoding="utf-8")
        return _convert(html_file, output_pdf, "pdf", "pdf", timeout)


def convert_to_docx(input_file: Path, output_docx: Path, timeout: float | None = None) -> Path:
    """Convert a legacy .doc / .hwp / .hwpx (or other word format) to .docx via
    LibreOffice, so it can flow through the normal DOCX redaction pipeline."""
    # "docx:MS Word 2007 XML" pins the exact OOXML filter.
    return _convert(input_file, output_docx, "docx:MS Word 2007 XML", "docx", timeout)
