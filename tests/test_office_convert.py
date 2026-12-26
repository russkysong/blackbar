from pathlib import Path

import pytest

from redactor.office import convert


def _blank_pdf(path):
    import fitz

    doc = fitz.open()
    doc.new_page()
    doc.save(path)
    doc.close()


def test_korean_proof_validation_uses_visible_ocr_tokens(tmp_path, monkeypatch):
    from redactor.ocr.engine import OcrWord

    proof = tmp_path / "proof.pdf"
    _blank_pdf(proof)
    recovered = "가나다 라마바 사아자 차카타 파하가 나다라 마바사 아자차"
    monkeypatch.setattr(
        "redactor.ocr.engine.ocr_page",
        lambda _page, lang=None, **_kwargs: [OcrWord(recovered, 0, 0, 1, 1, 1.0)],
    )
    native = recovered + " 카타파"

    convert.validate_korean_proof(native, proof)


def test_korean_proof_validation_does_not_abort_on_low_ocr_confidence(
    tmp_path, monkeypatch
):
    from redactor.ocr.engine import OcrWord

    proof = tmp_path / "proof.pdf"
    _blank_pdf(proof)
    recovered = "가나다 라마바 사아자 차카타 파하가 나다라 마바사 아자차"
    seen = {}

    def fake_ocr(_page, lang=None, **kwargs):
        seen["lang"] = lang
        seen["enforce_quality"] = kwargs.get("enforce_quality")
        return [OcrWord(recovered, 0, 0, 1, 1, 0.45)]

    monkeypatch.setattr("redactor.ocr.engine.ocr_page", fake_ocr)
    convert.validate_korean_proof(recovered + " 카타파", proof)
    assert seen["lang"] == "kor"
    assert seen["enforce_quality"] is False


def test_korean_proof_validation_tolerates_ocr_syllable_spacing(tmp_path, monkeypatch):
    from redactor.ocr.engine import OcrWord

    proof = tmp_path / "proof.pdf"
    _blank_pdf(proof)
    native = "가나다 라마바 사아자 차카타 파하가 나다라 마바사 아자차 카타파"
    visible = " ".join(char for char in native if char != " ")
    monkeypatch.setattr(
        "redactor.ocr.engine.ocr_page",
        lambda _page, lang=None, **_kwargs: [OcrWord(visible, 0, 0, 1, 1, 1.0)],
    )

    convert.validate_korean_proof(native, proof)


def test_korean_proof_validation_fails_when_hidden_text_has_no_visible_glyphs(
    tmp_path, monkeypatch
):
    proof = tmp_path / "glyphless.pdf"
    _blank_pdf(proof)
    monkeypatch.setattr(
        "redactor.ocr.engine.ocr_page", lambda _page, lang=None, **_kwargs: []
    )

    import pytest

    with pytest.raises(convert.ConversionError, match="could not be verified safely"):
        convert.validate_korean_proof(
            "가나다 라마바 사아자 차카타 파하가 나다라 마바사 아자차 카타파",
            proof,
        )


def test_non_korean_proof_skips_korean_visual_validation(tmp_path):
    convert.validate_korean_proof("English document only", tmp_path / "missing.pdf")


def test_explicit_converter_wins_and_macos_prefers_stable_application(monkeypatch):
    assert convert._resolve_soffice_bin("/custom/soffice", platform="darwin", app_exists=True) == "/custom/soffice"
    assert convert._resolve_soffice_bin("soffice", platform="darwin", app_exists=True) == "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    assert convert._resolve_soffice_bin("soffice", platform="linux", app_exists=True) == "soffice"


def test_windows_uses_program_files_soffice_when_present():
    fake = Path(r"C:\Program Files\LibreOffice\program\soffice.exe")
    assert (
        convert._resolve_soffice_bin(
            "soffice", platform="win32", windows_bin=fake, windows_exists=True
        )
        == str(fake)
    )
    assert (
        convert._resolve_soffice_bin(
            "soffice", platform="win32", windows_bin=fake, windows_exists=False
        )
        == "soffice"
    )
    chosen = r"D:\LibreOffice\program\soffice.exe"
    assert convert._resolve_soffice_bin(chosen, platform="win32", windows_exists=True) == chosen


