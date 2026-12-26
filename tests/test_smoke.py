"""Stage 1 smoke tests: the new package imports and the app factory works."""

import sys
from types import SimpleNamespace

from fastapi.testclient import TestClient

import redactor.cli as cli
from redactor import __version__
from redactor.api.app import create_app
from redactor.config import get_settings
from redactor.models import Category, Proposal, RedactionBox, Source, TextSpan


def test_health_endpoint():
    client = TestClient(create_app())
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body.pop("instance")
    assert body == {"status": "ok", "version": __version__, "app": "blackbar", "stage": "ready"}


def test_doctor_command_runs(capsys):
    code = cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "Blackbar doctor" in out
    assert "spacy model" in out
    assert "Korean NER" in out
    # On a properly set up machine doctor returns 0; if spaCy model were
    # missing it would return 1 — either is a real process exit, not a crash.
    assert code in (0, 1)


def test_http_errors_use_unified_envelope(tmp_path):
    """String and structured HTTPExceptions both become {code, message}."""
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions"))
    resp = client.get("/api/v1/documents/nope")
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert detail["code"] == "not_found"
    assert "message" in detail and detail["message"]
    # Legacy alias kept for older clients
    assert detail["detail"] == detail["message"]


def test_auth_error_uses_envelope(tmp_path):
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions", app_token="secret"))
    resp = client.get("/api/v1/watchlist")
    assert resp.status_code == 401
    detail = resp.json()["detail"]
    assert detail["code"] == "unauthorized"
    assert detail["message"] == "unauthorized"


def test_app_token_protects_api(tmp_path):
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions", app_token="secret"))

    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/watchlist").status_code == 401
    assert client.get("/api/v1/watchlist", headers={"x-blackbar-token": "wrong"}).status_code == 401

    resp = client.get("/api/v1/watchlist", headers={"x-blackbar-token": "secret"})
    assert resp.status_code == 200
    assert resp.json() == {"terms": []}


def test_app_token_rejects_query_param_on_general_api(tmp_path):
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions", app_token="secret"))

    resp = client.get("/api/v1/watchlist?bb_token=secret")
    assert resp.status_code == 401


def test_app_token_accepts_query_param_for_artifact_urls(tmp_path):
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions", app_token="secret"))

    assert client.get("/api/v1/documents/nope/file").status_code == 401
    resp = client.get("/api/v1/documents/nope/file?bb_token=secret")
    assert resp.status_code == 404


def test_document_id_cannot_escape_session_dir(tmp_path):
    (tmp_path / "state.json").write_text("{}")
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions"))

    resp = client.get("/api/v1/documents/../file")

    assert resp.status_code == 404


def test_app_mode_allows_tauri_cors_preflight(tmp_path):
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions", app_token="secret"))

    resp = client.options(
        "/api/v1/watchlist",
        headers={
            "origin": "tauri://localhost",
            "access-control-request-method": "GET",
            "access-control-request-headers": "x-blackbar-token",
        },
    )

    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "tauri://localhost"
    assert "GET" in resp.headers["access-control-allow-methods"]
    assert "x-blackbar-token" in resp.headers["access-control-allow-headers"]


def test_app_mode_serve_options_use_loopback_random_port_and_token(monkeypatch):
    monkeypatch.setattr(cli, "_free_port", lambda: 49152)
    args = SimpleNamespace(app_mode=True, host=None, port=0, app_token="secret")

    host, port, token, url = cli._serve_options(args, get_settings())

    assert host == "127.0.0.1"
    assert port == 49152
    assert token == "secret"
    assert url == f"http://127.0.0.1:{port}#bb_token=secret"


def test_app_mode_serve_options_accept_token_file(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "_free_port", lambda: 49152)
    token_file = tmp_path / "app-token"
    token_file.write_text("file-secret\n")
    args = SimpleNamespace(app_mode=True, host=None, port=0, app_token=None)
    settings = SimpleNamespace(host="127.0.0.1", port=8000, app_token_file=token_file)

    host, port, token, url = cli._serve_options(args, settings)

    assert host == "127.0.0.1"
    assert port == 49152
    assert token == "file-secret"
    assert url == f"http://127.0.0.1:{port}#bb_token=file-secret"


def test_app_mode_serve_does_not_need_frontend_dist(monkeypatch, tmp_path):
    calls = []

    monkeypatch.setattr(cli, "FRONTEND_DIST", tmp_path / "missing-dist")
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(run=lambda *args, **kwargs: calls.append((args, kwargs))))

    result = cli.main(["serve", "--app-mode", "--no-open", "--port", "49153", "--app-token", "secret"])

    assert result == 0
    assert calls


def test_settings_defaults():
    settings = get_settings()
    assert settings.spacy_model == "en_core_web_md"
    assert settings.korean_spacy_model == "ko_core_news_sm"
    assert settings.gliner_enabled is False


def test_models_roundtrip():
    span = TextSpan(
        start=10,
        end=18,
        text="Jane Doe",
        category=Category.PERSON,
        sources=[Source.NER],
    )
    proposal = Proposal(
        id="p1",
        span=span,
        boxes=[RedactionBox(page=0, x0=72.0, y0=100.0, x1=144.0, y1=112.0)],
    )
    restored = Proposal.model_validate_json(proposal.model_dump_json())
    assert restored == proposal
