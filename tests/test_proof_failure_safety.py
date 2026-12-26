"""Failed converter processes must never provide a shareable proof."""

import sys
from pathlib import Path

import fitz
import pytest

from redactor.office import convert, proof_backends as pb


def _pdf(path: Path, text: str = "") -> None:
    with fitz.open() as doc:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
        doc.save(path)


@pytest.mark.parametrize("backend_type", [
    pb.ChromiumHtmlBackend, pb.LibreOfficeBackend,
    pb.DxpdfBackend, pb.WeasyprintHtmlBackend,
])
def test_macos_app_converter_requires_opt_in(tmp_path, monkeypatch, backend_type):
    from redactor.config import Settings

    monkeypatch.delenv("REDACTOR_PROOF_APP_CONVERTERS", raising=False)
    framework = tmp_path / "Python.framework" / "Versions" / "3.13"
    python = framework / "bin" / "python3.13"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"native launcher")
    (framework / "Resources" / "Python.app").mkdir(parents=True)
    venv_python = tmp_path / ".venv" / "bin" / "python"
    venv_python.parent.mkdir(parents=True)
    venv_python.symlink_to(python)
    weasy = tmp_path / "weasyprint"
    weasy.write_text(f"#!{python}\n")
    chromium = tmp_path / "Chromium.app" / "Contents" / "MacOS" / "Chromium"
    soffice = tmp_path / "LibreOffice.app" / "Contents" / "MacOS" / "soffice"
    for binary in (chromium, soffice):
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"native app")
    monkeypatch.setattr(pb.sys, "platform", "darwin")
    monkeypatch.setattr(pb.sys, "executable", str(venv_python))
    monkeypatch.setattr(pb, "_chromium_bin", lambda: str(chromium))
    monkeypatch.setattr(pb, "_weasyprint_bin", lambda: str(weasy))
    monkeypatch.setattr(convert, "_soffice_bin", lambda: str(soffice))
    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    monkeypatch.setattr(pb.importlib.util, "find_spec", lambda _: object())
    # The HTML backends turn .docx into HTML with macOS textutil (or pandoc).
    # This test fakes a Mac, so fake textutil too instead of depending on the
    # host: Linux CI has neither, which made available() False for the wrong
    # reason before and after the opt-in.
    real_which = pb.shutil.which
    fake_textutil = str(tmp_path / "usr" / "bin" / "textutil")
    monkeypatch.setattr(
        pb.shutil,
        "which",
        lambda name, *a, **k: fake_textutil if name == "textutil" else real_which(name, *a, **k),
    )
    settings = Settings()
    monkeypatch.setattr(convert, "get_settings", lambda: settings)
    monkeypatch.setattr(pb, "get_settings", lambda: settings)
    source = tmp_path / "source.docx"
    source.write_bytes(b"not opened when launch is disabled")

    def forbidden(*args, **kwargs):
        raise AssertionError("disabled app converter was spawned")

    monkeypatch.setattr(pb.subprocess, "Popen", forbidden)
    backend = backend_type()
    assert backend.available(source) is False
    with pytest.raises(convert.ConversionError, match="app-backed"):
        backend.convert(source, tmp_path / "proof.pdf")
    settings.proof_app_converters = True
    assert backend.available(source) is True
    settings.proof_app_converters = False
    monkeypatch.setattr(pb.sys, "platform", "linux")
    assert backend.available(source) is True


def test_app_detection_follows_env_python_but_allows_shell(tmp_path, monkeypatch):
    from redactor.office.macos_crash import is_app_backed_executable

    python = tmp_path / "Python.app" / "Contents" / "MacOS" / "python3"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"native launcher")
    python.chmod(0o755)
    monkeypatch.setenv("PATH", str(python.parent))
    monkeypatch.setattr(sys, "platform", "darwin")
    worker = tmp_path / "worker"
    worker.write_text("#!/usr/bin/env -S python3\n")
    assert is_app_backed_executable(str(worker))
    worker.write_text("#!/bin/sh\n")
    assert not is_app_backed_executable(str(worker))


