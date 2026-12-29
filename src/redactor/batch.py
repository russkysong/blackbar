"""Batch redaction: run the headless `redact` pipeline over many files.

The CLI's `redact` command is one-file-at-a-time with a fresh temp session
store and temp dir per run. Batch mode runs a whole folder (or list of files)
in ONE process: the detection engine is cached at module level
(`service._cached_engine`), so the expensive spaCy load happens once instead
of once per file. That is the whole point — `redactor batch <folder>` should
be clearly faster than looping `redactor redact` over the same files.

Per-file behaviour mirrors `_redact` (accept-all export, same refusal codes),
but one failing document is recorded and the run continues. Output names
follow the redact sidecar convention:

    <stem>_redacted.pdf   + <stem>.manifest.json + <stem>.receipt.json
    <stem>.legend.json    (replace mode only)

`--out DIR` writes all outputs into DIR instead of next to each source.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from redactor.quiet import import_fitz_quietly

import_fitz_quietly()

from redactor.models import ProposalStatus  # noqa: E402
from redactor.policies import ensure_salt, load_policy  # noqa: E402
from redactor.service import (  # noqa: E402
    ExportRefused,
    choose_mode,
    export_document,
    run_detection,
    unsure_note,
)
from redactor.session.store import SessionStore  # noqa: E402


def _policy_from(args: argparse.Namespace):
    """Load --policy with salt handling, matching `_redact` exactly."""
    policy_path = getattr(args, "policy", None)
    if not policy_path:
        return None
    policy = ensure_salt(load_policy(Path(policy_path)))
    if not policy.salt:
        # ensure_salt always mints, so this is belt-and-braces; keep the salt
        # in the file so later exports hash identically.
        Path(policy_path).write_text(json.dumps(policy.model_dump(), indent=2) + "\n")
    named = ", ".join(
        f"{cat} -> {strategy}" for cat, strategy in sorted(policy.strategies.items())
    ) or "(none named)"
    print(f"policy: {policy_path} ({named}; default -> {policy.default})")
    return policy


def _export_mode(args: argparse.Namespace) -> str:
    return "replace" if getattr(args, "replace", False) else (
        "label" if getattr(args, "alias_labels", False) else "box")


def _choose_mode(args: argparse.Namespace):
    settings = _settings()
    if getattr(args, "mode", None):
        return args.mode, []
    thorough = bool(getattr(args, "thorough", False) or getattr(args, "deep", False))
    level = "thorough" if thorough else "standard"
    return choose_mode(settings, level=level)


def _settings():
    from redactor.config import get_settings

    return get_settings()


def run_batch(paths: list[Path], out_dir: Path | None, args: argparse.Namespace) -> int:
    """Redact every path; returns the process exit code (1 if any failed)."""
    policy = _policy_from(args)
    export_mode = _export_mode(args)
    total = len(paths)
    failures = 0
    started_all = time.monotonic()
    for index, input_path in enumerate(paths, start=1):
        stem = input_path.stem
        started = time.monotonic()
        try:
            _redact_one(input_path, export_mode, args, policy, out_dir)
        except Exception as exc:  # one bad file must not sink the batch
            failures += 1
            print(f"[{index}/{total}] {input_path.name}: ERROR: {exc}")
        elapsed = time.monotonic() - started
        if failures and index == total and failures > 1:
            pass  # the summary line below carries the count
        print(f"[{index}/{total}] {input_path.name} "
              f"({elapsed:.1f}s)")
    print(f"batch done: {total - failures}/{total} redacted in "
          f"{time.monotonic() - started_all:.1f}s")
    return 1 if failures else 0


def _redact_one(input_path: Path, export_mode: str, args: argparse.Namespace,
                policy, out_dir: Path | None) -> None:
    """The `_redact` pipeline for a single file, in the shared process.

    Raises on any refusal; `run_batch` catches and records the failure.
    """
    mode, warnings = _choose_mode(args)
    with tempfile.TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp))
        doc_id = store.create_document(input_path.name, input_path.read_bytes())

        state = store.load(doc_id)
        if state.meta.scanned_pages:
            print(f"  WARNING: pages "
                  f"{[s.page + 1 for s in state.meta.scanned_pages]} look "
                  "scanned/image-only; not detected or redacted until OCR.",
                  file=sys.stderr)

        run_detection(store, doc_id, mode=mode)
        for warning in warnings:
            print(f"  WARNING: {warning}", file=sys.stderr)

        with store.lock(doc_id):
            state = store.load(doc_id)
            if state.detection.error:
                raise RuntimeError(f"detection failed: {state.detection.error}")
            for warning in state.detection.warnings:
                print(f"  WARNING: {warning}", file=sys.stderr)
            if args.require_reviewed:
                pending = [p for p in state.proposals
                           if p.status is ProposalStatus.PROPOSED]
                if pending:
                    raise RuntimeError(
                        f"export refused [review_incomplete]: {len(pending)} "
                        "proposal(s) still unreviewed")
            state.proposals = [
                p.model_copy(update={"status": ProposalStatus.ACCEPTED})
                for p in state.proposals
            ]
            unsure = unsure_note(state)
            if unsure:
                print(f"  WARNING: {unsure}", file=sys.stderr)
            store.save(doc_id, state)
        print(f"  proposals accepted: {len(state.proposals)}")

        try:
            while True:
                try:
                    redacted, manifest, result = export_document(
                        store,
                        doc_id,
                        acknowledge_scanned=args.acknowledge_scanned,
                        mode=export_mode,
                        unattended_accept_all=True,
                        flatten=args.flatten,
                        policy=policy,
                    )
                    break
                except ExportRefused as exc:
                    if not exc.missed:
                        raise
                    # Each round accepts text at new places, so this ends.
                    with store.lock(doc_id):
                        state = store.load(doc_id)
                        for p in state.proposals:
                            p.status = ProposalStatus.ACCEPTED
                        store.save(doc_id, state)
                    print(f"  repeats found at export and accepted: {len(exc.missed)}")
        except ExportRefused as exc:
            raise RuntimeError(
                f"export refused [{exc.code}]: {exc.detail}") from exc

        # Publish the PDF + sidecars: next to the source, or into out_dir.
        stem = input_path.stem
        target = out_dir or input_path.parent
        target.mkdir(parents=True, exist_ok=True)
        _publish_file(redacted, target / (stem + "_redacted.pdf"))
        _publish_file(manifest, target / (stem + ".manifest.json"), chmod=True)
        _publish_file(store.receipt_json(doc_id), target / (stem + ".receipt.json"))
        if export_mode == "replace":
            _publish_file(store.legend_json(doc_id), target / (stem + ".legend.json"),
                          chmod=True)
        print(f"  extraction-safe: {result.safe}", file=sys.stderr)


def _publish_file(source: Path, target: Path, chmod: bool = False) -> None:
    target.write_bytes(source.read_bytes())
    if chmod:
        target.chmod(0o600)