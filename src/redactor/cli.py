"""Command-line entry points: `redactor serve` and `redactor redact`.

`redact` is the headless pipeline: detect -> accept everything -> export with
the same safety gate as the UI. Useful for batch runs and the premise
experiment; the review UI remains the intended workflow for real redactions.
"""

from __future__ import annotations

import argparse
import json
import secrets
import socket
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from urllib.parse import quote, urlsplit

from redactor.quiet import import_fitz_quietly

import_fitz_quietly()

from redactor.api.app import FRONTEND_DIST, create_app  # noqa: E402
from redactor.api.schemas import Address  # noqa: E402
from redactor.batch import run_batch  # noqa: E402
from redactor.config import get_settings  # noqa: E402
from redactor.parts.installer import remove_leftovers  # noqa: E402
from redactor.parts.status import all_parts  # noqa: E402
from redactor.parts.store import activate  # noqa: E402
from redactor.startup import Startup, when_answering  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    activate()

    if args.command == "doctor":
        return _doctor()

    if args.command == "serve":
        settings = get_settings()
        if not args.app_mode and not FRONTEND_DIST.is_dir():
            print(
                "frontend/dist not found — build the UI first:\n"
                "  cd frontend && npm install && npm run build",
                file=sys.stderr,
            )
            return 1
        import uvicorn

        try:
            host, port, app_token, url = _serve_options(args, settings)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        moved = args.port is None and not args.app_mode and port != settings.port
        return _serve(uvicorn, host, port, app_token, url, args.open_browser, moved)

    if args.command == "redact":
        return _redact(args)
    if args.command == "leaks":
        return _leaks(args)
    return _batch(args)


def build_parser() -> argparse.ArgumentParser:
    """The full argument parser, shared by `main` and `redactor batch`."""
    parser = argparse.ArgumentParser(
        prog="redactor",
        description="Blackbar: localhost document redaction for AI-safe sharing",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "doctor",
        help="Check local environment (Python, spaCy model, LibreOffice, tesseract)",
    )

    serve = sub.add_parser("serve", help="Start Blackbar in your browser")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument(
        "--open",
        action="store_true",
        dest="open_browser",
        default=True,
        help=argparse.SUPPRESS,
    )
    serve.add_argument(
        "--no-open",
        action="store_false",
        dest="open_browser",
        default=True,
        help="Start the localhost server without opening a browser window",
    )
    serve.add_argument(
        "--app-mode",
        action="store_true",
        help="Start with desktop-app local token protection",
    )
    serve.add_argument(
        "--app-token",
        default=None,
        help=argparse.SUPPRESS,
    )

    redact = sub.add_parser(
        "redact",
        help="Headless redaction: detect, accept all, export (unattended — not for counsel review)",
    )
    redact.add_argument(
        "input",
        help="Input document path (PDF, DOC/DOCX, PPTX, XLSX, HTML, Markdown, or image)",
    )
    _add_redact_arguments(redact)

    leaks = sub.add_parser(
        "leaks",
        help="X-ray a file: report text hidden under opaque fills (before any redaction)",
    )
    leaks.add_argument(
        "input",
        help="File to scan (PDF, or an office source scanned via its proof)",
    )

    batch = sub.add_parser(
        "batch",
        help="Redact many files in ONE process (shared detection engine; faster "
        "than running `redact` per file)",
    )
    batch.add_argument(
        "inputs",
        nargs="+",
        help="Files or directories; directories expand to every supported file",
    )
    _add_redact_arguments(batch)

    return parser


