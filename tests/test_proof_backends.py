"""PDF-proof backend chain: try every local-safe converter before native text."""

import stat
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest
from docx import Document

from redactor.config import Settings, get_settings
from redactor.office import convert
from redactor.office import proof_backends as pb


def _docx(path: Path, text: str = "Party A agrees to pay.") -> Path:
    doc = Document()
    doc.add_paragraph(text)
    doc.save(path)
    return path


def test_proof_settings_default_to_recommended_chain(monkeypatch):
    monkeypatch.delenv("REDACTOR_PROOF_BACKENDS", raising=False)
    monkeypatch.delenv("REDACTOR_PROOF_GUI", raising=False)
    get_settings.cache_clear()
    settings = Settings()
    assert settings.proof_backends == [
        "dxpdf",
        "libreoffice",
        "chromium-html",
        "weasyprint-html",
        "pandoc-xelatex",
        "native",
    ]
    assert settings.proof_gui is False


def test_iter_proof_backends_follows_settings_order(monkeypatch, tmp_path):
    get_settings.cache_clear()
    monkeypatch.setattr(
        pb,
        "get_settings",
        lambda: Settings(proof_backends=["native", "dxpdf"], proof_gui=False),
    )
    src = _docx(tmp_path / "memo.docx")
    assert [backend.name for backend in pb.iter_proof_backends(src)] == ["native", "dxpdf"]
    get_settings.cache_clear()


def test_proof_gui_inserts_pages_before_native(monkeypatch, tmp_path):
    get_settings.cache_clear()
    monkeypatch.setattr(pb, "get_settings", lambda: Settings(proof_gui=True))
    src = _docx(tmp_path / "memo.docx")
    names = [backend.name for backend in pb.iter_proof_backends(src)]
    assert "pages-gui" in names
    assert names.index("pages-gui") < names.index("native")
    get_settings.cache_clear()


def test_proof_backends_env_csv(monkeypatch):
    monkeypatch.setenv("REDACTOR_PROOF_BACKENDS", "dxpdf,native")
    get_settings.cache_clear()
    assert Settings().proof_backends == ["dxpdf", "native"]
    get_settings.cache_clear()


def test_convert_to_pdf_tries_next_backend_when_first_fails(monkeypatch, tmp_path):
    class Boom:
        name = "boom"

        def available(self, _source: Path) -> bool:
            return True

        def convert(self, _source: Path, _dest: Path, timeout=None):
            raise convert.ConversionError("boom failed")

    class Ok:
        name = "ok"

        def available(self, _source: Path) -> bool:
            return True

        def convert(self, _source: Path, dest: Path, timeout=None):
            convert.write_native_proof_pdf("Party A agrees to pay.", dest)
            return dest

    monkeypatch.setattr(pb, "iter_proof_backends", lambda _path: [Boom(), Ok()])
    src = _docx(tmp_path / "memo.docx")
    out = tmp_path / "memo.pdf"
    convert.convert_to_pdf(src, out)
    assert out.read_bytes().startswith(b"%PDF")


def test_sandboxed_chain_skips_spawn_backends(monkeypatch, tmp_path):
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: True)
    src = _docx(tmp_path / "memo.docx")
    names = [backend.name for backend in pb.iter_proof_backends(src) if backend.available(src)]
    assert "libreoffice" not in names
    assert "chromium-html" not in names
    assert "pandoc-xelatex" not in names
    assert "weasyprint-html" not in names
    assert "native" in names


def test_weasyprint_backend_skipped_when_sandboxed(monkeypatch, tmp_path):
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: True)
    monkeypatch.setattr(
        pb.shutil,
        "which",
        lambda name: "/usr/bin/weasyprint" if name == "weasyprint" else None,
    )
    src = _docx(tmp_path / "memo.docx")
    assert pb.WeasyprintHtmlBackend().available(src) is False


def test_legacy_doc_has_no_in_process_proof_backend(monkeypatch, tmp_path):
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: True)
    monkeypatch.setattr(convert, "soffice_available", lambda: False)
    src = tmp_path / "memo.doc"
    src.write_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 32)
    names = [backend.name for backend in pb.iter_proof_backends(src) if backend.available(src)]
    assert names == []


