"""Binary .hwp through hwpforge -> native HWPX path (no LibreOffice)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import redactor.office.convert as convert_mod
from redactor.hwpx import from_hwp
from redactor.hwpx.document import read_hwpx_text
from redactor.session.store import SessionStore

sys.path.insert(0, str(Path(__file__).parent))
from test_hwpx import make_hwpx  # noqa: E402

OLE = b"\xd0\xcf\x11\xe0" + b"\x00" * 64


def _fake_hwpforge(monkeypatch, tmp_path, warnings=()):
    package = make_hwpx(tmp_path / "converted.hwpx").read_bytes()
    calls = []

    def convert_hwp5(data, *, carry_layout_cache=True):
        calls.append(carry_layout_cache)
        return SimpleNamespace(
            document=SimpleNamespace(to_bytes=lambda: package),
            report={"warnings": list(warnings)},
        )

    monkeypatch.setitem(sys.modules, "hwpforge", SimpleNamespace(convert_hwp5=convert_hwp5))
    monkeypatch.setattr(from_hwp, "hwp_converter_available", lambda: True)
    monkeypatch.setattr(convert_mod, "soffice_status", lambda *a, **k: (False, "blocked"))
    return calls


def test_hwp_becomes_a_native_hwpx_session(monkeypatch, tmp_path):
    calls = _fake_hwpforge(
        monkeypatch, tmp_path, [{"code": "PROJECTION_FALLBACK", "message": "font class"}]
    )
    store = SessionStore(tmp_path / "s")
    doc_id = store.create_document("계약.hwp", OLE)
    meta = store.load(doc_id).meta
    assert meta.kind == "hwpx" and meta.filename == "계약.hwp"
    assert calls == [False]  # Blackbar lays HWPX out itself
    assert "Party A: Globex Industries" in read_hwpx_text(store.original_office(doc_id, "hwpx"))


def test_hwp_that_would_drop_a_picture_is_refused(monkeypatch, tmp_path):
    _fake_hwpforge(
        monkeypatch,
        tmp_path,
        [{"code": "DROPPED_CONTROL", "message": "image: extension 'tiff' is not a supported image"}],
    )
    store = SessionStore(tmp_path / "s")
    with pytest.raises(from_hwp.HwpConversionError, match="DROPPED_CONTROL"):
        store.create_document("letter.hwp", OLE)
    assert not any((tmp_path / "s").rglob("*.json"))


def test_api_accepts_hwp_and_explains_a_lossy_one(monkeypatch, tmp_path):
    from redactor.api.app import create_app

    _fake_hwpforge(monkeypatch, tmp_path)
    client = TestClient(create_app(sessions_dir=tmp_path / "s"))
    ok = client.post("/api/v1/documents", files={"file": ("a.hwp", OLE, "application/x-hwp")})
    assert ok.status_code == 200, ok.text
    assert ok.json()["meta"]["kind"] == "hwpx"
    assert client.get("/api/v1/config").json()["tools"]["hwp"] is True

    _fake_hwpforge(monkeypatch, tmp_path, [{"code": "DROPPED_CONTROL", "message": "x"}])
    bad = client.post("/api/v1/documents", files={"file": ("b.hwp", OLE, "application/x-hwp")})
    assert bad.status_code == 422
    message = bad.json()["detail"]["message"]
    assert "b.hwp" in message and "Save As" in message and ".hwpx" in message


def test_converter_crash_becomes_a_refusal(monkeypatch, tmp_path):
    _fake_hwpforge(monkeypatch, tmp_path)

    def boom(data, **_kw):
        raise BaseException("panic in native code")

    monkeypatch.setitem(sys.modules, "hwpforge", SimpleNamespace(convert_hwp5=boom))
    with pytest.raises(from_hwp.HwpConversionError):
        from_hwp.convert_hwp_to_hwpx(OLE)


@pytest.mark.skipif(
    not os.environ.get("REDACTOR_TEST_LOCAL_DOCUMENTS"),
    reason="reads real documents; set REDACTOR_TEST_LOCAL_DOCUMENTS to their folder",
)
def test_real_hwp_files_open_when_present(tmp_path):
    """Owner-machine smoke: local .hwp samples convert, or refuse with a reason."""
    if not from_hwp.hwp_converter_available():
        pytest.skip("hwpforge not installed")
    samples = sorted(Path(os.environ["REDACTOR_TEST_LOCAL_DOCUMENTS"]).expanduser().rglob("*.hwp"))[:4]
    if not samples:
        pytest.skip("no local .hwp samples")
    opened = 0
    for sample in samples:
        try:
            data = from_hwp.convert_hwp_to_hwpx(sample.read_bytes())
        except from_hwp.HwpConversionError as exc:
            assert "DROPPED" in str(exc) or "could not read" in str(exc)
            continue
        out = tmp_path / f"{opened}.hwpx"
        out.write_bytes(data)
        assert read_hwpx_text(out).strip()
        opened += 1
    assert opened