def _add_redact_arguments(sub_parser) -> None:
    """The shared redaction options, used by both `redact` and `batch`."""
    sub_parser.add_argument("-o", "--out", default=None,
                            help="Output file (default: INPUT_stem_redacted.pdf)")
    sub_parser.add_argument(
        "--thorough",
        action="store_true",
        help="Use Thorough detection level (standard + Deep Scan) when the "
        "environment supports it",
    )
    sub_parser.add_argument(
        "--deep",
        action="store_true",
        help="Deprecated alias for --thorough (the old name)",
    )
    sub_parser.add_argument(
        "--mode",
        choices=["regex", "deterministic", "enhanced"],
        default=None,
        help="Detection engine mode: regex (patterns+structure only), "
        "deterministic (standard + NER), enhanced (adds Deep Scan). "
        "Overrides --thorough.",
    )
    sub_parser.add_argument(
        "--alias-labels",
        action="store_true",
        help="Replace redacted text with stable role labels instead of boxes "
        "(real extractable text, e.g. 'a PERSON', 'an ORG')",
    )
    sub_parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace redacted text with stable realistic pseudonyms (real extractable "
        "text + substitution marker); writes a sensitive legend.json next to the output",
    )
    sub_parser.add_argument(
        "--acknowledge-scanned",
        action="store_true",
        help="Export even when scanned/image-only pages were found (their content is NOT redacted)",
    )
    sub_parser.add_argument(
        "--flatten",
        action="store_true",
        help="Rebuild each page as 300 dpi pixels with no text layer "
        "(nothing selectable, searchable or copyable)",
    )
    sub_parser.add_argument(
        "--require-reviewed",
        action="store_true",
        help="Refuse export while any proposal is still unreviewed (PROPOSED) "
        "instead of auto-accepting everything",
    )
    sub_parser.add_argument(
        "--policy",
        metavar="POLICY.json",
        default=None,
        help="Named redaction policy: per-category strategies "
        "(black, label, pseudonym, mask, hash) plus a hash salt. A policy "
        "without a salt is given a random one, written back to the file so "
        "later exports hash identically.",
    )


def _gather_inputs(inputs: list[str]) -> list[Path]:
    """Expand CLI arguments into concrete files (directories walk sorted)."""
    from redactor.office.registry import OFFICE_KINDS
    from redactor.session.store import IMAGE_EXTS

    supported = {".pdf", *("." + ext for ext in OFFICE_KINDS), *("." + ext for ext in IMAGE_EXTS)}
    paths: list[Path] = []
    for raw in inputs:
        path = Path(raw)
        if path.is_dir():
            paths.extend(sorted(p for p in path.rglob("*")
                                if p.is_file() and p.suffix.lower() in supported))
        elif path.is_file():
            paths.append(path)
        else:
            raise SystemExit(f"blackbar: not found: {raw}")
    if not paths:
        raise SystemExit("blackbar: no supported files to redact")
    return paths


def _batch(args) -> int:
    """`redactor batch`: one process, one engine cache, many files."""
    paths = _gather_inputs(args.inputs)
    out_dir = Path(args.out).expanduser() if args.out else None
    return run_batch(paths, out_dir, args)


def _doctor() -> int:
    """Print local environment readiness; exit 1 if required pieces are missing."""
    from importlib.util import find_spec

    from redactor import __version__
    from redactor.config import get_settings
    from redactor.ocr.engine import ocr_available, tesseract_available
    from redactor.ocr.paddle import paddle_available
    from redactor.office.convert import soffice_status

    settings = get_settings()
    # (name, required, ok, detail)
    rows: list[tuple[str, bool, bool, str]] = []

    rows.append(("blackbar", True, True, f"v{__version__}"))
    rows.append(("python", True, True, sys.version.split()[0]))

    try:
        import spacy

        spacy.load(settings.spacy_model)
        rows.append(("spacy model", True, True, settings.spacy_model))
    except Exception as exc:
        rows.append(
            (
                "spacy model",
                True,
                False,
                f"{settings.spacy_model} missing — python -m spacy download "
                f"{settings.spacy_model} ({exc})",
            )
        )

    try:
        import spacy

        spacy.load(settings.korean_spacy_model)
        rows.append(("Korean NER", True, True, settings.korean_spacy_model))
    except Exception as exc:
        rows.append(
            (
                "Korean NER",
                True,
                False,
                f"{settings.korean_spacy_model} missing — python -m spacy download "
                f"{settings.korean_spacy_model} ({exc})",
            )
        )

    try:
        import spacy

        spacy.load(settings.multilingual_model)
        rows.append(("multilingual NER", False, True, settings.multilingual_model))
    except Exception:
        rows.append(
            (
                "multilingual NER",
                False,
                False,
                f"{settings.multilingual_model} not installed (optional)",
            )
        )

    lo_ok, diagnostic = soffice_status()
    rows.append(
        (
            "LibreOffice",
            False,
            lo_ok,
            "ready for reader-faithful proofs and .doc/.hwp"
            if lo_ok
            else (
                (diagnostic or "missing")
                + " (.docx/.pptx/.xlsx/.hwpx/.html/.md still work; needed for .doc/.hwp)"
            ),
        )
    )
    tess = tesseract_available()
    rows.append(
        (
            "tesseract",
            False,
            tess,
            "ready for OCR" if tess else "missing (optional for clean digital PDFs)",
        )
    )
    paddle = paddle_available()
    rows.append(
        (
            "paddleocr",
            False,
            paddle,
            "installed (optional OCR backend; set REDACTOR_OCR_BACKEND=paddle "
            "and REDACTOR_OCR_LANG explicitly; auto language still needs tesseract)"
            if paddle
            else "not installed (optional; pip install 'blackbar[ocr-paddle]')",
        )
    )
    ocr_ok = ocr_available()
    backend = settings.ocr_backend
    rows.append(
        (
            "ocr backend",
            False,
            ocr_ok,
            f"{backend} ready" if ocr_ok else f"{backend} unavailable",
        )
    )
    pres = find_spec("presidio_analyzer") is not None
    rows.append(
        ("presidio", False, pres, "installed" if pres else "not installed (optional Deep scan)")
    )
    gli = find_spec("gliner") is not None
    rows.append(
        ("gliner", False, gli, "installed" if gli else "not installed (optional Deep scan)")
    )
    frontend_ok = FRONTEND_DIST.is_dir()
    rows.append(
        (
            "frontend build",
            True,
            frontend_ok,
            str(FRONTEND_DIST) if frontend_ok else "frontend/dist missing — npm run build",
        )
    )

    print("Blackbar doctor")
    required_fail = False
    for name, required, ok, detail in rows:
        if ok:
            mark = "ok"
        elif required:
            mark = "FAIL"
            required_fail = True
        else:
            mark = "warn"
        print(f"  [{mark:4}] {name}: {detail}")

    if required_fail:
        print("\nRequired pieces missing. See docs/INSTALL.md.", file=sys.stderr)
        return 1
    print("\nEnvironment looks ready for localhost review.")
    return 0