def test_dxpdf_converts_hangul_docx_without_soffice(monkeypatch, tmp_path):
    import importlib.util

    import pytest

    if importlib.util.find_spec("dxpdf") is None:
        pytest.skip("dxpdf not installed")
    if not pb.DxpdfBackend().available(Path("probe.docx")):
        pytest.skip("app-backed dxpdf requires explicit opt-in")

    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: True)
    monkeypatch.setattr(convert, "soffice_available", lambda: False)
    src = _docx(tmp_path / "korean.docx", "성명: 김민준 Party A agrees to pay.")
    out = tmp_path / "korean.pdf"
    pb.DxpdfBackend().convert(src, out)
    import fitz

    with fitz.open(out) as doc:
        text = "".join(page.get_text() for page in doc)
    assert "김민준" in text
    assert "Party A agrees to pay." in text


def test_timeout_and_library_errors_fall_through_to_next_backend(monkeypatch, tmp_path):
    """Process timeouts and library ValueError must not abort the chain."""
    attempted: list[str] = []

    class TimesOut:
        name = "chromium-html"

        def available(self, _source: Path) -> bool:
            return True

        def convert(self, _source: Path, _dest: Path, timeout=None):
            attempted.append(self.name)
            raise subprocess.TimeoutExpired(cmd=["chromium"], timeout=1)

    class Ok:
        name = "native"

        def available(self, _source: Path) -> bool:
            return True

        def convert(self, _source: Path, dest: Path, timeout=None):
            attempted.append(self.name)
            convert.write_native_proof_pdf("Party A agrees to pay.", dest)
            return dest

    class DxpdfBoom:
        name = "dxpdf"

        def available(self, _source: Path) -> bool:
            return True

        def convert(self, _source: Path, _dest: Path, timeout=None):
            attempted.append("dxpdf")
            raise convert.ConversionError("dxpdf failed")

    monkeypatch.setattr(
        pb, "iter_proof_backends", lambda _path: [TimesOut(), DxpdfBoom(), Ok()]
    )
    src = _docx(tmp_path / "memo.docx")
    out = tmp_path / "memo.pdf"
    convert.convert_to_pdf(src, out)
    assert out.read_bytes().startswith(b"%PDF")
    assert attempted == ["chromium-html", "dxpdf", "native"]


def test_chromium_print_argv_disables_script_and_network(tmp_path):
    argv = pb._chromium_print_argv(
        "/usr/bin/chromium", Path("a.html"), Path("a.pdf"), tmp_path / "profile"
    )
    assert "--disable-javascript" in argv
    assert "--disable-background-networking" in argv
    assert any(flag.startswith("--user-data-dir=") for flag in argv)
    assert any(flag.startswith("--host-resolver-rules=") for flag in argv)
    assert any(flag.startswith("--print-to-pdf=") for flag in argv)


def test_html_intermediate_hardens_iframe_srcdoc(tmp_path):
    src = tmp_path / "frame.html"
    src.write_text(
        "<html><body><p>Visible</p>"
        "<iframe srcdoc='<script>fetch(\"http://127.0.0.1:9/sentinel\")</script>'>"
        "</iframe></body></html>",
        encoding="utf-8",
    )
    html = pb._html_intermediate(src, tmp_path / "work")
    blob = html.read_text(encoding="utf-8")
    assert "Visible" in blob
    assert "fetch(" not in blob
    assert "127.0.0.1" not in blob


