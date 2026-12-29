"""Batch mode: one process, shared engine cache, many files."""

from __future__ import annotations

import json

import fitz

from redactor import cli
from redactor.cli import _gather_inputs
from redactor.session.store import SessionStore


def make_pdf(path, text: str) -> None:
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 72), text)
        doc.save(path)


def test_gather_inputs_expands_directories_and_files(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"x")
    (tmp_path / "b.pdf").write_bytes(b"x")
    (tmp_path / "c.txt").write_bytes(b"x")  # unsupported
    nested = tmp_path / "sub"
    nested.mkdir()
    (nested / "d.pdf").write_bytes(b"x")

    paths = _gather_inputs([str(tmp_path)])
    names = sorted(p.name for p in paths)
    assert names == ["a.pdf", "b.pdf", "d.pdf"]

    paths = _gather_inputs([str(tmp_path / "a.pdf"), str(nested / "d.pdf")])
    assert sorted(p.name for p in paths) == ["a.pdf", "d.pdf"]


def test_gather_inputs_rejects_missing(tmp_path):
    try:
        _gather_inputs([str(tmp_path / "ghost.pdf")])
    except SystemExit as exc:
        assert "not found" in str(exc)
    else:
        raise AssertionError("expected SystemExit")


def test_batch_redacts_every_file(tmp_path):
    for name, text in (("one.pdf", "Contract for Northwind Corp."),
                       ("two.pdf", "Invoice for 987-65-4301 with Northwind Inc.")):
        make_pdf(tmp_path / name, text)

    out_dir = tmp_path / "out"
    rc = cli.main(["batch", str(tmp_path), "-o", str(out_dir), "--mode", "regex"])
    assert rc == 0

    for stem in ("one", "two"):
        pdf = out_dir / f"{stem}_redacted.pdf"
        assert pdf.is_file()
        manifest = out_dir / f"{stem}.manifest.json"
        receipt = out_dir / f"{stem}.receipt.json"
        assert manifest.is_file() and receipt.is_file()
        # Manifest stays sensitive (0600); the redacted PDF is shareable.
        assert oct(manifest.stat().st_mode)[-3:] == "600"
        with fitz.open(pdf) as doc:
            assert doc.page_count == 1


def test_batch_survives_one_bad_file(tmp_path):
    make_pdf(tmp_path / "good.pdf", "Contract for Northwind Inc.")
    (tmp_path / "bad.pdf").write_bytes(b"not a pdf at all")

    out_dir = tmp_path / "out"
    rc = cli.main(["batch", str(tmp_path / "bad.pdf"), str(tmp_path / "good.pdf"),
                   "-o", str(out_dir), "--mode", "regex"])
    # One failure -> non-zero exit, but the good file still shipped.
    assert rc == 1
    assert (out_dir / "good_redacted.pdf").is_file()
    assert not (out_dir / "bad_redacted.pdf").exists()


def test_batch_writes_next_to_sources_without_out(tmp_path):
    make_pdf(tmp_path / "solo.pdf", "Invoice for Northwind Inc. at 123 Main St.")
    rc = cli.main(["batch", str(tmp_path / "solo.pdf"), "--mode", "regex"])
    assert rc == 0
    assert (tmp_path / "solo_redacted.pdf").is_file()
    manifest = tmp_path / "solo.manifest.json"
    assert manifest.is_file()
    assert json.loads(manifest.read_text())  # valid JSON


def test_batch_shared_store_reuses_engine(tmp_path, monkeypatch):
    """The point of batch mode: the engine is built once per process."""
    from redactor import service

    calls = []
    real_cached = service._cached_engine

    def counting_cached(mode: str):
        calls.append(mode)
        return real_cached(mode)

    monkeypatch.setattr(service, "_cached_engine", counting_cached)
    make_pdf(tmp_path / "one.pdf", "Contract for Northwind Inc.")
    make_pdf(tmp_path / "two.pdf", "Invoice for Northwind Inc.")

    rc = cli.main(["batch", str(tmp_path), "-o", str(tmp_path / "out"),
                   "--mode", "deterministic"])
    assert rc == 0
    # Both files redacted through the cached engine (>=1 cache hits expected;
    # the exact count depends on detection paths, so assert the invariant
    # instead: no fresh spacy load per file, i.e. the cache exists and is used).
    assert calls, "run_detection must go through _cached_engine"