def test_session_store_validates_korean_office_proof(tmp_path, monkeypatch):
    from docx import Document
    from redactor.session.store import SessionStore

    source = tmp_path / "korean.docx"
    doc = Document()
    doc.add_paragraph("성명: 김민준")
    doc.save(source)
    seen = {}

    def fake_convert(_input, output, timeout=None):
        _blank_pdf(output)
        return output

    def fake_validate(native_text, proof_pdf, **_kwargs):
        seen["native"] = native_text
        seen["proof"] = proof_pdf

    monkeypatch.setattr(convert, "convert_to_pdf", fake_convert)
    monkeypatch.setattr(convert, "validate_korean_proof", fake_validate)
    store = SessionStore(tmp_path / "sessions")

    doc_id = store.create_document("korean.docx", source.read_bytes())

    assert "김민준" in seen["native"]
    assert seen["proof"] == store.source_proof_pdf(doc_id)


def test_libreoffice_abort_message_is_actionable_on_macos(monkeypatch):
    monkeypatch.setattr(convert.sys, "platform", "darwin")

    msg = convert._lo_failure_message(
        134,
        "/opt/homebrew/bin/soffice: line 2: 12345 Abort trap: 6 "
        "'/Applications/LibreOffice.app/Contents/MacOS/soffice'",
    )

    assert "LibreOffice crashed while converting the document" in msg
    assert "Reinstall or repair LibreOffice" in msg
    assert "code-signing checks" in msg
    assert "REDACTOR_SOFFICE_BIN" in msg
    assert "exit 134" in msg


def test_libreoffice_regular_failure_keeps_original_detail():
    msg = convert._lo_failure_message(1, "Error: source file could not be loaded")

    assert msg == (
        "LibreOffice conversion failed (exit 1): "
        "Error: source file could not be loaded"
    )


def test_listener_disabled_uses_oneshot_profile(monkeypatch, tmp_path):
    """REDACTOR_SOFFICE_LISTENER=false keeps the classic one-shot profile path."""
    from redactor.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("REDACTOR_SOFFICE_LISTENER", "false")
    get_settings.cache_clear()
    monkeypatch.setattr(
        convert, "get_settings", lambda: Settings(soffice_listener=False)
    )
    assert convert.get_settings().soffice_listener is False

    profiles: list[str] = []
    src = tmp_path / "doc.html"
    src.write_text("<p>hi</p>", encoding="utf-8")
    out = tmp_path / "doc.pdf"

    def fake_run(cmd, capture_output=True, text=True, timeout=None, **_kwargs):
        for part in cmd:
            if part.startswith("-env:UserInstallation="):
                profiles.append(part.split("=", 1)[1])
        _blank_pdf(out)
        # soffice writes expected stem.pdf into outdir
        expected = out.parent / f"{src.stem}.pdf"
        if expected != out:
            expected.write_bytes(out.read_bytes())
        return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert, "_soffice_bin", lambda: "soffice")
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    convert._LISTENER.shutdown(clear_profile=True)

    convert._convert(src, out, "pdf", "pdf", timeout=5.0)
    assert profiles and "blackbar_lo_profile_" in profiles[0]
    get_settings.cache_clear()