def test_native_proof_refuses_embedded_images(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches
    from PIL import Image

    img = tmp_path / "schedule.png"
    Image.new("RGB", (40, 20), "red").save(img)
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.text = (
        "Payment schedule"
    )
    slide.shapes.add_picture(str(img), Inches(1), Inches(2), Inches(2), Inches(1))
    src = tmp_path / "deck.pptx"
    prs.save(str(src))
    out = tmp_path / "deck.pdf"
    with pytest.raises(convert.ConversionError, match="embedded visual"):
        convert.write_native_proof_from_source(src, out)
    assert not out.exists() or out.stat().st_size == 0


def _relocate_pptx_raster(src: Path, dest: Path) -> str:
    old = None
    with zipfile.ZipFile(src) as zin:
        for name in zin.namelist():
            lower = name.replace("\\", "/").lower()
            if "/media/" in lower and lower.endswith((".png", ".jpg", ".jpeg")):
                old = name.replace("\\", "/")
                break
    assert old is not None
    new = "ppt/assets/illustration.png"
    old_base = old.rsplit("/", 1)[-1]
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            name = item.filename.replace("\\", "/")
            if name == old:
                name = new
            if name.endswith(".rels") or name == "[Content_Types].xml":
                data = data.replace(
                    f"../media/{old_base}".encode(),
                    b"../assets/illustration.png",
                )
                data = data.replace(
                    f"/ppt/media/{old_base}".encode(),
                    b"/ppt/assets/illustration.png",
                )
                data = data.replace(old.encode(), new.encode())
            zout.writestr(name, data)
    return new


def test_native_proof_refuses_relocated_embedded_image(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches
    from PIL import Image

    from redactor.office.media import list_media, list_unrendered_visuals

    img = tmp_path / "public.png"
    Image.new("RGB", (80, 40), (220, 40, 10)).save(img)
    src = tmp_path / "standard.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.text = (
        "Public body"
    )
    slide.shapes.add_picture(str(img), Inches(1), Inches(2), Inches(2), Inches(1))
    prs.save(str(src))
    moved = tmp_path / "relocated.pptx"
    part = _relocate_pptx_raster(src, moved)
    assert Presentation(str(moved)).slides[0].shapes[1].image.blob == img.read_bytes()
    assert list_unrendered_visuals(src)
    assert part in list_unrendered_visuals(moved)
    assert part in list_media(moved)
    with pytest.raises(convert.ConversionError, match="embedded visual"):
        convert.write_native_proof_from_source(moved, tmp_path / "relocated.pdf")


def test_proof_available_for_office_without_soffice(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setattr(
        pb,
        "get_settings",
        lambda: Settings(proof_backends=["dxpdf", "native"], proof_gui=False),
    )
    monkeypatch.setattr(convert, "soffice_available", lambda: False)
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: True)
    assert convert.proof_available_for(".docx") is True
    assert convert.proof_available_for(".pptx") is True
    assert convert.proof_available_for(".html") is True
    assert convert.proof_available_for(".hwp") is False
    get_settings.cache_clear()


def test_timeout_expired_falls_through_to_next_backend(monkeypatch, tmp_path):
    class TimedOut:
        name = "chromium-html"

        def available(self, _source: Path) -> bool:
            return True

        def convert(self, _source: Path, _dest: Path, timeout=None):
            raise subprocess.TimeoutExpired(cmd="chromium", timeout=1)

    class Ok:
        name = "native"

        def available(self, _source: Path) -> bool:
            return True

        def convert(self, _source: Path, dest: Path, timeout=None):
            convert.write_native_proof_pdf("Party A agrees to pay.", dest)
            return dest

    monkeypatch.setattr(pb, "iter_proof_backends", lambda _path: [TimedOut(), Ok()])
    src = tmp_path / "memo.html"
    src.write_text("<p>Party A agrees to pay.</p>", encoding="utf-8")
    out = tmp_path / "memo.pdf"
    convert.convert_to_pdf(src, out)
    assert out.read_bytes().startswith(b"%PDF")


def test_backend_runtimeerror_is_not_swallowed(monkeypatch, tmp_path):
    class Boom:
        name = "boom"

        def available(self, _source: Path) -> bool:
            return True

        def convert(self, _source: Path, _dest: Path, timeout=None):
            raise RuntimeError("synthetic programmer error")

    monkeypatch.setattr(pb, "iter_proof_backends", lambda _path: [Boom()])
    src = tmp_path / "memo.html"
    src.write_text("<p>Party A agrees to pay.</p>", encoding="utf-8")
    with pytest.raises(RuntimeError, match="programmer"):
        convert.convert_to_pdf(src, tmp_path / "memo.pdf")


def _fake_chromium(tmp_path: Path) -> Path:
    """Headless stand-in: records argv/HTML and writes a tiny PDF."""
    chrome = tmp_path / "fake-chromium"
    log = tmp_path / "chromium.argv"
    html_copy = tmp_path / "chromium.html"
    fixture = tmp_path / "rendered.pdf"
    convert.write_native_proof_pdf("Party A agrees to pay.", fixture)
    chrome.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"log = Path({str(log)!r})\n"
        f"html_copy = Path({str(html_copy)!r})\n"
        "log.write_text('\\n'.join(sys.argv), encoding='utf-8')\n"
        "html = Path(sys.argv[-1])\n"
        "if html.is_file():\n"
        "    html_copy.write_bytes(html.read_bytes())\n"
        "dest = next(a.split('=', 1)[1] for a in sys.argv if a.startswith('--print-to-pdf='))\n"
        f"Path(dest).write_bytes(Path({str(fixture)!r}).read_bytes())\n",
        encoding="utf-8",
    )
    chrome.chmod(chrome.stat().st_mode | stat.S_IXUSR)
    return chrome