def test_pages_cannot_bypass_app_converter_policy(tmp_path, monkeypatch):
    from redactor.config import Settings

    settings = Settings(proof_gui=True, proof_app_converters=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(pb, "get_settings", lambda: settings)
    monkeypatch.setattr(convert, "get_settings", lambda: settings)

    def forbidden(*args, **kwargs):
        raise AssertionError("Pages launched despite the app converter policy")

    monkeypatch.setattr(pb.subprocess, "Popen", forbidden)
    with pytest.raises(convert.ConversionError, match="app-backed"):
        pb.PagesGuiBackend().convert(tmp_path / "source.docx", tmp_path / "proof.pdf")


def test_config_does_not_spawn_libreoffice_even_when_enabled(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from redactor.api import routes
    from redactor.api.app import create_app
    from redactor.config import Settings

    launched = []

    def forbidden(argv, *args, **kwargs):
        launched.append(argv)
        raise AssertionError("config must not launch an application")

    monkeypatch.setattr(convert, "_macos_sandboxed", lambda: False)
    monkeypatch.setattr(convert, "_soffice_binary_present", lambda: True)
    monkeypatch.setattr(
        convert, "get_settings",
        lambda: Settings(proof_backends=["libreoffice"], proof_app_converters=True),
    )
    monkeypatch.setattr(routes, "tesseract_available", lambda: False)
    monkeypatch.setattr(convert.subprocess, "Popen", forbidden)
    convert.soffice_status.cache_clear()
    try:
        with TestClient(create_app(tmp_path / "sessions")) as client:
            response = client.get("/api/v1/config")
        assert response.status_code == 200
        assert launched == []
    finally:
        convert.soffice_status.cache_clear()


@pytest.mark.parametrize("failure", ["exit", "timeout"])
def test_pdf_does_not_override_process_failure(tmp_path, failure):
    output = tmp_path / "proof.pdf"
    _pdf(output, "An existing PDF is not evidence of process success.")
    if failure == "timeout":
        with pytest.raises(convert.ConversionError, match="timed out"):
            pb._run_proof_process(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                0.2,
                output_pdf=output,
            )
    else:
        result = pb._run_proof_process(
            [sys.executable, "-c", "raise SystemExit(134)"],
            5,
            output_pdf=output,
        )
        assert result.returncode == 134


def test_fresh_valid_pdf_does_not_rescue_timed_out_converter(tmp_path):
    fixture = tmp_path / "valid.pdf"
    _pdf(fixture, "Even a valid fresh PDF cannot turn a timeout into success.")
    output = tmp_path / "proof.pdf"
    with pytest.raises(convert.ConversionError, match="timed out"):
        pb._run_proof_process(
            ["/bin/sh", "-c", 'cp "$1" "$2"; sleep 10', "sh", str(fixture), str(output)],
            0.2,
            output_pdf=output,
        )


@pytest.mark.parametrize("content", [b"%PDF-1.4\n%%EOF\n", None])
def test_invalid_or_blank_pdf_reaches_next_backend(tmp_path, monkeypatch, content):
    source = tmp_path / "source.html"
    source.write_text("<p>Public contract clause must survive.</p>")

    class Broken:
        name = "broken"

        def available(self, _source):
            return True

        def convert(self, _source, dest, timeout=None):
            if content is None:
                _pdf(dest)
            else:
                dest.write_bytes(content)
            return dest

    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: [Broken(), pb.NativeBackend()])
    result = convert.convert_to_pdf(source, tmp_path / "proof.pdf")
    with fitz.open(result) as doc:
        assert "Public contract clause must survive." in doc[0].get_text()


def test_failed_attempt_output_cannot_be_reused(tmp_path, monkeypatch):
    source = tmp_path / "source.html"
    source.write_text("<p>Current clause.</p>")
    output = tmp_path / "proof.pdf"
    _pdf(output, "Old proof.")

    class Failed:
        name = "failed"

        def available(self, _source):
            return True

        def convert(self, _source, dest, timeout=None):
            _pdf(dest, "Untrusted partial output.")
            raise convert.ConversionError("converter failed")

    class NoOutput(Failed):
        name = "no-output"

        def convert(self, _source, dest, timeout=None):
            return dest

    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: [Failed(), NoOutput()])
    with pytest.raises(convert.ConversionError, match="No PDF proof backend succeeded"):
        convert.convert_to_pdf(source, output)


def test_chromium_failure_does_not_accept_existing_destination(tmp_path, monkeypatch):
    source = tmp_path / "source.html"
    source.write_text("<p>Current clause.</p>")
    output = tmp_path / "proof.pdf"
    _pdf(output, "Old proof.")
    monkeypatch.setattr(pb, "_chromium_bin", lambda: "/usr/bin/false")
    monkeypatch.setattr(pb, "_chromium_spawn_argv", lambda *args: ["/usr/bin/false"])
    with pytest.raises(convert.ConversionError):
        pb.ChromiumHtmlBackend().convert(source, output, timeout=1)


@pytest.mark.parametrize("failure", ["exit", "timeout"])
def test_export_discards_blank_pdf_from_failed_converter(tmp_path, monkeypatch, failure):
    from redactor.models import Proposal, ProposalStatus, TextSpan
    from redactor.office.registry import get_format
    from redactor.office.service import export_office
    from redactor.session.store import SessionStore

    store = SessionStore(tmp_path / "sessions")
    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: [pb.NativeBackend()])
    doc_id = store.create_document(
        "source.html", b"<p>SecretName. Public contract clause must survive.</p>"
    )
    state = store.load(doc_id)
    text = get_format("html").read_text(store.original_office(doc_id, "html"))
    pos = text.index("SecretName")
    state.proposals = [Proposal(
        id="redaction", boxes=[], status=ProposalStatus.ACCEPTED,
        span=TextSpan(start=pos, end=pos + 10, text="SecretName", category="person", sources=[]),
    )]
    blank = tmp_path / "blank.pdf"
    _pdf(blank)

    def argv(binary, html, dest, profile):
        ending = "exit 134" if failure == "exit" else "sleep 10"
        return ["/bin/sh", "-c", 'cp "$1" "$2"; ' + ending, "sh", str(blank), str(dest)]

    monkeypatch.setattr(pb, "_spawn_allowed", lambda: True)
    monkeypatch.setattr(pb, "_chromium_bin", lambda: "/usr/bin/false")
    monkeypatch.setattr(pb, "_chromium_spawn_argv", argv)
    monkeypatch.setattr(pb, "_CHROMIUM_PRINT_TIMEOUT", 0.2)
    monkeypatch.setattr(pb, "iter_proof_backends", lambda _: [pb.ChromiumHtmlBackend(), pb.NativeBackend()])
    output, _manifest, result = export_office(store, doc_id, state, "blackout")
    assert result.safe
    with fitz.open(output) as doc:
        assert "Public contract clause must survive." in doc[0].get_text()