def test_listener_setting_does_not_spawn_accept_process(monkeypatch, tmp_path):
    """REDACTOR_SOFFICE_LISTENER must not start a second soffice for --convert-to."""
    from redactor.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        convert, "get_settings", lambda: Settings(soffice_listener=True)
    )
    pops: list[list[str]] = []
    profiles: list[str] = []

    def fake_popen(cmd, **kwargs):
        pops.append(list(cmd))
        raise AssertionError("must not start soffice --accept")

    def fake_run(cmd, capture_output=True, text=True, timeout=None, **_kwargs):
        for part in cmd:
            if part.startswith("-env:UserInstallation="):
                profiles.append(part.split("=", 1)[1])
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        stem = Path(cmd[-1]).stem
        _blank_pdf(outdir / f"{stem}.pdf")
        return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(convert.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert, "_soffice_bin", lambda: "soffice")
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    convert._LISTENER.shutdown(clear_profile=True)

    src = tmp_path / "a.html"
    src.write_text("<p>a</p>", encoding="utf-8")
    out = tmp_path / "a.pdf"
    convert._convert(src, out, "pdf", "pdf", timeout=5.0)

    assert pops == []
    assert profiles and "blackbar_lo_profile_" in profiles[0]
    assert "blackbar_lo_listener_" not in profiles[0]
    convert._LISTENER.shutdown(clear_profile=True)
    get_settings.cache_clear()


def test_abort_does_not_start_listener_to_retry(monkeypatch, tmp_path):
    """A crashed one-shot convert must not fall back to soffice --accept."""
    from redactor.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        convert, "get_settings", lambda: Settings(soffice_listener=True)
    )
    pops: list[int] = []
    calls = {"n": 0}

    def fake_popen(cmd, **kwargs):
        pops.append(1)
        raise AssertionError("must not start soffice --accept after abort")

    def fake_run(cmd, capture_output=True, text=True, timeout=None, **_kwargs):
        calls["n"] += 1
        return type("R", (), {"returncode": 134, "stderr": "Abort trap: 6", "stdout": ""})()

    monkeypatch.setattr(convert.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert, "_soffice_bin", lambda: "soffice")
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    monkeypatch.setattr(convert.sys, "platform", "darwin")
    convert._LISTENER.shutdown(clear_profile=True)

    src = tmp_path / "c.html"
    src.write_text("<p>c</p>", encoding="utf-8")
    out = tmp_path / "c.pdf"

    import pytest

    with pytest.raises(convert.ConversionError, match="crashed while converting"):
        convert._convert(src, out, "pdf", "pdf", timeout=5.0)

    assert calls["n"] == 1
    assert pops == []
    convert._LISTENER.shutdown(clear_profile=True)
    get_settings.cache_clear()


def test_listener_start_failure_falls_back_to_oneshot(monkeypatch, tmp_path):
    """A dead listener must not hide a working one-shot soffice convert."""
    from redactor.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        convert, "get_settings", lambda: Settings(soffice_listener=True)
    )

    def boom(*_a, **_k):
        raise convert.ConversionError(
            "LibreOffice listener failed to start. Retry, or set "
            "REDACTOR_SOFFICE_LISTENER=false for one-shot converts."
        )

    profiles: list[str] = []

    def fake_run(cmd, capture_output=True, text=True, timeout=None, **_kwargs):
        for part in cmd:
            if part.startswith("-env:UserInstallation="):
                profiles.append(part.split("=", 1)[1])
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        stem = Path(cmd[-1]).stem
        _blank_pdf(outdir / f"{stem}.pdf")
        return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(convert._LISTENER, "ensure", boom)
    monkeypatch.setattr(convert._LISTENER, "restart", boom)
    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert, "_soffice_bin", lambda: "soffice")
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    convert._LISTENER.shutdown(clear_profile=True)

    src = tmp_path / "d.html"
    src.write_text("<p>d</p>", encoding="utf-8")
    out = tmp_path / "d.pdf"
    convert._convert(src, out, "pdf", "pdf", timeout=5.0)

    assert out.is_file()
    assert profiles and "blackbar_lo_profile_" in profiles[0]
    convert._LISTENER.shutdown(clear_profile=True)
    get_settings.cache_clear()


def test_clear_locks_removes_orphan_lockfiles(tmp_path):
    profile = tmp_path / "prof"
    nested = profile / "user"
    nested.mkdir(parents=True)
    (nested / ".~lock.foo").write_text("x")
    (profile / ".lock").write_text("x")
    convert._LoListener._clear_locks(profile)
    assert not (nested / ".~lock.foo").exists()
    assert not (profile / ".lock").exists()


