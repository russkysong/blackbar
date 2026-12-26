"""Installing optional parts: only pinned files, only on request, all or nothing.

Every download here is a few bytes built on the spot and served by a fake
network. The real parts are never fetched.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
import zipfile
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from redactor.api.app import create_app
from redactor.config import get_settings
from redactor.parts import catalogue, installer as installer_module, status, store
from redactor.parts.catalogue import PARTS, python_tag
from redactor.parts.installer import Installer, remove_leftovers

OFFICIAL_HOSTS = {
    "files.pythonhosted.org",
    "conda.anaconda.org",
    "github.com",
    "huggingface.co",
    "download.documentfoundation.org",
}


@pytest.fixture(autouse=True)
def parts_folder(tmp_path, monkeypatch):
    folder = tmp_path / "Blackbar parts"
    monkeypatch.setenv("REDACTOR_PARTS_DIR", str(folder))
    path, environ = list(sys.path), dict(os.environ)
    store.refresh()
    yield folder
    sys.path[:] = path
    os.environ.clear()
    os.environ.update(environ)
    monkeypatch.undo()
    store.refresh()


def zipped(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return out.getvalue()


def tarred(files: dict[str, bytes], mode: str = "w", executable: str = "") -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o755 if name == executable else 0o644
            archive.addfile(info, io.BytesIO(content))
    return out.getvalue()


def streamed(content: bytes) -> httpx.Response:
    return httpx.Response(200, stream=httpx.ByteStream(content))


class Network:
    """Serves the given files over https and records every request."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.requests: list[httpx.Request] = []
        self.answer = self._serve

    def _serve(self, request: httpx.Request) -> httpx.Response:
        content = self.files.get(str(request.url))
        return streamed(content) if content is not None else httpx.Response(404)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer(request)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self._handle), follow_redirects=True)


@pytest.fixture
def network():
    return Network()


@pytest.fixture
def pin(monkeypatch, network):
    """pin(part, (kind, file name, content[, to]), ...): publish files and pin them."""
    pins: dict = {}
    monkeypatch.setattr(catalogue, "_all_pins", lambda: pins)
    monkeypatch.setattr(catalogue, "_fits", lambda _pin: True)

    def add(part: str, *files: tuple) -> list[str]:
        entries = []
        for kind, name, content, *to in files:
            url = f"https://files.example/{name}"
            network.files[url] = content
            entries.append({"kind": kind, "url": url, "sha256": hashlib.sha256(content).hexdigest(),
                            "size": len(content), "to": to[0] if to else None})
        pins[part] = {python_tag(): entries}
        return [entry["url"] for entry in entries]

    return add


HWPFORGE = zipped({
    "hwpforge/__init__.py": b"def convert_hwp5(content): return content\n",
    "hwpforge-0.dist-info/METADATA": b"Name: hwpforge\nVersion: 0\n",
    "hwpforge-0.data/scripts/hwpforge": b"#!python\n",
})


@pytest.fixture
def no_hwpforge(monkeypatch):
    """A machine with no hwpforge of its own; parts Blackbar installs still count."""
    real = status.find_spec

    def find(name):
        if name == "hwpforge" and store.installed("hwpforge") is None:
            return None
        return real(name)

    monkeypatch.setattr(status, "find_spec", find)


def install(network: Network, name: str) -> installer_module.Job:
    installer = Installer(network.client)
    job = installer.start(name)
    installer.wait(name, 60)
    return job


def left_behind(folder) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


# --- what is pinned ---


def test_every_part_is_pinned_to_an_official_https_file_with_a_checksum():
    pins = json.loads((catalogue.files("redactor.parts") / "pins.json").read_text())
    assert set(pins) == set(PARTS)
    for part, by_tag in pins.items():
        for tag, files in by_tag.items():
            assert files, (part, tag)
            for file in files:
                url = urlsplit(file["url"])
                assert url.scheme == "https" and url.hostname in OFFICIAL_HOSTS, file["url"]
                assert re.fullmatch(r"[0-9a-f]{64}", file["sha256"]), file["url"]
                assert file["size"] > 0
                assert "latest" not in url.path and "/main/" not in url.path, file["url"]
                if file["kind"] == "file":
                    assert ".." not in file["to"] and not file["to"].startswith("/")


