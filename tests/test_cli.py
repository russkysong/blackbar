"""CLI preflight must not reuse the proof-only LibreOffice filter."""

from __future__ import annotations

from redactor import cli


def test_cli_legacy_conversion_uses_legacy_soffice_status(monkeypatch, tmp_path, capsys):
    seen: dict[str, bool] = {}

    def fake_status(for_proofs: bool = True):
        seen["for_proofs"] = for_proofs
        return False, "LibreOffice is not enabled in REDACTOR_PROOF_BACKENDS"

    monkeypatch.setattr("redactor.office.convert.soffice_status", fake_status)
    doc = tmp_path / "memo.doc"
    doc.write_bytes(b"legacy-doc")
    rc = cli.main(["redact", str(doc)])
    assert seen["for_proofs"] is False
    assert rc == 1
    err = capsys.readouterr().err
    assert "LibreOffice is not enabled in REDACTOR_PROOF_BACKENDS" in err
