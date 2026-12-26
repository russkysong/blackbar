"""Ordered PDF-proof backends so Office review does not depend on one soffice spawn.

Tried locally on this Mac (Hangul + Latin extractable): dxpdf, LibreOffice
one-shot, LaunchServices LibreOffice, Chromium HTML print, WeasyPrint with
Homebrew GLib, Pandoc XeLaTeX/LuaLaTeX, Pages AppleScript, and native
PyMuPDF. Word AppleScript/JXA timed out. pydocx-pdf dropped Hangul. CUPS,
qlmanage, Docker/Gotenberg, and unoserver did not produce a usable PDF.

On macOS, app-backed converters (including Python.app workers) are skipped
unless REDACTOR_PROOF_APP_CONVERTERS is enabled. GUI suites also require
REDACTOR_PROOF_GUI.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from redactor.config import get_settings
from redactor.office import convert as convert_mod
from redactor.parts.store import site_folders

_CHROMIUM_CANDIDATES = (
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)
_HTML_SUFFIXES = {".html", ".htm", ".md", ".markdown", ".docx"}
_PANDOC_SUFFIXES = {".docx", ".html", ".htm", ".md", ".markdown"}
_CHROMIUM_PRINT_TIMEOUT = 20.0
_PROOF_PROCESS_TIMEOUT = 60.0
_PANDOC_TIMEOUT = 90.0
_DXPDF_TIMEOUT = 30.0
_PROOF_POLL_SECONDS = 0.1
_DXPDF_WORKER = (
    "import sys; sys.path.extend(sys.argv[3:]); "
    "import dxpdf; dxpdf.convert_file(sys.argv[1], sys.argv[2])"
)
# python.org's macOS installer is Python.app. abort() in that process pops
# Crash Reporter. This per-process guard is best effort: it has not been
# proven to suppress native abort dialogs. Child isolation protects the
# parent, not the user from an OS crash sheet.
_ABORT_GUARD = (
    "from redactor.office.macos_crash import silence_helper_crash_dialog; "
    "silence_helper_crash_dialog(); "
    "import os as _bb_os, signal as _bb_sig; "
    "_bb_sig.signal(_bb_sig.SIGABRT, lambda *_: _bb_os._exit(134)); "
)


def _spawn_allowed() -> bool:
    return not convert_mod._macos_sandboxed()


def _gui_proofs_enabled() -> bool:
    return get_settings().proof_gui


def _chromium_bin() -> str | None:
    configured = get_settings().chromium_bin.strip()
    if configured:
        return configured if Path(configured).is_file() else shutil.which(configured)
    for path in _CHROMIUM_CANDIDATES:
        if Path(path).is_file():
            return path
    for name in ("chromium", "google-chrome", "google-chrome-stable", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _weasyprint_bin() -> str | None:
    return shutil.which("weasyprint")


def _weasyprint_env() -> dict[str, str]:
    env = os.environ.copy()
    brew_lib = Path("/opt/homebrew/lib")
    if brew_lib.is_dir():
        current = env.get("DYLD_FALLBACK_LIBRARY_PATH", "")
        env["DYLD_FALLBACK_LIBRARY_PATH"] = (
            f"{brew_lib}:{current}" if current else str(brew_lib)
        )
        gi = brew_lib / "girepository-1.0"
        if gi.is_dir():
            gi_current = env.get("GI_TYPELIB_PATH", "")
            env["GI_TYPELIB_PATH"] = f"{gi}:{gi_current}" if gi_current else str(gi)
    return env


def _can_build_html(source: Path) -> bool:
    suffix = source.suffix.lower()
    if suffix in {".html", ".htm", ".md", ".markdown"}:
        return True
    if suffix == ".docx":
        return shutil.which("textutil") is not None or shutil.which("pandoc") is not None
    return False


def _pdf_ready(path: Path) -> bool:
    """A PDF header alone can be an incomplete or unusable converter output."""
    import fitz

    try:
        with fitz.open(path) as doc:
            if not doc.is_pdf or doc.needs_pass or doc.is_repaired or not len(doc):
                return False
            has_content = False
            for page in doc:
                # Visit every page before accepting the artifact. Blank proof
                # documents make absence-only redaction verification vacuous.
                if page.get_text().strip() or page.get_images() or page.get_drawings():
                    has_content = True
            return has_content and not doc.is_repaired
    except (OSError, RuntimeError, ValueError):
        return False


def _require_pdf(path: Path, name: str) -> Path:
    if not _pdf_ready(path):
        raise convert_mod.ConversionError(f"{name} produced no usable PDF (missing, invalid, or blank)")
    return path


def _compact_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _paragraphs_plain_text(el) -> str:
    paras: list[str] = []
    for node in el.iter():
        if _local_tag(node.tag) != "p":
            continue
        runs = "".join(
            (child.text or "") for child in node.iter() if _local_tag(child.tag) == "t"
        )
        if runs.strip():
            paras.append(runs.strip())
    return " ".join(paras)


def _stat_sig(path: Path) -> tuple[int, int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _fresh_pdf(path: Path | None, preexisting: tuple[int, int, int] | None) -> bool:
    if path is None or not _pdf_ready(path):
        return False
    sig = _stat_sig(path)
    if sig is None:
        return False
    if preexisting is not None and sig == preexisting:
        return False
    return True


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _attr_local(el, name: str) -> str:
    for key, value in el.attrib.items():
        if key.rsplit("}", 1)[-1] == name:
            return value
    return ""


_NOTE_CONTENT_MARKERS = ("footnotes+xml", "endnotes+xml")
_NOTE_REL_SUFFIXES = ("/footnotes", "/endnotes")
_SKIP_NOTE_TYPES = {"separator", "continuationseparator"}


def _docx_note_texts(path: Path) -> list[str]:
    from redactor.office.media import resolve_opc_target

    texts: list[str] = []
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        zip_names = {name.replace("\\", "/"): name for name in names}
        parts: set[str] = set()
        try:
            types_root = ET.fromstring(z.read("[Content_Types].xml"))
        except (KeyError, ET.ParseError):
            types_root = None
        if types_root is not None:
            for el in types_root.iter():
                if _local_tag(el.tag) != "Override":
                    continue
                content_type = (el.attrib.get("ContentType") or "").lower()
                if any(marker in content_type for marker in _NOTE_CONTENT_MARKERS):
                    parts.add((el.attrib.get("PartName") or "").replace("\\", "/").lstrip("/"))
        for name in names:
            rels_path = name.replace("\\", "/")
            if not rels_path.endswith(".rels"):
                continue
            try:
                rels = ET.fromstring(z.read(name))
            except ET.ParseError:
                continue
            for el in rels.iter():
                if _local_tag(el.tag) != "Relationship":
                    continue
                reltype = (el.attrib.get("Type") or "").lower()
                if not any(reltype.endswith(suffix) for suffix in _NOTE_REL_SUFFIXES):
                    continue
                resolved = resolve_opc_target(rels_path, el.attrib.get("Target") or "")
                if resolved:
                    parts.add(resolved)
        for part in parts:
            zip_name = zip_names.get(part)
            if zip_name is None:
                continue
            try:
                note_root = ET.fromstring(z.read(zip_name))
            except (KeyError, ET.ParseError):
                continue
            for el in note_root.iter():
                if _local_tag(el.tag) not in ("footnote", "endnote"):
                    continue
                if _attr_local(el, "type").lower() in _SKIP_NOTE_TYPES:
                    continue
                text = _paragraphs_plain_text(el).strip()
                if text:
                    texts.append(text)
    return texts


def _docx_non_note_text(path: Path) -> str:
    note_parts = {name.replace("\\", "/").lower() for name in _docx_note_part_names(path)}
    chunks: list[str] = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            lower = name.replace("\\", "/").lower()
            if not lower.startswith("word/") or not lower.endswith(".xml"):
                continue
            if "/_rels/" in lower or lower in note_parts:
                continue
            try:
                root = ET.fromstring(z.read(name))
            except ET.ParseError:
                continue
            text = _paragraphs_plain_text(root)
            if text:
                chunks.append(text)
    return " ".join(chunks)


def _docx_note_part_names(path: Path) -> set[str]:
    from redactor.office.media import resolve_opc_target

    parts: set[str] = set()
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        try:
            types_root = ET.fromstring(z.read("[Content_Types].xml"))
        except (KeyError, ET.ParseError):
            types_root = None
        if types_root is not None:
            for el in types_root.iter():
                if _local_tag(el.tag) != "Override":
                    continue
                content_type = (el.attrib.get("ContentType") or "").lower()
                if any(marker in content_type for marker in _NOTE_CONTENT_MARKERS):
                    parts.add((el.attrib.get("PartName") or "").replace("\\", "/").lstrip("/"))
        for name in names:
            rels_path = name.replace("\\", "/")
            if not rels_path.endswith(".rels"):
                continue
            try:
                rels = ET.fromstring(z.read(name))
            except ET.ParseError:
                continue
            for el in rels.iter():
                if _local_tag(el.tag) != "Relationship":
                    continue
                reltype = (el.attrib.get("Type") or "").lower()
                if not any(reltype.endswith(suffix) for suffix in _NOTE_REL_SUFFIXES):
                    continue
                resolved = resolve_opc_target(rels_path, el.attrib.get("Target") or "")
                if resolved:
                    parts.add(resolved)
    return parts


def _require_docx_notes_in_proof(source: Path, dest: Path) -> None:
    if source.suffix.lower() != ".docx":
        return
    notes = [_compact_text(note) for note in _docx_note_texts(source)]
    notes = [note for note in notes if note]
    if not notes:
        return
    import fitz

    with fitz.open(dest) as doc:
        proof = _compact_text(" ".join(page.get_text() for page in doc))
    body = _compact_text(_docx_non_note_text(source))
    needed = Counter(notes)
    missing = []
    for text, count in needed.items():
        if proof.count(text) < body.count(text) + count:
            missing.append(text)
    if missing:
        raise convert_mod.ConversionError("proof omitted document notes")


def _pptx_slide_hidden(slide) -> bool:
    for key, value in slide._element.attrib.items():
        if key.rsplit("}", 1)[-1] == "show" and str(value).strip() == "0":
            return True
    return False


def _pptx_shape_chunks(shape) -> list[str]:
    chunks: list[str] = []
    if shape.has_text_frame:
        chunks.append(shape.text_frame.text)
    if shape.has_table:
        for row in shape.table.rows:
            for cell in row.cells:
                chunks.append(cell.text_frame.text)
    return chunks


def _pptx_note_texts(path: Path) -> list[str]:
    from pptx import Presentation

    texts: list[str] = []
    prs = Presentation(str(path))
    for slide in prs.slides:
        if not slide.has_notes_slide:
            continue
        for shape in slide.notes_slide.shapes:
            for chunk in _pptx_shape_chunks(shape):
                text = _compact_text(chunk)
                if text:
                    texts.append(text)
    return texts


def _pptx_slide_texts(path: Path, *, hidden: bool) -> list[str]:
    from pptx import Presentation

    texts: list[str] = []
    prs = Presentation(str(path))
    for slide in prs.slides:
        if _pptx_slide_hidden(slide) != hidden:
            continue
        for shape in slide.shapes:
            for chunk in _pptx_shape_chunks(shape):
                text = _compact_text(chunk)
                if text:
                    texts.append(text)
    return texts


def _pptx_slide_text(path: Path) -> str:
    return _compact_text(
        " ".join(_pptx_slide_texts(path, hidden=False) + _pptx_slide_texts(path, hidden=True))
    )


def _require_pptx_notes_in_proof(source: Path, dest: Path) -> None:
    if source.suffix.lower() != ".pptx":
        return
    notes = [note for note in _pptx_note_texts(source) if note]
    if not notes:
        return
    import fitz

    with fitz.open(dest) as doc:
        proof = _compact_text(" ".join(page.get_text() for page in doc))
    slides = _pptx_slide_text(source)
    missing = []
    for text, count in Counter(notes).items():
        if proof.count(text) < slides.count(text) + count:
            missing.append(text)
    if missing:
        raise convert_mod.ConversionError("proof omitted speaker notes")


def _xlsx_cell_texts(path: Path, *, hidden: bool) -> list[str]:
    from openpyxl import load_workbook
    from redactor.office.xlsx import _cell_text

    texts: list[str] = []
    wb = load_workbook(str(path))
    for ws in wb.worksheets:
        is_hidden = (ws.sheet_state or "visible").lower() != "visible"
        if is_hidden != hidden:
            continue
        for row in ws.iter_rows():
            for cell in row:
                text = _compact_text(_cell_text(cell.value))
                if text:
                    texts.append(text)
    return texts


def _require_xlsx_cells_in_proof(source: Path, dest: Path) -> None:
    if source.suffix.lower() != ".xlsx":
        return
    cells = [
        text
        for text in _xlsx_cell_texts(source, hidden=False) + _xlsx_cell_texts(source, hidden=True)
        if text
    ]
    if not cells:
        return
    import fitz

    with fitz.open(dest) as doc:
        proof = _compact_text("\n".join(page.get_text() for page in doc))
    missing = []
    for text, count in Counter(cells).items():
        if proof.count(text) < count:
            missing.append(text)
    if not missing:
        return
    # CoreText can drop Hangul spaces; never join proof text or reuse a cell match.
    needed = Counter(re.sub(r"(?<=[가-힣])\s+(?=[가-힣])", "", text) for text in cells)
    remaining = proof
    for text, count in sorted(needed.items(), key=lambda item: len(item[0]), reverse=True):
        pattern = re.compile(r"(?<!\w)" + re.escape(text) + r"(?!\w)")
        if len(list(pattern.finditer(remaining))) < count:
            raise convert_mod.ConversionError("proof omitted spreadsheet text")
        remaining = pattern.sub(lambda _match: "\0", remaining, count=count)


def _require_pptx_hidden_slides_in_proof(source: Path, dest: Path) -> None:
    if source.suffix.lower() != ".pptx":
        return
    hidden = [text for text in _pptx_slide_texts(source, hidden=True) if text]
    if not hidden:
        return
    import fitz

    with fitz.open(dest) as doc:
        proof = _compact_text(" ".join(page.get_text() for page in doc))
    visible = " ".join(_pptx_slide_texts(source, hidden=False))
    missing = []
    for text, count in Counter(hidden).items():
        if proof.count(text) < visible.count(text) + count:
            missing.append(text)
    if missing:
        raise convert_mod.ConversionError("proof omitted hidden slide text")


def _require_hwpx_text_in_proof(source: Path, dest: Path) -> None:
    """Every HWPX paragraph must appear in the proof (cells, notes, memos too).

    Whitespace is ignored on both sides: Korean lines wrap mid-word in a PDF.
    NFKC on both sides: fonts map compatibility jamo (the Hangul middle dot
    U+318D) to their conjoining form in the text layer. Private-use symbols
    are drawn as [U+XXXX] codes, so they are expected in that form.
    """
    if source.suffix.lower() != ".hwpx":
        return
    import unicodedata

    from redactor.hwpx.document import proof_safe_text, read_hwpx_text
    import fitz

    def compact(text: str) -> str:
        return "".join(unicodedata.normalize("NFKC", text).split())

    with fitz.open(dest) as doc:
        proof = compact("".join(page.get_text() for page in doc))
    needed = Counter(
        c for line in proof_safe_text(read_hwpx_text(source)).splitlines() if (c := compact(line))
    )
    if any(proof.count(text) < count for text, count in needed.items()):
        raise convert_mod.ConversionError("proof omitted source text")


def _require_source_text_in_proof(source: Path, dest: Path) -> None:
    _require_docx_notes_in_proof(source, dest)
    _require_pptx_notes_in_proof(source, dest)
    _require_pptx_hidden_slides_in_proof(source, dest)
    _require_xlsx_cells_in_proof(source, dest)
    _require_hwpx_text_in_proof(source, dest)
    suffix = source.suffix.lower()
    if suffix not in {".html", ".htm"}:
        return
    from redactor.office.registry import get_format

    expected = get_format("html").read_text(source)
    import fitz

    with fitz.open(dest) as doc:
        proof = _compact_text(" ".join(page.get_text() for page in doc))
    needed = Counter(
        compact
        for line in expected.splitlines()
        if (compact := _compact_text(line))
    )
    missing = [text for text, count in needed.items() if proof.count(text) < count]
    if missing:
        raise convert_mod.ConversionError("proof omitted source text")


def _proof_contains_source(source: Path | None, dest: Path) -> bool:
    if source is None:
        return True
    try:
        _require_source_text_in_proof(source, dest)
        return True
    except (convert_mod.ConversionError, OSError, RuntimeError, ValueError):
        return False


def _kill_process_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass


def _kill_cmdline_matches(needle: str | None) -> None:
    """Kill leftover Chromium helpers that outlive the process group.

    ``open -W -n -a Chromium.app`` starts the browser outside the Python
    process group. Killing ``open`` then leaves Chromium running until the
    next convert, or until Crash Reporter holds the wait.
    """
    if not needle:
        return
    mine = {os.getpid(), os.getppid()}
    for pid, cmd in _list_pid_commands():
        if pid in mine or needle not in cmd:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            continue


def _list_pid_commands() -> list[tuple[int, str]]:
    # "ww" = unlimited width (procps and BSD/macOS ps). Without it ps cuts the
    # command column to $COLUMNS, and GNU readline (imported by pytest/pdb or a
    # REPL) exports COLUMNS=80 when there is no terminal, so a long profile
    # path at the end of a helper's command line never matched kill_needle.
    try:
        listed = subprocess.run(
            ["ps", "-axww", "-o", "pid=,command="],
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return []
    rows: list[tuple[int, str]] = []
    for line in listed.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        pid_s, sep, cmd = stripped.partition(" ")
        if not sep:
            continue
        try:
            pid = int(pid_s)
        except ValueError:
            continue
        rows.append((pid, cmd))
    return rows


def _guard_python_dash_c(argv: list[str]) -> list[str]:
    """Install the best-effort per-process guard before a Python worker runs."""
    if len(argv) < 3 or argv[1] != "-c":
        return argv
    if "python" not in Path(argv[0]).name.lower():
        return argv
    if "silence_helper_crash_dialog" in argv[2]:
        return argv
    return [argv[0], "-c", _ABORT_GUARD + argv[2], *argv[3:]]


def _run_proof_process(
    argv: list[str],
    timeout: float,
    env: dict[str, str] | None = None,
    kill_needle: str | None = None,
    output_pdf: Path | None = None,
    source: Path | None = None,
) -> subprocess.CompletedProcess:
    """Wait for completion; a fresh PDF never rescues a timeout or failed exit.

    Detached LaunchServices launchers return before the PDF, so their fresh
    output must also pass validation within the original deadline.
    """
    argv = _guard_python_dash_c(argv)
    preexisting = _stat_sig(output_pdf) if output_pdf is not None else None
    proc = subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
        env=env,
    )
    deadline = time.monotonic() + timeout
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        if proc.returncode == 0 and _is_detached_launcher(argv) and output_pdf is not None:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(argv, timeout)
                ready = _fresh_pdf(output_pdf, preexisting)
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(argv, timeout)
                if ready and _proof_contains_source(source, output_pdf):
                    break
                time.sleep(min(_PROOF_POLL_SECONDS, remaining))
        return subprocess.CompletedProcess(argv, proc.returncode, stdout, stderr)
    except subprocess.TimeoutExpired as exc:
        _kill_process_group(proc)
        _kill_cmdline_matches(kill_needle)
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass
        raise convert_mod.ConversionError(f"timed out after {timeout}s") from exc
    finally:
        _kill_cmdline_matches(kill_needle)


def _macos_app_bundle(binary: str) -> Path | None:
    path = Path(binary)
    for parent in path.parents:
        if parent.suffix == ".app":
            return parent
    return None


def _is_detached_launcher(argv: list[str]) -> bool:
    return bool(argv) and Path(argv[0]).name == "open" and "-W" not in argv


def _chromium_print_argv(
    binary: str,
    html: Path,
    dest: Path,
    profile: Path | None = None,
) -> list[str]:
    profile = Path(profile) if profile is not None else Path(tempfile.gettempdir()) / "blackbar-chrome-profile"
    crash_dir = profile / "crashes"
    return [
        binary,
        "--headless",
        f"--user-data-dir={profile}",
        f"--crash-dumps-dir={crash_dir}",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-sync",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-features=Translate,BackForwardCache",
        "--disable-javascript",
        "--blink-settings=javascriptEnabled=false",
        "--disable-breakpad",
        "--disable-crash-reporter",
        "--host-resolver-rules=MAP * ~NOTFOUND",
        "--no-pdf-header-footer",
        f"--print-to-pdf={dest}",
        str(html),
    ]


def _chromium_spawn_argv(
    binary: str,
    html: Path,
    dest: Path,
    profile: Path | None = None,
    platform: str | None = None,
) -> list[str]:
    """Launch a .app Chromium via LaunchServices, never as a raw GUI binary.

    Popen of Contents/MacOS/Chromium calls TransformProcessType and SIGABRTs,
    which is the "Chromium quit unexpectedly" sheet. ``open -W`` then waits
    through Crash Reporter. ``open -n -g`` starts the app and returns; the
    caller waits for the PDF and kills leftovers by user-data-dir.
    """
    inner = _chromium_print_argv(binary, html, dest, profile)
    app = _macos_app_bundle(binary)
    if (platform or sys.platform) == "darwin" and app is not None:
        return ["/usr/bin/open", "-n", "-g", "-a", str(app), "--args", *inner[1:]]
    return inner


def _docx_layout_for(source: Path):
    suffix = source.suffix.lower()
    if suffix == ".hwpx":
        from redactor.hwpx.to_docx import hwpx_to_docx

        return hwpx_to_docx
    if suffix in (".xlsx", ".pptx"):
        from redactor.office.layout_docx import LAYOUTS

        return LAYOUTS[suffix]
    return None


class DxpdfBackend:
    name = "dxpdf"

    def available(self, source: Path) -> bool:
        suffix = source.suffix.lower()
        if suffix not in (".docx", ".hwpx", ".xlsx", ".pptx"):
            return False
        if not (
            convert_mod._app_converter_allowed(sys.executable)
            and importlib.util.find_spec("dxpdf") is not None
        ):
            return False
        if suffix in (".xlsx", ".pptx"):
            # LibreOffice draws slides and sheets faithfully; the DOCX layout
            # is the fallback for machines where it cannot run.
            return not convert_mod.soffice_status()[0]
        return True

    def convert(self, source: Path, dest: Path, timeout: float | None = None) -> Path:
        convert_mod._require_app_converter_allowed(sys.executable)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.unlink(missing_ok=True)
        layout_fn = _docx_layout_for(source)
        if layout_fn is not None:
            # HWPX / XLSX / PPTX are laid out as a throwaway DOCX for drawing
            # only; the source-text checks below still run on the source.
            from redactor.office.media import is_raster_media, list_unrendered_visuals

            undrawable = [v for v in list_unrendered_visuals(source) if not is_raster_media(v)]
            if undrawable:
                raise convert_mod.ConversionError(
                    f"layout proof cannot draw {len(undrawable)} chart(s) or drawing(s)"
                )
            with tempfile.TemporaryDirectory(prefix="blackbar_layout_", dir=dest.parent) as tmp:
                layout = layout_fn(source, Path(tmp) / "layout.docx")
                self._draw(layout, dest, timeout)
        else:
            self._draw(source, dest, timeout)
        _require_pdf(dest, self.name)
        _require_source_text_in_proof(source, dest)
        return dest

    def _draw(self, source: Path, dest: Path, timeout: float | None) -> None:
        argv = [
            sys.executable,
            "-c",
            _DXPDF_WORKER,
            str(source),
            str(dest),
            *site_folders(),
        ]
        proc = _run_proof_process(argv, timeout or _DXPDF_TIMEOUT)
        if proc.returncode != 0:
            raise convert_mod.ConversionError(
                proc.stderr.strip()
                or proc.stdout.strip()
                or f"dxpdf exit {proc.returncode}"
            )


class LibreOfficeBackend:
    name = "libreoffice"

    def available(self, source: Path) -> bool:
        return _spawn_allowed() and convert_mod.soffice_available()

    def convert(self, source: Path, dest: Path, timeout: float | None = None) -> Path:
        if source.suffix.lower() in {".md", ".markdown"}:
            result = convert_mod._convert_md_to_pdf(source, dest, timeout)
        else:
            result = convert_mod._convert(source, dest, "pdf", "pdf", timeout)
        _require_pdf(result, self.name)
        _require_source_text_in_proof(source, result)
        return result


class ChromiumHtmlBackend:
    name = "chromium-html"

    def available(self, source: Path) -> bool:
        binary = _chromium_bin()
        return (
            _spawn_allowed()
            and source.suffix.lower() in _HTML_SUFFIXES
            and binary is not None
            and convert_mod._app_converter_allowed(binary)
            and _can_build_html(source)
        )

    def convert(self, source: Path, dest: Path, timeout: float | None = None) -> Path:
        binary = _chromium_bin()
        if binary is None:
            raise convert_mod.ConversionError("Chromium/Chrome not found")
        convert_mod._require_app_converter_allowed(binary)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.unlink(missing_ok=True)
        limit = timeout or _CHROMIUM_PRINT_TIMEOUT
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            html = _html_intermediate(source, tmp_path)
            profile = tmp_path / "chrome-profile"
            rendered = tmp_path / "printed.pdf"
            argv = _chromium_spawn_argv(binary, html, rendered, profile)
            try:
                proc = _run_proof_process(
                    argv,
                    limit,
                    kill_needle=str(profile),
                    output_pdf=rendered,
                    source=source,
                )
            except subprocess.TimeoutExpired as exc:
                raise convert_mod.ConversionError(f"timed out after {limit}s") from exc
            finally:
                _kill_cmdline_matches(str(profile))
            if proc.returncode != 0:
                raise convert_mod.ConversionError(
                    proc.stderr.strip() or proc.stdout.strip() or f"chromium exit {proc.returncode}"
                )
            _require_pdf(rendered, self.name)
            _require_source_text_in_proof(source, rendered)
            shutil.copyfile(rendered, dest)
        return dest


class WeasyprintHtmlBackend:
    name = "weasyprint-html"

    def available(self, source: Path) -> bool:
        binary = _weasyprint_bin()
        return (
            _spawn_allowed()
            and source.suffix.lower() in _HTML_SUFFIXES
            and binary is not None
            and convert_mod._app_converter_allowed(binary)
            and _can_build_html(source)
        )

    def convert(self, source: Path, dest: Path, timeout: float | None = None) -> Path:
        binary = _weasyprint_bin()
        if binary is None:
            raise convert_mod.ConversionError("weasyprint not found")
        convert_mod._require_app_converter_allowed(binary)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            html = _html_intermediate(source, Path(tmp))
            proc = _run_proof_process(
                [binary, str(html), str(dest)],
                timeout or _PROOF_PROCESS_TIMEOUT,
                env=_weasyprint_env(),
            )
            if proc.returncode != 0:
                raise convert_mod.ConversionError(
                    proc.stderr.strip() or proc.stdout.strip() or f"weasyprint exit {proc.returncode}"
                )
        return _require_pdf(dest, self.name)


class PandocXelatexBackend:
    name = "pandoc-xelatex"

    def available(self, source: Path) -> bool:
        return (
            _spawn_allowed()
            and source.suffix.lower() in _PANDOC_SUFFIXES
            and shutil.which("pandoc") is not None
            and (shutil.which("xelatex") is not None or shutil.which("lualatex") is not None)
        )

    def convert(self, source: Path, dest: Path, timeout: float | None = None) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        errors: list[str] = []
        engines = [name for name in ("xelatex", "lualatex") if shutil.which(name)]
        for engine in engines:
            argv = ["pandoc", str(source), "-o", str(dest), f"--pdf-engine={engine}"]
            if sys.platform == "darwin":
                argv.extend(["-V", "mainfont=Apple SD Gothic Neo"])
            proc = _run_proof_process(argv, timeout or _PANDOC_TIMEOUT)
            if proc.returncode == 0:
                return _require_pdf(dest, self.name)
            errors.append(
                proc.stderr.strip() or proc.stdout.strip() or f"{engine} exit {proc.returncode}"
            )
        raise convert_mod.ConversionError(" | ".join(errors) or "pandoc PDF engine missing")


class NativeBackend:
    name = "native"

    def available(self, source: Path) -> bool:
        return source.suffix.lower() in convert_mod._NATIVE_PROOF_KINDS

    def convert(self, source: Path, dest: Path, timeout: float | None = None) -> Path:
        return convert_mod.write_native_proof_from_source(source, dest)


class PagesGuiBackend:
    name = "pages-gui"

    def available(self, source: Path) -> bool:
        return (
            _gui_proofs_enabled()
            and _spawn_allowed()
            and sys.platform == "darwin"
            and source.suffix.lower() in {".docx", ".doc"}
            and Path("/Applications/Pages.app").is_dir()
        )

    def convert(self, source: Path, dest: Path, timeout: float | None = None) -> Path:
        convert_mod._require_app_converter_allowed(
            "/Applications/Pages.app/Contents/MacOS/Pages"
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        script = (
            f'tell application "Pages"\n'
            f'  set theDoc to open POSIX file "{source}"\n'
            f'  delay 1\n'
            f'  export theDoc to POSIX file "{dest}" as PDF\n'
            f'  close theDoc saving no\n'
            f'end tell\n'
        )
        proc = _run_proof_process(
            ["osascript", "-e", script],
            timeout or _PANDOC_TIMEOUT,
        )
        if proc.returncode != 0:
            raise convert_mod.ConversionError(proc.stderr.strip() or "Pages export failed")
        return _require_pdf(dest, self.name)


def _html_intermediate(source: Path, tmp: Path) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower()
    html = tmp / f"{source.stem}.html"
    if suffix in {".html", ".htm"}:
        html.write_bytes(source.read_bytes())
    elif suffix in {".md", ".markdown"}:
        from redactor.web.md_doc import md_to_html

        html.write_text(md_to_html(source.read_text(encoding="utf-8")), encoding="utf-8")
    elif suffix == ".docx":
        built = False
        if sys.platform == "darwin" and shutil.which("textutil"):
            proc = _run_proof_process(
                ["textutil", "-convert", "html", str(source), "-output", str(html)],
                timeout=30,
            )
            built = proc.returncode == 0 and html.is_file()
        if not built and shutil.which("pandoc"):
            proc = _run_proof_process(
                ["pandoc", str(source), "-o", str(html), "-t", "html5", "--standalone"],
                timeout=30,
            )
            built = proc.returncode == 0 and html.is_file()
        if not built:
            raise convert_mod.ConversionError("could not build HTML for Chromium print")
    else:
        raise convert_mod.ConversionError(f"no HTML intermediate for {suffix}")
    from redactor.web.html_doc import harden_html

    harden_html(html)
    return html


def _configured_backend_names() -> list[str]:
    settings = get_settings()
    names = list(settings.proof_backends)
    if settings.proof_gui and "pages-gui" not in names:
        if "native" in names:
            names.insert(names.index("native"), "pages-gui")
        else:
            names.append("pages-gui")
    return names


def iter_proof_backends(source: Path):
    source = Path(source)
    registry = {
        "dxpdf": DxpdfBackend,
        "libreoffice": LibreOfficeBackend,
        "chromium-html": ChromiumHtmlBackend,
        "weasyprint-html": WeasyprintHtmlBackend,
        "pandoc-xelatex": PandocXelatexBackend,
        "pages-gui": PagesGuiBackend,
        "native": NativeBackend,
    }
    for name in _configured_backend_names():
        cls = registry.get(name)
        if cls is None:
            continue
        yield cls()


def convert_with_backends(
    input_file: Path, output_pdf: Path, timeout: float | None = None
) -> Path:
    input_file = Path(input_file)
    output_pdf = Path(output_pdf)
    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for backend in iter_proof_backends(input_file):
        if not backend.available(input_file):
            continue
        try:
            # Each attempt owns a fresh destination. Neither a previous export
            # nor a failed renderer's partial output can satisfy the next one.
            with tempfile.TemporaryDirectory(prefix="blackbar_proof_", dir=output_pdf.parent) as tmp:
                attempt = Path(tmp) / "proof.pdf"
                backend.convert(input_file, attempt, timeout)
                _require_pdf(attempt, backend.name)
                if backend.name == "native":
                    from redactor.office.registry import get_format

                    kind = convert_mod._NATIVE_PROOF_KINDS[input_file.suffix.lower()]
                    convert_mod.verify_native_proof_text(get_format(kind).read_text(input_file), attempt)
                else:
                    _require_source_text_in_proof(input_file, attempt)
                attempt.replace(output_pdf)
            return output_pdf
        except convert_mod.ConversionError as exc:
            errors.append(f"{backend.name}: {exc}")
        except (subprocess.TimeoutExpired, TimeoutError) as exc:
            errors.append(f"{backend.name}: {exc}")
        except OSError as exc:
            errors.append(f"{backend.name}: {exc}")
    suffix = input_file.suffix
    if errors:
        raise convert_mod.ConversionError(
            "No PDF proof backend succeeded. " + " | ".join(errors)
        )
    raise convert_mod.ConversionError(
        f"Cannot build a native PDF proof for {suffix}; "
        "LibreOffice is required for this format."
    )