def test_pinned_wheels_never_repeat_a_package_blackbar_already_has():
    pins = json.loads((catalogue.files("redactor.parts") / "pins.json").read_text())
    core = {"numpy", "spacy", "pydantic", "httpx", "fastapi", "pymupdf", "lxml", "pillow", "pyyaml"}
    for part, by_tag in pins.items():
        for files in by_tag.values():
            names = {f["url"].rsplit("/", 1)[1].split("-")[0].lower() for f in files if f["kind"] == "wheel"}
            assert not names & core, part


def test_a_computer_without_pins_gets_the_makers_page_not_a_button(monkeypatch):
    monkeypatch.setattr(catalogue, "python_tag", lambda: "cp313-win32-amd64")
    monkeypatch.setattr(catalogue, "_any_python_tag", lambda: "any-win32-amd64")
    for part in PARTS.values():
        found = status.part_status(part)
        assert found.size is None
        assert found.official_download.startswith("https://")


# --- installing ---


def test_install_downloads_checks_and_puts_the_part_in_blackbars_folder(
    parts_folder, network, pin, no_hwpforge
):
    urls = pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    assert status.part_status(PARTS["hwpforge"]).state == "missing"

    job = install(network, "hwpforge")

    assert (job.state, job.done) == ("done", job.total)
    assert status.part_status(PARTS["hwpforge"]).state == "installed"
    assert left_behind(parts_folder) == ["hwpforge"]
    assert (parts_folder / "hwpforge/site/hwpforge/__init__.py").is_file()
    assert not list(parts_folder.rglob("*.data"))
    assert [str(r.url) for r in network.requests] == urls
    assert all(r.method == "GET" and not r.content for r in network.requests)


def test_installed_packages_come_last_so_they_never_replace_blackbars_own(
    parts_folder, network, pin, monkeypatch
):
    monkeypatch.setitem(installer_module._TRY, "hwpforge", "pass")
    pin("hwpforge", ("wheel", "json-0-py3-none-any.whl", zipped({"json/__init__.py": b"raise SystemExit(1)\n"})))
    install(network, "hwpforge")
    assert sys.path[-1] == str(parts_folder / "hwpforge/site")
    worker = subprocess.run(
        [sys.executable, "-c", "import sys; sys.path.extend(sys.argv[1:]); import json; json.dumps(1)",
         *store.site_folders()])
    assert worker.returncode == 0


@pytest.mark.parametrize("served", [HWPFORGE[:-1] + b"x", HWPFORGE + b"extra", HWPFORGE[:-5]])
def test_a_file_that_is_not_the_pinned_one_installs_nothing_and_says_so(
    parts_folder, network, pin, no_hwpforge, served
):
    [url] = pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    network.files[url] = served

    job = install(network, "hwpforge")

    assert (job.state, job.message) == ("failed", installer_module.MISMATCH)
    assert left_behind(parts_folder) == []


def test_one_wrong_file_among_several_installs_none_of_them(parts_folder, network, pin):
    pin("hwpforge", ("wheel", "a-0-py3-none-any.whl", HWPFORGE), ("wheel", "b-0-py3-none-any.whl", b"right"))
    network.files["https://files.example/b-0-py3-none-any.whl"] = b"wrong"
    assert install(network, "hwpforge").state == "failed"
    assert left_behind(parts_folder) == []


def test_no_connection_changes_nothing(parts_folder, network, pin):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))

    def offline(request):
        raise httpx.ConnectError("no route", request=request)

    network.answer = offline
    job = install(network, "hwpforge")
    assert (job.state, job.message) == ("failed", installer_module.OFFLINE)
    assert left_behind(parts_folder) == []


def test_a_redirect_away_from_https_is_refused(parts_folder, network, pin):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    network.answer = lambda request: httpx.Response(302, headers={"location": "http://mirror.example/x"})
    job = install(network, "hwpforge")
    assert job.state == "failed"
    assert [r.url.scheme for r in network.requests] == ["https"]
    assert left_behind(parts_folder) == []


def test_cancel_during_the_download_leaves_nothing(parts_folder, network, pin):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    started, carry_on = threading.Event(), threading.Event()

    def slow(request):
        started.set()
        carry_on.wait(10)
        return streamed(HWPFORGE)

    network.answer = slow
    installer = Installer(network.client)
    job = installer.start("hwpforge")
    assert started.wait(10)
    assert installer.start("hwpforge") is job
    installer.cancel("hwpforge")
    carry_on.set()
    installer.wait("hwpforge", 30)
    assert job.state == "cancelled"
    assert left_behind(parts_folder) == []