def _serve(
    uvicorn, host: str, port: int, app_token: str | None, url: str, open_browser: bool, moved: bool
) -> int:
    from redactor.service import warm_standard_engine

    remove_leftovers()
    app = create_app(app_token=app_token)
    app.state.startup = startup = Startup()
    app.state.address = Address(
        host=urlsplit(url).netloc,
        this_computer_only=host == "localhost" or host.startswith("127.") or host == "::1",
        usual_port_taken=moved,
    )

    def announce() -> None:
        print("Blackbar is running. Your browser opens by itself." if open_browser else "Blackbar is running.")
        print(f"  Address: {url}")
        print("  Documents stay on this computer. To stop Blackbar, close this window.", flush=True)
        if open_browser:
            webbrowser.open(url)

    stopped = threading.Event()
    threading.Thread(
        target=when_answering,
        args=(port, app.state.instance, announce, stopped),
        kwargs={"host": urlsplit(url).hostname or "127.0.0.1"},
        daemon=True,
    ).start()
    # KO/XX models stay lazy until needed.
    threading.Thread(target=startup.run, args=(warm_standard_engine, all_parts), daemon=True).start()
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        stopped.set()
    print("Blackbar has stopped.", flush=True)
    return 0


def _serve_options(args, settings) -> tuple[str, int, str | None, str]:
    if not args.app_mode:
        host = args.host or settings.host
        port = args.port or settings.port
        if args.port is None and not _port_free(port):
            preferred = port
            port = _free_port()
            print(
                f"Another program is using Blackbar's usual address, so this time it is on port {port}.",
                file=sys.stderr,
            )
        browse_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        return host, port, None, f"http://{browse_host}:{port}"

    if args.host and args.host not in ("127.0.0.1", "localhost"):
        raise ValueError("--app-mode only supports 127.0.0.1/localhost")
    host = "127.0.0.1"
    port = args.port if args.port not in (None, 0) else _free_port()
    token = args.app_token or _read_app_token_file(settings.app_token_file) or secrets.token_urlsafe(32)
    return host, port, token, f"http://127.0.0.1:{port}#bb_token={quote(token)}"