def test_chromium_hardens_srcdoc_and_isolates_renderer(monkeypatch, tmp_path):
    monkeypatch.setattr(convert, "get_settings", lambda: Settings(proof_app_converters=True))
    chrome = _fake_chromium(tmp_path)
    monkeypatch.setattr(pb, "_chromium_bin", lambda: str(chrome))
    monkeypatch.setattr(pb, "_spawn_allowed", lambda: True)
    src = tmp_path / "memo.html"
    src.write_text(
        "<html><body><p>Party A agrees to pay.</p>"
        "<iframe srcdoc='<script>fetch(\"http://127.0.0.1:9/exfil\")</script>'></iframe>"
        "</body></html>",
        encoding="utf-8",
    )
    out = tmp_path / "memo.pdf"
    pb.ChromiumHtmlBackend().convert(src, out, timeout=5)
    assert out.read_bytes()[:4] == b"%PDF"
    argv = (tmp_path / "chromium.argv").read_text(encoding="utf-8")
    assert "--disable-javascript" in argv
    assert "--user-data-dir=" in argv
    assert "host-resolver-rules=" in argv
    assert "--proxy-server=" not in argv
    printed = (tmp_path / "chromium.html").read_text(encoding="utf-8")
    assert "fetch(" not in printed
    assert "Party A agrees to pay." in printed
    assert "srcdoc" in src.read_text(encoding="utf-8")


def test_chromium_timeout_is_conversion_error(monkeypatch, tmp_path):
    monkeypatch.setattr(pb, "_chromium_bin", lambda: "/usr/bin/chromium")
    src = tmp_path / "memo.html"
    src.write_text("<p>Party A agrees to pay.</p>", encoding="utf-8")

    def hang(*_a, **_k):
        raise subprocess.TimeoutExpired(cmd="chromium", timeout=1)

    monkeypatch.setattr(pb, "_run_proof_process", hang)
    with pytest.raises(convert.ConversionError, match="timed out"):
        pb.ChromiumHtmlBackend().convert(src, tmp_path / "memo.pdf", timeout=1)


def test_chromium_rejects_pdf_if_browser_hangs(monkeypatch, tmp_path):
    monkeypatch.setattr(convert, "get_settings", lambda: Settings(proof_app_converters=True))
    chrome = tmp_path / "fake-chromium-hang"
    chrome.write_text(
        "#!/usr/bin/env python3\n"
        "import sys, time\n"
        "from pathlib import Path\n"
        "dest = next(a.split('=', 1)[1] for a in sys.argv if a.startswith('--print-to-pdf='))\n"
        "Path(dest).write_bytes(b'%PDF-1.4\\n%%EOF\\n')\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    chrome.chmod(chrome.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(pb, "_chromium_bin", lambda: str(chrome))
    monkeypatch.setattr(pb, "_spawn_allowed", lambda: True)
    src = tmp_path / "memo.html"
    src.write_text("<p>Party A agrees to pay.</p>", encoding="utf-8")
    out = tmp_path / "memo.pdf"
    started = time.monotonic()
    with pytest.raises(convert.ConversionError, match="timed out"):
        pb.ChromiumHtmlBackend().convert(src, out, timeout=0.3)
    assert time.monotonic() - started < 3
    assert not out.exists()


def _two_page_pdf(path: Path, first: str, second: str) -> None:
    import fitz

    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), first)
        doc.new_page().insert_text((72, 72), second)
        doc.save(path)


def test_pdf_ready_rejects_header_only(tmp_path):
    dest = tmp_path / "partial.pdf"
    dest.write_bytes(b"%PDF-1.4\n")
    assert pb._pdf_ready(dest) is False


