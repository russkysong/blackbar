"""Starting Blackbar: the right address, the right program, and a wait that is explained."""

from __future__ import annotations

import json
import socket
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from redactor import cli
from redactor.api.app import create_app
from redactor.config import Settings
from redactor.startup import Startup, is_blackbar, when_answering

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def other_program():
    """Answers every request on its own port the way some unrelated server might."""
    answer = {"body": {"status": "ok"}}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(answer["body"]).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(port=server.server_port, answer=answer)
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(
    "body", [{"status": "ok"}, {"app": "blackbar", "instance": "an older one"}, ["blackbar"], "blackbar"]
)
def test_only_this_blackbar_counts_as_up(other_program, body):
    other_program.answer["body"] = body
    assert not is_blackbar(other_program.port, "mine")
    opened = []
    when_answering(other_program.port, "mine", lambda: opened.append(1), threading.Event(), timeout=0.3)
    assert opened == []

    other_program.answer["body"] = {"app": "blackbar", "instance": "mine"}
    when_answering(other_program.port, "mine", lambda: opened.append(1), threading.Event(), timeout=5)
    assert opened == [1]


def serve(monkeypatch, *flags: str) -> list[str]:
    """Run `redactor serve` with the web server replaced by one that is up at once."""
    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    monkeypatch.setattr("redactor.service.warm_standard_engine", lambda: None)
    monkeypatch.setattr(cli, "when_answering", lambda port, instance, then, stopped, host: then())
    ran = threading.Event()
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(run=lambda *a, **k: ran.wait(0.3)))
    monkeypatch.setattr(cli, "FRONTEND_DIST", ROOT)
    assert cli.main(["serve", *flags]) == 0
    return opened


def test_serve_opens_the_browser_unless_told_not_to(monkeypatch):
    port = ("--port", "49161")
    assert serve(monkeypatch, *port) == serve(monkeypatch, "--open", *port) == ["http://127.0.0.1:49161"]
    assert serve(monkeypatch, "--no-open", *port) == []


def test_a_taken_address_moves_blackbar_and_opens_the_new_one(monkeypatch, other_program, tmp_path):
    made = []
    real = cli.create_app
    monkeypatch.setattr(cli, "create_app", lambda **kwargs: made.append(real(tmp_path / "s")) or made[-1])
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(port=other_program.port))
    [url] = serve(monkeypatch)
    assert made[0].state.address.usual_port_taken
    assert url.startswith("http://127.0.0.1:") and not url.endswith(f":{other_program.port}")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows frees the port at once")
def test_a_restart_gets_the_same_address_back_right_after_a_stop():
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    tab = socket.create_connection(("127.0.0.1", port), timeout=5)
    accepted, _ = server.accept()
    accepted.close()  # the server side closes first, so its end of the connection lingers
    assert tab.recv(1) == b""
    tab.close()
    server.close()
    assert cli._port_free(port)


def test_a_program_listening_on_every_address_still_counts_as_taken():
    with socket.create_server(("0.0.0.0", 0)) as server:
        assert not cli._port_free(server.getsockname()[1])


def test_the_getting_ready_screen_follows_the_real_steps(tmp_path):
    app = create_app(sessions_dir=tmp_path / "s")
    client = TestClient(app)
    startup = app.state.startup = Startup()
    seen = []

    def stage():
        seen.append(client.get("/api/v1/health").json()["stage"])

    stage()
    startup.run(stage, stage)
    stage()
    assert seen == ["detection", "detection", "parts", "ready"]


def test_a_failed_check_still_lets_the_user_in():
    startup = Startup()
    with pytest.raises(RuntimeError):
        startup.run(lambda: (_ for _ in ()).throw(RuntimeError("boom")), lambda: None)
    assert startup.stage == "ready"


def test_the_app_is_told_its_address(monkeypatch, tmp_path):
    made = []
    real = cli.create_app
    monkeypatch.setattr(cli, "create_app", lambda **kwargs: made.append(real(tmp_path / "s")) or made[-1])
    serve(monkeypatch, "--port", "49160")
    address = TestClient(made[0]).get("/api/v1/config").json()["address"]
    assert address == {"host": "127.0.0.1:49160", "this_computer_only": True, "usual_port_taken": False}
    serve(monkeypatch, "--port", "49160", "--host", "0.0.0.0")
    assert TestClient(made[1]).get("/api/v1/config").json()["address"]["this_computer_only"] is False