def test_a_part_that_does_not_start_here_is_removed(parts_folder, network, pin, no_hwpforge):
    broken = zipped({"hwpforge/__init__.py": b"raise ImportError('built for another computer')\n"})
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", broken))
    job = install(network, "hwpforge")
    assert (job.state, job.message) == ("failed", installer_module.UNUSABLE)
    assert left_behind(parts_folder) == []


def test_a_broken_replacement_is_not_excused_by_the_copy_that_works(parts_folder, network, pin, no_hwpforge):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    assert install(network, "hwpforge").state == "done"
    assert str(parts_folder / "hwpforge/site") in sys.path
    pin("hwpforge", ("wheel", "hwpforge-1-py3-none-any.whl", zipped({"hwpforge/__init__.py": b"raise ImportError\n"})))
    assert install(network, "hwpforge").message == installer_module.UNUSABLE
    assert b"ImportError" not in (parts_folder / "hwpforge/site/hwpforge/__init__.py").read_bytes()


def test_files_cannot_be_written_outside_the_part(parts_folder, network, pin, tmp_path):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", zipped({"../../../escaped.py": b"x"})))
    assert install(network, "hwpforge").state == "failed"
    pin("multilingual", ("sdist", "xx.tar.gz", tarred({"xx-1/../../../../escaped.py": b"x"}, "w:gz")))
    assert install(network, "multilingual").state == "failed"
    assert not list(tmp_path.rglob("escaped.py"))
    assert left_behind(parts_folder) == []


def test_not_enough_space_is_said_before_downloading(parts_folder, network, pin, monkeypatch):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    usage = installer_module.shutil.disk_usage(parts_folder.parent)
    monkeypatch.setattr(installer_module.shutil, "disk_usage", lambda _path: usage._replace(free=1))
    job = install(network, "hwpforge")
    assert job.message.startswith("Not enough free space")
    assert network.requests == []


def test_a_failed_reinstall_keeps_the_part_that_worked(parts_folder, network, pin, no_hwpforge):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    assert install(network, "hwpforge").state == "done"
    network.files.clear()
    assert install(network, "hwpforge").message == installer_module.UNAVAILABLE
    assert store.installed("hwpforge")


def test_a_part_made_for_another_python_counts_as_missing(parts_folder):
    (parts_folder / "hwpforge").mkdir(parents=True)
    (parts_folder / "hwpforge/part.json").write_text('{"tag": "cp39-darwin-arm64"}')
    assert store.installed("hwpforge") is None


def test_half_finished_installs_of_a_closed_blackbar_are_cleared(parts_folder):
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    (parts_folder / f".installing-{gone.pid}-gliner").mkdir(parents=True)
    (parts_folder / f".installing-{os.getpid()}-gliner").mkdir()
    remove_leftovers()
    expected = [] if sys.platform == "win32" else [f".installing-{os.getpid()}-gliner"]
    assert left_behind(parts_folder) == expected


# --- each part's own shape ---


def test_multilingual_model_is_found_by_spacy_after_install(parts_folder, network, pin):
    pin("multilingual", ("sdist", "xx_ent_wiki_sm-9.tar.gz", tarred({
        "xx_ent_wiki_sm-9/xx_ent_wiki_sm/__init__.py": b"def load(): return 1\n",
        "xx_ent_wiki_sm-9/xx_ent_wiki_sm.egg-info/PKG-INFO": b"Name: xx_ent_wiki_sm\nVersion: 9\n",
        "xx_ent_wiki_sm-9/setup.py": b"raise SystemExit('never run')\n",
    }, "w:gz")))
    assert install(network, "multilingual").state == "done"
    import spacy.util

    assert spacy.util.is_package("xx_ent_wiki_sm")


@pytest.mark.parametrize("part, probe", [("presidio", "presidio_analyzer"), ("gliner", "gliner")])
def test_find_more_parts_are_on_after_install_and_can_be_turned_off(
    network, pin, monkeypatch, part, probe
):
    monkeypatch.setitem(installer_module._TRY, part, f"import {probe}")
    pin(part, ("wheel", "p-0-py3-none-any.whl", zipped({f"{probe}/__init__.py": b""})))
    setting = f"{part}_enabled"
    assert getattr(get_settings(), setting) is False
    assert install(network, part).state == "done"
    assert getattr(get_settings(), setting) is True
    assert status.part_status(PARTS[part]).can_turn_off
    store.switch(part, False)
    assert getattr(get_settings(), setting) is False
    assert status.part_status(PARTS[part]).state == "off"