def test_soffice_available_does_not_spawn_subprocess(monkeypatch):
    convert.soffice_status.cache_clear()
    spawned = {"n": 0}

    def fake_run(*_a, **_k):
        spawned["n"] += 1
        raise FileNotFoundError("soffice")

    def fake_popen(*_a, **_k):
        spawned["n"] += 1
        raise FileNotFoundError("soffice")

    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert.subprocess, "Popen", fake_popen)

    convert.soffice_available()
    assert spawned["n"] == 0


def test_sandboxed_macos_skips_soffice_without_spawn(monkeypatch):
    convert.soffice_status.cache_clear()
    spawned = {"n": 0}

    def fake_run(*_a, **_k):
        spawned["n"] += 1
        raise AssertionError("must not spawn soffice in a macOS sandbox")

    def fake_popen(*_a, **_k):
        spawned["n"] += 1
        raise AssertionError("must not spawn soffice in a macOS sandbox")

    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: True)
    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert.subprocess, "Popen", fake_popen)

    ok, diagnostic = convert.soffice_status(for_proofs=False)
    assert ok is False
    assert spawned["n"] == 0
    assert diagnostic is not None
    assert "sandbox" in diagnostic.lower()
    assert convert.soffice_available() is False


def test_convert_refuses_sandboxed_macos_without_spawn(monkeypatch, tmp_path):
    spawned = {"n": 0}

    def fake_run(*_a, **_k):
        spawned["n"] += 1
        raise AssertionError("must not spawn soffice in a macOS sandbox")

    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: True)
    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    src = tmp_path / "s.html"
    src.write_text("<p>s</p>", encoding="utf-8")
    out = tmp_path / "s.pdf"

    import pytest

    with pytest.raises(convert.ConversionError, match="sandbox"):
        convert._convert(src, out, "pdf", "pdf", timeout=5.0)
    assert spawned["n"] == 0


@pytest.mark.parametrize('platform,plugin', [('darwin', 'osx'), ('linux', 'svp')])
def test_convert_passes_platform_font_backend_and_keeps_headless(monkeypatch, tmp_path, platform, plugin):
    from redactor.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(convert.sys, 'platform', platform)
    monkeypatch.setattr(
        convert, "get_settings", lambda: Settings(soffice_listener=False)
    )
    captured = {}

    def fake_run(cmd, capture_output=True, text=True, timeout=None, **kwargs):
        captured["env"] = kwargs.get("env")
        captured["cmd"] = cmd
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        stem = Path(cmd[-1]).stem
        _blank_pdf(outdir / f"{stem}.pdf")
        return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert, "_soffice_bin", lambda: "soffice")
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    convert._LISTENER.shutdown(clear_profile=True)

    src = tmp_path / "e.html"
    src.write_text("<p>e</p>", encoding="utf-8")
    out = tmp_path / "e.pdf"
    convert._convert(src, out, "pdf", "pdf", timeout=5.0)

    assert captured["env"] is not None
    assert captured["env"]["SAL_USE_VCLPLUGIN"] == plugin
    assert '--headless' in captured['cmd']
    assert captured['env']['SAL_DISABLE_CRASHREPORT'] == '1'
    get_settings.cache_clear()


def test_soffice_listener_defaults_off(monkeypatch):
    from redactor import config as cfg

    assert cfg.Settings().soffice_listener is False


def test_soffice_status_does_not_launch_when_enabled(monkeypatch, tmp_path):
    convert.soffice_status.cache_clear()
    cmds: list[list[str]] = []

    def fake_run(cmd, capture_output=True, text=True, timeout=None, **_kwargs):
        cmds.append(list(cmd))
        if "--convert-to" in cmd:
            outdir = Path(cmd[cmd.index("--outdir") + 1])
            stem = Path(cmd[-1]).stem
            _blank_pdf(outdir / f"{stem}.pdf")
        return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    monkeypatch.setattr(convert, "_soffice_binary_present", lambda: True)
    monkeypatch.setattr(convert, "_soffice_bin", lambda: "soffice")
    monkeypatch.setattr(
        convert,
        "get_settings",
        lambda: __import__("redactor.config", fromlist=["Settings"]).Settings(
            soffice_listener=True, proof_backends=["libreoffice"]
        ),
    )
    monkeypatch.setattr(convert.subprocess, "run", fake_run)

    ok, diagnostic = convert.soffice_status()
    assert ok is True
    assert diagnostic is None
    assert cmds == []
    convert.soffice_status.cache_clear()