def test_run_proof_process_ignores_stale_destination(tmp_path):
    dest = tmp_path / "out.pdf"
    convert.write_native_proof_pdf("STALE public content", dest)
    with pytest.raises(convert.ConversionError, match="timed out"):
        pb._run_proof_process(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            0.4,
            output_pdf=dest,
        )


def test_run_proof_process_waits_for_final_pages(tmp_path):
    dest = tmp_path / "out.pdf"
    one = tmp_path / "one.pdf"
    two = tmp_path / "two.pdf"
    convert.write_native_proof_pdf("First public page", one)
    _two_page_pdf(two, "First public page", "Second public page")
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import time\n"
        "from pathlib import Path\n"
        f"dest = Path({str(dest)!r})\n"
        f"dest.write_bytes(Path({str(one)!r}).read_bytes())\n"
        "time.sleep(0.4)\n"
        f"dest.write_bytes(Path({str(two)!r}).read_bytes())\n",
        encoding="utf-8",
    )
    pb._run_proof_process([sys.executable, str(worker)], 5, output_pdf=dest)
    import fitz

    with fitz.open(dest) as doc:
        assert len(doc) == 2
        assert "Second public page" in doc[1].get_text()


def test_timeout_rejects_hang_even_after_complete_pdf(tmp_path):
    dest = tmp_path / "out.pdf"
    fixture = tmp_path / "complete.pdf"
    convert.write_native_proof_pdf("Complete public page", fixture)
    worker = tmp_path / "hang.py"
    worker.write_text(
        "import time\n"
        "from pathlib import Path\n"
        f"Path({str(dest)!r}).write_bytes(Path({str(fixture)!r}).read_bytes())\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    with pytest.raises(convert.ConversionError, match="timed out"):
        pb._run_proof_process(
            [sys.executable, str(worker)],
            0.8,
            output_pdf=dest,
        )
    import fitz

    with fitz.open(dest) as doc:
        assert "Complete public page" in doc[0].get_text()


def test_chromium_rejects_header_only_output(monkeypatch, tmp_path):
    chrome = tmp_path / "fake-chromium-header"
    chrome.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "from pathlib import Path\n"
        "dest = next(a.split('=', 1)[1] for a in sys.argv if a.startswith('--print-to-pdf='))\n"
        "Path(dest).write_bytes(b'%PDF-1.4\\n')\n",
        encoding="utf-8",
    )
    chrome.chmod(chrome.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(pb, "_chromium_bin", lambda: str(chrome))
    monkeypatch.setattr(pb, "_spawn_allowed", lambda: True)
    src = tmp_path / "memo.html"
    src.write_text("<p>First public page</p><p>Second public page</p>", encoding="utf-8")
    with pytest.raises(convert.ConversionError):
        pb.ChromiumHtmlBackend().convert(src, tmp_path / "memo.pdf", timeout=5)


def test_chromium_argv_uses_old_headless(tmp_path):
    argv = pb._chromium_print_argv(
        "/usr/bin/chromium", Path("a.html"), tmp_path / "a.pdf", tmp_path / "profile"
    )
    joined = " ".join(argv)
    assert "--headless=new" not in argv
    assert "--headless" in argv
    assert "--proxy-server=" not in joined
    assert any(flag.startswith("--host-resolver-rules=") for flag in argv)


def test_chromium_app_bundle_uses_open_without_wait(tmp_path):
    """Direct Contents/MacOS/Chromium SIGABRTs (TransformProcessType) and shows Crash Reporter.

    ``open -W`` then waits through that crash. Launch without ``-W`` and wait for the PDF.
    """
    binary = "/Applications/Chromium.app/Contents/MacOS/Chromium"
    argv = pb._chromium_spawn_argv(
        binary, Path("a.html"), Path("a.pdf"), Path("/tmp/chrome-profile"), platform="darwin"
    )
    assert Path(argv[0]).name == "open"
    assert "-W" not in argv
    assert argv[1:5] == ["-n", "-g", "-a", "/Applications/Chromium.app"]
    assert "--args" in argv
    assert "--disable-javascript" in argv
    assert "--proxy-server=" not in argv


def test_detached_open_waits_for_pdf_after_launcher_exits(tmp_path):
    dest = tmp_path / "out.pdf"
    fixture = tmp_path / "rendered.pdf"
    convert.write_native_proof_pdf("Party A agrees to pay.", fixture)
    writer = tmp_path / "write_pdf.py"
    writer.write_text(
        "import time\n"
        "from pathlib import Path\n"
        "time.sleep(0.4)\n"
        f"Path({str(dest)!r}).write_bytes(Path({str(fixture)!r}).read_bytes())\n",
        encoding="utf-8",
    )
    launcher = tmp_path / "open"
    launcher.write_text(
        "#!/usr/bin/env python3\n"
        "import subprocess, sys\n"
        f"subprocess.Popen([sys.executable, {str(writer)!r}], start_new_session=True)\n",
        encoding="utf-8",
    )
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
    started = time.monotonic()
    proc = pb._run_proof_process(
        [str(launcher), "-n", "-a", "App.app", "--args", f"--print-to-pdf={dest}"],
        3,
        output_pdf=dest,
    )
    assert time.monotonic() - started >= 0.3
    assert proc.returncode == 0
    assert dest.read_bytes()[:4] == b"%PDF"


def test_detached_open_does_not_accept_interim_pdf(tmp_path, monkeypatch):
    import fitz

    first = tmp_path / "first.pdf"
    full = tmp_path / "full.pdf"
    convert.write_native_proof_pdf("First public clause.", first)
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "First public clause.")
        doc.new_page().insert_text((72, 72), "Second public clause must survive.")
        doc.save(full)
    dest = tmp_path / "printed.pdf"
    launcher = tmp_path / "open"
    launcher.write_text(
        "#!/bin/sh\n"
        'for arg in "$@"; do case "$arg" in --print-to-pdf=*) dest=${arg#--print-to-pdf=};; esac; done\n'
        f'( cp {first} "$dest"; sleep 3; cp {full} "$dest" ) >/dev/null 2>&1 &\n'
        "exit 0\n",
        encoding="utf-8",
    )
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
    src = tmp_path / "memo.html"
    src.write_text(
        "<p>First public clause.</p><p>Second public clause must survive.</p>",
        encoding="utf-8",
    )
    monkeypatch.setattr(pb, "_chromium_bin", lambda: str(launcher))
    monkeypatch.setattr(
        pb,
        "_chromium_spawn_argv",
        lambda binary, html, rendered, profile: [str(launcher), f"--print-to-pdf={rendered}"],
    )
    monkeypatch.setattr(pb, "_spawn_allowed", lambda: True)
    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: [pb.ChromiumHtmlBackend(), pb.NativeBackend()])
    out = tmp_path / "proof.pdf"
    result = convert.convert_to_pdf(src, out, timeout=1.2)
    with fitz.open(result) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert "Second public clause must survive." in text