def test_model_files_land_where_the_libraries_look_for_them(parts_folder, network, pin, monkeypatch):
    monkeypatch.setitem(
        installer_module._TRY, "gliner",
        "import os; root = os.environ['HF_HUB_CACHE'] + '/models--o--m/'; "
        "commit = open(root + 'refs/main').read(); open(root + 'snapshots/' + commit + '/config.json')",
    )
    pin("gliner", ("file", "config.json", b"{}", "hf/models--o--m/snapshots/abc123/config.json"))
    assert install(network, "gliner").state == "done"
    assert os.environ["HF_HUB_CACHE"] == str(parts_folder / "gliner/hf")


# Stands in for the unpacking library: the "compressed" archive is a plain tar.
FAKE_ZSTANDARD = zipped({"zstandard/__init__.py": b"""
import contextlib
class ZstdDecompressor:
    def stream_reader(self, source): return contextlib.nullcontext(source)
"""})


def conda_package(files: dict[str, bytes], executable: str = "") -> bytes:
    return zipped({"metadata.json": b"{}", "pkg-x.tar.zst": tarred(files, executable=executable)})


@pytest.mark.skipif(sys.platform == "win32", reason="the packaged command is a shell script")
def test_tesseract_runs_from_blackbars_folder_with_its_own_languages(
    parts_folder, network, pin, monkeypatch
):
    monkeypatch.setattr(store.shutil, "which", lambda _name: None)
    program = b'#!/bin/sh\necho "List of languages in $TESSDATA_PREFIX"; ls "$TESSDATA_PREFIX"\n'
    pin(
        "tesseract",
        ("unpacker", "zstandard-0-py3-none-any.whl", FAKE_ZSTANDARD),
        ("conda", "tesseract.conda", conda_package({"bin/tesseract": program}, "bin/tesseract")),
        ("conda", "data.conda", conda_package({f"share/tessdata/{lang}": b"" for lang in ("eng", "kor", "osd")})),
    )
    assert install(network, "tesseract").state == "done"
    command = parts_folder / "tesseract/tesseract"
    assert get_settings().tesseract_bin == str(command)
    listed = subprocess.run([str(command), "--list-langs"], capture_output=True, text=True, check=True).stdout
    assert str(parts_folder / "tesseract/share/tessdata") in listed
    assert left_behind(parts_folder) == ["tesseract"]


def test_a_tesseract_already_on_the_computer_stays_the_one_in_use(parts_folder, monkeypatch):
    (parts_folder / "tesseract").mkdir(parents=True)
    (parts_folder / "tesseract/part.json").write_text(json.dumps({"tag": python_tag()}))
    monkeypatch.setattr(store.shutil, "which", lambda name: f"/usr/bin/{name}")
    store.refresh()
    assert get_settings().tesseract_bin == "tesseract"


@pytest.mark.skipif(sys.platform != "darwin", reason="LibreOffice installs from a Mac disk image")
def test_libreoffice_is_copied_from_the_image_but_stays_off_until_turned_on(
    parts_folder, network, pin, monkeypatch, tmp_path
):
    from redactor.office import convert

    source = tmp_path / "image/LibreOffice.app/Contents/MacOS"
    source.mkdir(parents=True)
    started = tmp_path / "started"
    (source / "soffice").write_text(f"#!/bin/sh\ntouch '{started}'\n")
    (source / "soffice").chmod(0o755)
    subprocess.run(["hdiutil", "create", "-quiet", "-srcfolder", str(tmp_path / "image"), "-volname", "LO",
                    str(tmp_path / "lo.dmg")], check=True, capture_output=True)
    pin("libreoffice", ("dmg", "LibreOffice.dmg", (tmp_path / "lo.dmg").read_bytes()))
    monkeypatch.setattr(convert, "_MACOS_SOFFICE", str(tmp_path / "none"))
    monkeypatch.setattr(convert.shutil, "which", lambda _name: None)
    store.refresh()

    assert install(network, "libreoffice").state == "done"

    found = status.part_status(PARTS["libreoffice"])
    assert (found.state, found.can_turn_on) == ("off", True)
    assert "quit unexpectedly" in found.note
    assert convert.soffice_status(for_proofs=False)[0] is False
    store.switch("libreoffice", True)
    assert status.part_status(PARTS["libreoffice"]).state == "installed"
    assert convert._soffice_bin() == str(parts_folder / "libreoffice/LibreOffice.app/Contents/MacOS/soffice")
    assert not started.exists()
    assert "/mounted" not in subprocess.run(["mount"], capture_output=True, text=True).stdout