def _read_app_token_file(path: Path | None) -> str | None:
    if path is None:
        return None
    token = path.read_text(encoding="utf-8").strip()
    if not token:
        raise ValueError("app token file is empty")
    return token


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sys.platform != "win32":
            # Connections of a Blackbar that just stopped linger for a while.
            # Without this a restart moves to another port and open tabs lose it.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _leaks(args) -> int:
    """X-ray a file: text hidden under opaque fills, reported before redaction.

    The scan answers one question about the UPLOADED file: is there text an
    opaque rectangle covers? It never refuses and never mutates anything.
    """
    from redactor.pdf.bad_redactions import scan_source

    input_path = Path(args.input)
    if not input_path.is_file():
        print(f"no such file: {input_path}", file=sys.stderr)
        return 1

    suffix = input_path.suffix.lower().lstrip(".")
    source = input_path
    if suffix in ("doc", "docx", "hwp", "hwpx", "pptx", "xlsx", "html", "htm", "md", "markdown"):
        # Office sources have no drawing-layer coverage of their own; scan
        # the mandatory PDF proof instead, which mirrors the page content.
        needs_libreoffice = suffix == "doc" or (suffix == "hwp" and not _hwp_native(input_path))
        if needs_libreoffice:
            from redactor.office.convert import soffice_status

            ok, diagnostic = soffice_status(for_proofs=False)
            if not ok:
                print(diagnostic or f"{suffix.upper()} needs LibreOffice for conversion.",
                      file=sys.stderr)
                return 1
        from redactor.config import get_settings
        from redactor.session.store import SessionStore

        store = SessionStore(get_settings().sessions_dir)
        # Upload renders the mandatory source proof (LibreOffice for .doc,
        # the file itself otherwise); that proof is the reviewable surface.
        doc_id = store.create_document(input_path.name, input_path.read_bytes())
        proof = store.source_proof_pdf(doc_id)
        source = proof if proof.exists() else input_path

    scan = scan_source(source)
    if not scan.source_had_covered_text:
        print("No text hidden under boxes — the source is clean.")
        return 0

    total = scan.leak_count
    print(f"{total} text run{'s' if total != 1 else ''} hidden under opaque fills:")
    for page_no in sorted(scan.pages):
        for leak in scan.pages[page_no]:
            x0, y0, x1, y1 = leak.bbox
            snippet = leak.text.strip()
            if len(snippet) > 60:
                snippet = snippet[:57] + "..."
            print(f"  page {page_no + 1}  [{x0:.0f},{y0:.0f},{x1:.0f},{y1:.0f}]  {snippet!r}")
    print("The export is still clean — this is about the uploaded file.")
    return 0


def _hwp_native(path: Path) -> bool:
    from redactor.hwpx.from_hwp import hwp_converter_available

    return hwp_converter_available()