def test_timeout_kills_orphans_matching_profile(tmp_path, monkeypatch):
    if convert._macos_sandboxed():
        pytest.skip("requires process listing outside the macOS sandbox")
    # A narrow terminal must not hide the profile path from the ps scan. Pin
    # COLUMNS so this does not depend on whether GNU readline already exported
    # COLUMNS=80 into this process (it does under pytest without a tty).
    monkeypatch.setenv("COLUMNS", "80")
    profile = tmp_path / "chrome-profile-orphan-kill"
    profile.mkdir()
    marker = str(profile.resolve())
    orphan = subprocess.Popen(
        [pb.sys.executable, "-c", f"import time; time.sleep(120)  # {marker}"],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with pytest.raises(convert.ConversionError, match="timed out"):
            pb._run_proof_process(
                [pb.sys.executable, "-c", "import time; time.sleep(30)"],
                0.4,
                kill_needle=marker,
            )
        orphan.wait(timeout=5)
        assert orphan.returncode not in (None, 0)
    finally:
        if orphan.poll() is None:
            orphan.kill()
            orphan.wait(timeout=3)


def test_dxpdf_runs_in_child_python(monkeypatch, tmp_path):
    monkeypatch.setattr(convert, "get_settings", lambda: Settings(proof_app_converters=True))
    captured: dict[str, list[str]] = {}

    def fake_run(argv, timeout, env=None):
        captured["argv"] = list(argv)
        convert.write_native_proof_pdf("Party A agrees to pay.", Path(argv[-1]))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(pb, "_run_proof_process", fake_run)
    src = _docx(tmp_path / "memo.docx")
    out = tmp_path / "memo.pdf"
    pb.DxpdfBackend().convert(src, out, timeout=5)
    argv = captured["argv"]
    assert argv[0] == pb.sys.executable
    assert "dxpdf.convert_file" in argv[2]
    assert str(src) in argv
    assert str(out) == argv[-1]


def test_child_nonzero_exit_does_not_kill_parent():
    proc = pb._run_proof_process(
        [pb.sys.executable, "-c", "raise SystemExit(134)"],
        5,
    )
    assert proc.returncode != 0


def test_python_helper_installs_crash_dialog_guard(monkeypatch):
    seen: dict[str, list[str]] = {}

    def fake_popen(argv, *args, **kwargs):
        seen["argv"] = list(argv)
        raise AssertionError("stop-before-spawn")

    monkeypatch.setattr(pb.subprocess, "Popen", fake_popen)
    with pytest.raises(AssertionError, match="stop-before-spawn"):
        pb._run_proof_process(
            [pb.sys.executable, "-c", "print('ok')"],
            5,
        )
    code = seen["argv"][2]
    assert "silence_helper_crash_dialog" in code
    assert "print('ok')" in code


def test_python_helper_crash_guard_runs_in_child():
    proc = pb._run_proof_process(
        [pb.sys.executable, "-c", "print('guarded')"],
        5,
    )
    assert proc.returncode == 0
    assert "guarded" in proc.stdout


SPEAKER_NOTE = "UniqueSpeakerNoteSentinelDelta"
SLIDE_BODY = "Slide public body"


def _pptx_with_notes(path: Path, slide_text: str, note_text: str) -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2))
    box.text_frame.text = slide_text
    slide.notes_slide.notes_text_frame.text = note_text
    prs.save(str(path))
    return path