def test_paddleocr_does_not_replace_tesseract_until_turned_on(network, pin, monkeypatch):
    monkeypatch.setitem(installer_module._TRY, "paddleocr", "import paddleocr, onnxruntime")
    pin("paddleocr", ("wheel", "p-0-py3-none-any.whl",
                      zipped({"paddleocr/__init__.py": b"", "onnxruntime/__init__.py": b""})))
    assert install(network, "paddleocr").state == "done"
    assert get_settings().ocr_backend == "tesseract"
    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: False)
    assert not status.part_status(PARTS["paddleocr"]).can_turn_on
    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    assert status.part_status(PARTS["paddleocr"]).can_turn_on
    store.switch("paddleocr", True)
    assert get_settings().ocr_backend == "paddle"


def test_a_choice_made_in_the_environment_wins(monkeypatch):
    store.switch("gliner", True)
    store.switch("paddleocr", True)
    monkeypatch.setenv("REDACTOR_GLINER_ENABLED", "false")
    monkeypatch.setenv("REDACTOR_OCR_BACKEND", "tesseract")
    store.refresh()
    assert get_settings().gliner_enabled is False
    assert get_settings().ocr_backend == "tesseract"


# --- who may install ---

PAGE = {"origin": "http://127.0.0.1:23175"}


@pytest.fixture
def server(tmp_path, network):
    app = create_app(sessions_dir=tmp_path / "sessions")
    app.state.installer = Installer(network.client)

    def client(address: str = "127.0.0.1") -> TestClient:
        found = TestClient(app, client=(address, 50000))
        found.base_url = "http://127.0.0.1:23175"
        return found

    client.app = app
    return client


def test_the_page_can_install_a_part_and_see_it_finish(server, network, pin, no_hwpforge):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    client = server()
    assert client.post("/api/v1/parts/hwpforge/install", headers=PAGE).status_code == 200
    server.app.state.installer.wait("hwpforge", 60)
    listed = {part["name"]: part for part in client.get("/api/v1/parts").json()["parts"]}
    assert list(listed) == list(PARTS)
    assert listed["hwpforge"]["state"] == "installed"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"origin": "null"},
        {"origin": "https://attacker.example"},
        {"origin": "http://127.0.0.1:9999"},
        {"origin": "http://localhost:23175"},
        {"origin": "tauri://localhost"},
    ],
)
@pytest.mark.parametrize("action", ["install", "cancel", "switch"])
def test_only_blackbars_own_page_can_change_parts(server, network, pin, headers, action):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    response = server().post(f"/api/v1/parts/hwpforge/{action}", headers=headers, json={"on": True})
    assert response.status_code == 403
    assert network.requests == []


def test_another_computer_cannot_install_even_with_the_right_page(server, network, pin):
    pin("hwpforge", ("wheel", "hwpforge-0-py3-none-any.whl", HWPFORGE))
    assert server("192.168.0.20").post("/api/v1/parts/hwpforge/install", headers=PAGE).status_code == 403
    lan = {"host": "192.168.0.12:23175", "origin": "http://192.168.0.12:23175"}
    assert server("192.168.0.20").post("/api/v1/parts/hwpforge/install", headers=lan).status_code == 403
    assert network.requests == []


@pytest.mark.parametrize("name", ["numpy", "https:%2F%2Fevil.example%2Fx.whl", "..%2F..%2Fetc", "HWPFORGE"])
def test_only_known_part_names_are_accepted(server, network, name):
    response = server().post(f"/api/v1/parts/{name}/install", headers=PAGE, json={"url": "https://evil.example"})
    assert response.status_code in (404, 405)
    assert network.requests == []


def test_listing_parts_downloads_nothing(server, network):
    assert server().get("/api/v1/parts").status_code == 200
    assert network.requests == []


def test_the_terminal_names_the_error_not_its_traceback():
    printed = b"Traceback (most recent call last):\n  File \"x\", line 1\nImportError: no such thing\n"
    error = subprocess.CalledProcessError(1, "try", stderr=printed)
    assert installer_module._reason(error) == "ImportError: no such thing"
    assert installer_module._reason(FileNotFoundError("soffice")) == "soffice"
