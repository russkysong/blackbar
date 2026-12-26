"""The local server answers only local hostnames and local page origins.

Without this, a web page that rebinds its own hostname to 127.0.0.1 could read
and overwrite the watchlist, and any web page could push a file into the parser.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from redactor.api.app import create_app


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(sessions_dir=tmp_path / "sessions"))


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1:8000", "localhost:8000", "localhost", "[::1]:8000", "192.168.0.12:8000"],
)
def test_local_and_ip_literal_hosts_are_served(client, host):
    resp = client.get("/api/v1/watchlist", headers={"host": host})
    assert resp.status_code == 200


@pytest.mark.parametrize(
    "host",
    ["evil.example:8000", "evil.example", "127.0.0.1.evil.example:8000", "localhost.evil.example", ""],
)
def test_foreign_host_names_are_refused(client, host):
    resp = client.get("/api/v1/watchlist", headers={"host": host})
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "forbidden_host"
    assert "terms" not in resp.text


def test_foreign_host_cannot_change_the_watchlist(client):
    assert client.put("/api/v1/watchlist", json={"terms": ["Acme Holdings"]}).status_code == 200

    resp = client.put(
        "/api/v1/watchlist", json={"terms": []}, headers={"host": "evil.example:8000"}
    )

    assert resp.status_code == 403
    assert client.get("/api/v1/watchlist").json()["terms"] == ["Acme Holdings"]


def test_foreign_host_is_refused_for_the_frontend_and_health(client):
    assert client.get("/", headers={"host": "evil.example:8000"}).status_code == 403
    assert client.get("/api/v1/health", headers={"host": "evil.example:8000"}).status_code == 403


@pytest.mark.parametrize("origin", ["https://attacker.example", "http://evil.example:8000", "null"])
def test_cross_site_upload_is_refused(client, tmp_path, origin):
    resp = client.post(
        "/api/v1/documents",
        files={"file": ("note.md", b"# Title\n\nBody text.\n", "text/markdown")},
        headers={"origin": origin},
    )

    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "forbidden_origin"
    sessions = tmp_path / "sessions"
    assert not sessions.exists() or not [p for p in sessions.iterdir() if p.is_dir()]


def test_cross_site_read_is_refused(client):
    resp = client.get("/api/v1/watchlist", headers={"origin": "https://attacker.example"})
    assert resp.status_code == 403


@pytest.mark.parametrize(
    "origin",
    [
        "http://127.0.0.1:8000",
        "http://localhost:5173",
        "http://[::1]:8000",
        "tauri://localhost",
        "https://tauri.localhost",
    ],
)
def test_local_page_origins_are_served(client, origin):
    resp = client.put("/api/v1/watchlist", json={"terms": []}, headers={"origin": origin})
    assert resp.status_code == 200


def test_page_served_from_a_lan_address_may_call_its_own_server(client):
    headers = {"host": "192.168.0.12:8000", "origin": "http://192.168.0.12:8000"}
    assert client.put("/api/v1/watchlist", json={"terms": []}, headers=headers).status_code == 200

    headers["origin"] = "http://192.168.0.99:8000"
    assert client.put("/api/v1/watchlist", json={"terms": []}, headers=headers).status_code == 403


def test_token_mode_still_refuses_foreign_host(tmp_path):
    client = TestClient(create_app(sessions_dir=tmp_path / "sessions", app_token="secret"))
    resp = client.get(
        "/api/v1/watchlist",
        headers={"host": "evil.example:8000", "x-blackbar-token": "secret"},
    )
    assert resp.status_code == 403