def _dropping_pptx_layout(slide_text: str):
    class DropNotes:
        name = "libreoffice"

        def available(self, source: Path) -> bool:
            return source.suffix.lower() == ".pptx"

        def convert(self, source: Path, dest: Path, timeout=None):
            convert.write_native_proof_pdf(slide_text, dest)
            return dest

    return DropNotes()


def test_layout_proof_omitting_pptx_notes_falls_through_to_native(
    tmp_path, monkeypatch
):
    import fitz

    src = _pptx_with_notes(tmp_path / "deck.pptx", SLIDE_BODY, SPEAKER_NOTE)
    monkeypatch.setattr(
        pb,
        "iter_proof_backends",
        lambda _: [_dropping_pptx_layout(SLIDE_BODY), pb.NativeBackend()],
    )
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(src, out)
    with fitz.open(out) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert SPEAKER_NOTE in text
    assert SLIDE_BODY in text


def test_pptx_note_duplicate_of_slide_cannot_be_satisfied_by_slide_only(
    tmp_path, monkeypatch
):
    import fitz

    shared = "SharedPublicNote"
    src = _pptx_with_notes(tmp_path / "deck.pptx", shared, shared)
    monkeypatch.setattr(
        pb,
        "iter_proof_backends",
        lambda _: [_dropping_pptx_layout(shared), pb.NativeBackend()],
    )
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(src, out)
    with fitz.open(out) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert text.count(shared) >= 2


def test_layout_proof_without_pptx_notes_is_refused_when_native_unavailable(
    tmp_path, monkeypatch
):
    src = _pptx_with_notes(tmp_path / "deck.pptx", SLIDE_BODY, SPEAKER_NOTE)
    monkeypatch.setattr(
        pb, "iter_proof_backends", lambda _: [_dropping_pptx_layout(SLIDE_BODY)]
    )
    with pytest.raises(convert.ConversionError, match="note"):
        convert.convert_to_pdf(src, tmp_path / "proof.pdf")


HIDDEN_SHEET = "UniqueHiddenSheetSentinel"
VISIBLE_CELL = "Public visible cell"


def _xlsx_with_hidden(path: Path, visible: str, hidden: str) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Visible"
    ws["A1"] = visible
    secret = wb.create_sheet("Hidden")
    secret["A1"] = hidden
    secret.sheet_state = "hidden"
    wb.save(str(path))
    return path