def test_soffice_status_skips_smoke_when_libreoffice_not_in_chain(monkeypatch):
    from redactor.config import Settings

    convert.soffice_status.cache_clear()
    convert_calls: list[int] = []

    def fake_convert(*_a, **_k):
        convert_calls.append(1)
        raise AssertionError("LibreOffice smoke must not run")

    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    monkeypatch.setattr(convert, "_soffice_binary_present", lambda: True)
    monkeypatch.setattr(convert, "_convert", fake_convert)
    monkeypatch.setattr(
        convert, "get_settings", lambda: Settings(proof_backends=["dxpdf", "native"])
    )
    ok, diagnostic = convert.soffice_status()
    assert ok is False
    assert "REDACTOR_PROOF_BACKENDS" in (diagnostic or "")
    assert convert_calls == []
    convert.soffice_status.cache_clear()


def test_crash_reporter_preference_is_not_written(monkeypatch):
    assert not hasattr(convert, "_macos_crash_reporter_muted")
    cmds: list[list[str]] = []

    def fake_run(cmd, *a, **k):
        cmds.append(list(cmd))
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    convert._run_soffice(["soffice", "--version"], timeout=1)
    assert cmds == [["soffice", "--version"]]


def test_convert_cmd_passes_nolockcheck_and_safe_mode(tmp_path):
    cmd = convert._convert_cmd(
        tmp_path / "doc.html",
        tmp_path,
        "pdf",
        "file:///tmp/blackbar_lo_profile_test",
    )
    assert "--safe-mode" in cmd
    assert "--nolockcheck" in cmd
    assert "--headless" in cmd
    assert "--convert-to" in cmd


def test_oneshot_uses_launchservices_without_first_aborting_raw_app(monkeypatch, tmp_path):
    """A retry cannot undo a Crash Reporter sheet from the initial raw spawn."""
    from redactor.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        convert, "get_settings", lambda: Settings(soffice_listener=False, proof_app_converters=True)
    )
    calls: list[list[str]] = []
    app = "/Applications/LibreOffice.app"
    binary = f"{app}/Contents/MacOS/soffice"

    def fake_run(cmd, capture_output=True, text=True, timeout=None, **_kwargs):
        calls.append(list(cmd))
        if cmd and Path(cmd[0]).name == "open":
            outdir = Path(cmd[cmd.index("--outdir") + 1])
            stem = Path(cmd[-1]).stem
            _blank_pdf(outdir / f"{stem}.pdf")
            return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()
        return type("R", (), {"returncode": 134, "stderr": "Abort trap: 6", "stdout": ""})()

    monkeypatch.setattr(convert.sys, "platform", "darwin")
    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert, "_soffice_bin", lambda: binary)
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    convert._LISTENER.shutdown(clear_profile=True)

    src = tmp_path / "f.html"
    src.write_text("<p>f</p>", encoding="utf-8")
    out = tmp_path / "f.pdf"
    convert._convert(src, out, "pdf", "pdf", timeout=5.0)

    assert len(calls) == 1
    assert calls[0][:6] == ["/usr/bin/open", "-W", "-n", "-g", "-a", app]
    assert "--args" in calls[0]
    assert "--headless" in calls[0]
    assert "--nolockcheck" in calls[0]
    assert out.is_file()
    get_settings.cache_clear()