def _redact(args) -> int:
    from redactor.models import ProposalStatus
    from redactor.service import ExportRefused, choose_mode, export_document, run_detection, unsure_note
    from redactor.session.store import SessionStore

    input_path = Path(args.input)
    if not input_path.is_file():
        print(f"no such file: {input_path}", file=sys.stderr)
        return 1
    suffix = input_path.suffix.lower().lstrip(".")
    from redactor.hwpx.from_hwp import hwp_converter_available

    hwp_native = suffix == "hwp" and hwp_converter_available()
    # The effective kind (used for the censored output filename) normalizes
    # aliases: .doc/.hwp -> docx (converted on load; .hwp -> hwpx with
    # hwpforge), .htm -> html, .markdown -> md.
    office_kind = {
        "doc": "docx",
        "hwp": "hwpx" if hwp_native else "docx",
        "htm": "html",
        "markdown": "md",
    }.get(suffix, suffix)
    is_office = suffix in (
        "doc", "docx", "hwp", "hwpx", "pptx", "xlsx", "html", "htm", "md", "markdown",
    )
    needs_libreoffice = suffix == "doc" or (suffix == "hwp" and not hwp_native)
    if needs_libreoffice:
        from redactor.office.convert import soffice_status

        ok, diagnostic = soffice_status(for_proofs=False)
        if not ok:
            print(
                diagnostic
                or (
                    f"{suffix.upper()} needs LibreOffice for conversion and the "
                    "mandatory redacted PDF proof."
                ),
                file=sys.stderr,
            )
            return 1
    from redactor.session.store import IMAGE_EXTS

    is_image = suffix in IMAGE_EXTS
    default_out = input_path.with_stem(input_path.stem + "_redacted")
    if is_office or is_image:
        # Office proof and image redaction both produce a PDF as the output.
        default_out = default_out.with_suffix(".pdf")
    out_path = Path(args.out) if args.out else default_out

    settings = get_settings()
    thorough = bool(getattr(args, "thorough", False) or getattr(args, "deep", False))
    if args.mode:
        mode, warnings = args.mode, []
        level = "thorough" if args.mode == "enhanced" else "standard"
    else:
        level = "thorough" if thorough else "standard"
        mode, warnings = choose_mode(settings, level=level)
    print(f"detection level: {level} (mode={mode})")
    for w in warnings:
        print(f"WARNING: {w}", file=sys.stderr)

    if args.require_reviewed:
        print(
            "INFO: --require-reviewed: proposals still unreviewed after "
            "detection will refuse the export (review in `redactor serve`).",
            file=sys.stderr,
        )
    else:
        print(
            "WARNING: headless redact accepts ALL proposals without human review "
            "(unattended). Prefer `redactor serve` for confidential counsel work.",
            file=sys.stderr,
        )

    with tempfile.TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp))
        doc_id = store.create_document(input_path.name, input_path.read_bytes())

        state = store.load(doc_id)
        if state.meta.scanned_pages:
            pages = [s.page + 1 for s in state.meta.scanned_pages]
            print(
                f"WARNING: pages {pages} look scanned/image-only; their content "
                "is NOT detected or redacted until OCR runs.",
                file=sys.stderr,
            )

        run_detection(store, doc_id, mode=mode)

        with store.lock(doc_id):
            state = store.load(doc_id)
            if state.detection.error:
                print(f"detection failed: {state.detection.error}", file=sys.stderr)
                return 1
            for warning in state.detection.warnings:
                print(f"WARNING: {warning}", file=sys.stderr)
            if args.require_reviewed:
                pending = [
                    p for p in state.proposals
                    if p.status is ProposalStatus.PROPOSED
                ]
                if pending:
                    print(
                        f"export refused [review_incomplete]: {len(pending)} "
                        "proposal(s) still unreviewed — accept or reject all "
                        "proposals before export (use `redactor serve`, or drop "
                        "--require-reviewed to accept everything).",
                        file=sys.stderr,
                    )
                    return 1
            state.proposals = [
                p.model_copy(update={"status": ProposalStatus.ACCEPTED})
                for p in state.proposals
            ]
            unsure = unsure_note(state)
            if unsure:
                print(f"WARNING: {unsure}", file=sys.stderr)
            store.save(doc_id, state)
        print(f"proposals accepted: {len(state.proposals)}")

        export_mode = "replace" if args.replace else ("label" if args.alias_labels else "box")
        policy = None
        policy_path = getattr(args, "policy", None)
        if policy_path:
            from redactor.policies import ensure_salt, load_policy

            policy = ensure_salt(load_policy(Path(policy_path)))
            if not policy.salt:
                # ensure_salt always mints, so this is belt-and-braces; keep
                # the salt in the file so later exports hash identically.
                Path(policy_path).write_text(
                    json.dumps(policy.model_dump(), indent=2) + "\n"
                )
            named = ", ".join(
                f"{cat} -> {strategy}" for cat, strategy in sorted(policy.strategies.items())
            ) or "(none named)"
            print(f"policy: {policy_path} ({named}; default -> {policy.default})")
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
                    print(f"repeats found at export and accepted: {len(exc.missed)}")
        except ExportRefused as exc:
            print(f"export refused [{exc.code}]: {exc.detail}", file=sys.stderr)
            for leak in exc.leaks:
                print(f"  LEAK: {leak}", file=sys.stderr)
            return 1

        out_path.write_bytes(redacted.read_bytes())
        manifest_out = out_path.with_suffix(".manifest.json")
        manifest_out.write_bytes(manifest.read_bytes())
        manifest_out.chmod(0o600)
        receipt_out = out_path.with_suffix(".receipt.json")
        receipt_out.write_bytes(store.receipt_json(doc_id).read_bytes())
        print(f"extraction-safe: {result.safe}")
        print(f"redacted{' PDF proof' if is_office else ''}: {out_path}")
        print(f"verification receipt (no original text): {receipt_out}")
        print(f"manifest (SENSITIVE — contains originals; never share): {manifest_out}")
        if is_office:
            censored_out = out_path.with_suffix(f".censored.{office_kind}")
            censored_out.write_bytes(store.censored_office(doc_id, office_kind).read_bytes())
            print(
                f"censored {office_kind} (editable; prefer the PDF proof for sharing): "
                f"{censored_out}"
            )
        if export_mode == "replace":
            legend_out = out_path.with_suffix(".legend.json")
            legend_out.write_bytes(store.legend_json(doc_id).read_bytes())
            import os

            os.chmod(legend_out, 0o600)
            print(f"legend (SENSITIVE — contains originals): {legend_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