def _dropping_xlsx_layout(visible_text: str):
    class DropHidden:
        name = "libreoffice"

        def available(self, source: Path) -> bool:
            return source.suffix.lower() == ".xlsx"

        def convert(self, source: Path, dest: Path, timeout=None):
            convert.write_native_proof_pdf(visible_text, dest)
            return dest

    return DropHidden()


def test_layout_proof_omitting_hidden_sheet_falls_through_to_native(
    tmp_path, monkeypatch
):
    import fitz

    src = _xlsx_with_hidden(tmp_path / "book.xlsx", VISIBLE_CELL, HIDDEN_SHEET)
    monkeypatch.setattr(
        pb,
        "iter_proof_backends",
        lambda _: [_dropping_xlsx_layout(VISIBLE_CELL), pb.NativeBackend()],
    )
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(src, out)
    with fitz.open(out) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert HIDDEN_SHEET in text
    assert VISIBLE_CELL in text


def test_hidden_sheet_duplicate_of_visible_cannot_be_satisfied_by_visible_only(
    tmp_path, monkeypatch
):
    import fitz

    shared = "SharedPublicCell"
    src = _xlsx_with_hidden(tmp_path / "book.xlsx", shared, shared)
    monkeypatch.setattr(
        pb,
        "iter_proof_backends",
        lambda _: [_dropping_xlsx_layout(shared), pb.NativeBackend()],
    )
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(src, out)
    with fitz.open(out) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert text.count(shared) >= 2


def test_layout_proof_without_hidden_sheet_is_refused_when_native_unavailable(
    tmp_path, monkeypatch
):
    src = _xlsx_with_hidden(tmp_path / "book.xlsx", VISIBLE_CELL, HIDDEN_SHEET)
    monkeypatch.setattr(
        pb, "iter_proof_backends", lambda _: [_dropping_xlsx_layout(VISIBLE_CELL)]
    )
    with pytest.raises(convert.ConversionError, match="spreadsheet"):
        convert.convert_to_pdf(src, tmp_path / "proof.pdf")


HIDDEN_SLIDE = "UniqueHiddenSlideSentinel"
VISIBLE_SLIDE = "Visible slide body"


def _pptx_with_hidden_slide(path: Path, visible: str, hidden: str) -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    shown = prs.slides.add_slide(prs.slide_layouts[6])
    box = shown.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2))
    box.text_frame.text = visible
    concealed = prs.slides.add_slide(prs.slide_layouts[6])
    box2 = concealed.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2))
    box2.text_frame.text = hidden
    concealed._element.set("show", "0")
    prs.save(str(path))
    return path


def test_layout_proof_omitting_hidden_slide_falls_through_to_native(
    tmp_path, monkeypatch
):
    import fitz

    src = _pptx_with_hidden_slide(tmp_path / "deck.pptx", VISIBLE_SLIDE, HIDDEN_SLIDE)
    monkeypatch.setattr(
        pb,
        "iter_proof_backends",
        lambda _: [_dropping_pptx_layout(VISIBLE_SLIDE), pb.NativeBackend()],
    )
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(src, out)
    with fitz.open(out) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert HIDDEN_SLIDE in text
    assert VISIBLE_SLIDE in text


def test_hidden_slide_duplicate_of_visible_cannot_be_satisfied_by_visible_only(
    tmp_path, monkeypatch
):
    import fitz

    shared = "SharedPublicSlide"
    src = _pptx_with_hidden_slide(tmp_path / "deck.pptx", shared, shared)
    monkeypatch.setattr(
        pb,
        "iter_proof_backends",
        lambda _: [_dropping_pptx_layout(shared), pb.NativeBackend()],
    )
    out = tmp_path / "proof.pdf"
    convert.convert_to_pdf(src, out)
    with fitz.open(out) as rendered:
        text = "".join(page.get_text() for page in rendered)
    assert text.count(shared) >= 2


def test_layout_proof_without_hidden_slide_is_refused_when_native_unavailable(
    tmp_path, monkeypatch
):
    src = _pptx_with_hidden_slide(tmp_path / "deck.pptx", VISIBLE_SLIDE, HIDDEN_SLIDE)
    monkeypatch.setattr(
        pb, "iter_proof_backends", lambda _: [_dropping_pptx_layout(VISIBLE_SLIDE)]
    )
    with pytest.raises(convert.ConversionError, match="hidden"):
        convert.convert_to_pdf(src, tmp_path / "proof.pdf")