def test_oneshot_does_not_retry_open_on_linux_abort(monkeypatch, tmp_path):
    from redactor.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        convert, "get_settings", lambda: Settings(soffice_listener=False)
    )
    calls: list[list[str]] = []

    def fake_run(cmd, capture_output=True, text=True, timeout=None, **_kwargs):
        calls.append(list(cmd))
        return type("R", (), {"returncode": 134, "stderr": "Abort trap: 6", "stdout": ""})()

    monkeypatch.setattr(convert.sys, "platform", "linux")
    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert, "_soffice_bin", lambda: "soffice")
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    convert._LISTENER.shutdown(clear_profile=True)

    src = tmp_path / "g.html"
    src.write_text("<p>g</p>", encoding="utf-8")
    out = tmp_path / "g.pdf"

    import pytest

    with pytest.raises(convert.ConversionError, match="crashed while converting"):
        convert._convert(src, out, "pdf", "pdf", timeout=5.0)

    assert len(calls) == 1
    assert calls[0][0] == "soffice"
    get_settings.cache_clear()


def test_native_proof_pdf_keeps_hangul_in_text_layer(tmp_path):
    out = tmp_path / "native.pdf"
    convert.write_native_proof_pdf("성명: 김민준 Hello", out)
    assert out.read_bytes().startswith(b"%PDF-")
    import fitz

    with fitz.open(out) as doc:
        text = "".join(page.get_text() for page in doc)
    assert "김민준" in text
    assert "Hello" in text


def test_native_proof_pdf_does_not_split_ascii_words(tmp_path):
    out = tmp_path / "wrap.pdf"
    note = (
        "Confidential: Theodore Vance (counsel) flagged Matter No. GFC-2025-0091. "
        "Do not circulate outside deal team."
    )
    convert.write_native_proof_pdf(note, out)
    import fitz

    with fitz.open(out) as doc:
        text = "".join(page.get_text() for page in doc)
    assert "deal team" in text
    assert "d eal" not in text


def test_convert_to_pdf_uses_native_proof_without_spawning_soffice(monkeypatch, tmp_path):
    from docx import Document

    from redactor.office import proof_backends as pb

    spawned = {"n": 0}

    def fake_run(*_a, **_k):
        spawned["n"] += 1
        raise AssertionError("must not spawn soffice for native proof")

    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: True)
    monkeypatch.setattr(pb.DxpdfBackend, "available", lambda self, _source: False)
    monkeypatch.setattr(convert.subprocess, "run", fake_run)
    monkeypatch.setattr(convert.subprocess, "Popen", fake_run)

    src = tmp_path / "memo.docx"
    doc = Document()
    doc.add_paragraph("Party A agrees to pay.")
    doc.save(src)
    out = tmp_path / "memo.pdf"
    convert.convert_to_pdf(src, out)

    assert spawned["n"] == 0
    assert out.is_file()
    import fitz

    with fitz.open(out) as pdf:
        assert "Party A agrees to pay." in "".join(page.get_text() for page in pdf)


def test_convert_to_pdf_refuses_legacy_doc_without_libreoffice(monkeypatch, tmp_path):
    import pytest

    monkeypatch.setattr(convert, "soffice_available", lambda: False)
    src = tmp_path / "memo.doc"
    src.write_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 32)
    with pytest.raises(convert.ConversionError, match="LibreOffice is required"):
        convert.convert_to_pdf(src, tmp_path / "memo.pdf")


def test_crash_guard_flag_separates_turned_off_from_missing(monkeypatch):
    from redactor.office import convert as convert_mod

    monkeypatch.setattr(convert_mod, "_soffice_binary_present", lambda: True)
    monkeypatch.setattr(convert_mod, "_app_converter_allowed", lambda _b: False)
    assert convert_mod.soffice_held_by_crash_guard() is True

    monkeypatch.setattr(convert_mod, "_app_converter_allowed", lambda _b: True)
    assert convert_mod.soffice_held_by_crash_guard() is False

    monkeypatch.setattr(convert_mod, "_soffice_binary_present", lambda: False)
    monkeypatch.setattr(convert_mod, "_app_converter_allowed", lambda _b: False)
    assert convert_mod.soffice_held_by_crash_guard() is False
