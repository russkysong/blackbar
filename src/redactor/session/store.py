"""Per-document session storage.

Each uploaded document gets a workdir under settings.sessions_dir:

    {sessions_dir}/{doc_id}/
        original.pdf
        state.json          # DocumentState: meta, proposals, detection status
        preview.pdf         # server-rendered redacted preview (on demand)
        export/redacted.pdf
        export/manifest.json

State is server-authoritative: every review decision is persisted immediately,
so a browser refresh (or crash) loses nothing.
"""

from __future__ import annotations

import enum
import os
import re
import threading
import uuid
from pathlib import Path

from pydantic import BaseModel, Field

from redactor.models import DocumentMeta, Proposal

# Match the pseudonym vault: session originals/state must not be group/world-readable.
_OWNER_DIR_MODE = 0o700
_OWNER_FILE_MODE = 0o600


def _secure_dir(path: Path) -> None:
    try:
        os.chmod(path, _OWNER_DIR_MODE)
    except OSError:
        pass


def _secure_file(path: Path) -> None:
    try:
        os.chmod(path, _OWNER_FILE_MODE)
    except OSError:
        pass

# Raster image formats accepted as standalone documents (Wave W3). Each is
# converted to a single-page PDF on upload, then redacted by the scanned-PDF
# pipeline (OCR detection + pixel-destroying redaction + re-OCR verification).
IMAGE_EXTS = ("png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp")
_DOC_ID_RE = re.compile(r"^[a-f0-9]{12}$")


def _image_to_pdf_bytes(content: bytes, ext: str) -> bytes:
    """Wrap a raster image in a single-page PDF.

    Orientation is applied and EXIF, XMP and other image metadata are
    stripped before wrapping, so they cannot survive into the session PDF
    or a later export. The page stays image-only (scanned, OCR'd, and
    pixel-redacted).
    """
    import fitz

    from redactor.pdf.image_meta import strip_raster_bytes

    clean, clean_ext = strip_raster_bytes(content, ext)
    img = fitz.open(stream=clean, filetype=clean_ext)
    try:
        return img.convert_to_pdf()
    finally:
        img.close()


class DetectionStatus(str, enum.Enum):
    IDLE = "idle"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"


class DetectionState(BaseModel):
    status: DetectionStatus = DetectionStatus.IDLE
    # Deprecated placeholders: detection does not report real chunk progress.
    # Always left at 0 so UIs show indeterminate "Detecting…" not a fake bar.
    done_chunks: int = 0
    total_chunks: int = 0
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    # Last completed detection mode: regex | deterministic | enhanced.
    mode: str | None = None
    # Counsel-facing level: "standard" | "thorough" (see docs/DETECTION.md).
    level: str | None = None
    active_level: str | None = None
    # Last completed scan; preserve alongside its proposals if a rescan fails.
    profile: dict = Field(default_factory=dict)


class DocumentState(BaseModel):
    meta: DocumentMeta
    proposals: list[Proposal] = Field(default_factory=list)
    detection: DetectionState = Field(default_factory=DetectionState)
    exported: bool = False


class SessionStore:
    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        _secure_dir(self.base_dir)
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()

    def lock(self, doc_id: str) -> threading.RLock:
        with self._locks_guard:
            return self._locks.setdefault(doc_id, threading.RLock())

    # --- paths ---

    def doc_dir(self, doc_id: str) -> Path:
        if not _DOC_ID_RE.fullmatch(doc_id):
            raise ValueError("invalid document id")
        return self.base_dir / doc_id

    def original_pdf(self, doc_id: str) -> Path:
        return self.doc_dir(doc_id) / "original.pdf"

    def original_office(self, doc_id: str, kind: str) -> Path:
        return self.doc_dir(doc_id) / f"original.{kind}"

    def original_docx(self, doc_id: str) -> Path:  # back-compat shim
        return self.original_office(doc_id, "docx")

    def source_proof_pdf(self, doc_id: str) -> Path:
        # LibreOffice rendering of the original office file: the review surface
        # and the "before" side of proof verification.
        return self.doc_dir(doc_id) / "source_proof.pdf"

    def censored_office(self, doc_id: str, kind: str) -> Path:
        return self.export_dir(doc_id) / f"censored.{kind}"

    def censored_docx(self, doc_id: str) -> Path:  # back-compat shim
        return self.censored_office(doc_id, "docx")

    def render_pdf(self, doc_id: str, kind: str) -> Path:
        """The PDF the viewer and detection-located boxes refer to."""
        return self.original_pdf(doc_id) if kind == "pdf" else self.source_proof_pdf(doc_id)

    def preview_pdf(self, doc_id: str) -> Path:
        return self.doc_dir(doc_id) / "preview.pdf"

    def export_dir(self, doc_id: str) -> Path:
        return self.doc_dir(doc_id) / "export"

    def redacted_pdf(self, doc_id: str) -> Path:
        return self.export_dir(doc_id) / "redacted.pdf"

    def manifest_json(self, doc_id: str) -> Path:
        return self.export_dir(doc_id) / "manifest.json"

    def receipt_json(self, doc_id: str) -> Path:
        return self.export_dir(doc_id) / "receipt.json"

    def legend_json(self, doc_id: str) -> Path:
        # replace-mode original->fake mapping; as sensitive as the original
        return self.export_dir(doc_id) / "legend.json"

    def _state_path(self, doc_id: str) -> Path:
        return self.doc_dir(doc_id) / "state.json"

    # --- lifecycle ---

    def create_document(self, filename: str, content: bytes) -> str:
        doc_id = uuid.uuid4().hex[:12]
        doc_dir = self.doc_dir(doc_id)
        doc_dir.mkdir(parents=True)
        _secure_dir(doc_dir)

        from redactor.pdf.document import PdfDocument

        ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
        # Normalize format aliases to their canonical kind.
        ext = {"htm": "html", "markdown": "md"}.get(ext, ext)
        from redactor.office.registry import OFFICE_KINDS, ZIP_OFFICE_KINDS

        # A standalone image becomes a single-page PDF and is then handled as a
        # scanned PDF (OCR detection + pixel-destroying redaction). The original
        # image's sha256 is recorded for the audit trail.
        image_sha = None
        if ext in IMAGE_EXTS:
            import hashlib

            image_sha = hashlib.sha256(content).hexdigest()
            content = _image_to_pdf_bytes(content, ext)
            ext = "pdf"

        # Binary Hangul .hwp converts to .hwpx with hwpforge when installed,
        # then follows the native HWPX path (censored .hwpx + layout proof).
        doc_sha = None
        if ext == "hwp":
            from redactor.hwpx.from_hwp import convert_hwp_to_hwpx, hwp_converter_available

            if hwp_converter_available():
                import hashlib

                doc_sha = hashlib.sha256(content).hexdigest()
                content = convert_hwp_to_hwpx(content)
                ext = "hwpx"

        # Legacy .doc (and .hwp without hwpforge) have no native reader;
        # convert to .docx via LibreOffice up front, then treat like an
        # uploaded .docx. The original upload's sha256 is still recorded.
        if ext in ("doc", "hwp"):
            import hashlib
            import tempfile

            from redactor.office.convert import convert_to_docx

            doc_sha = hashlib.sha256(content).hexdigest()
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / f"in.{ext}"
                src.write_bytes(content)
                converted = convert_to_docx(src, Path(tmp) / "out.docx")
                content = converted.read_bytes()
            ext = "docx"

        if ext in OFFICE_KINDS:
            import hashlib

            upload_sha = hashlib.sha256(content).hexdigest()
            original = self.original_office(doc_id, ext)
            original.write_bytes(content)
            _secure_file(original)
            if ext == "html":
                from redactor.web.html_doc import harden_html

                harden_html(original)
            elif ext in ZIP_OFFICE_KINDS:
                from redactor.office.ooxml_rels import neutralize_leaking_rels

                neutralize_leaking_rels(original, [])
            # The proof is mandatory: a failed conversion fails the upload
            # (ConversionError propagates) rather than producing a document
            # that could never be safely exported.
            from redactor.office.convert import convert_to_pdf, validate_korean_proof
            from redactor.office.registry import get_format

            try:
                convert_to_pdf(original, self.source_proof_pdf(doc_id))
            except Exception:
                import shutil

                shutil.rmtree(doc_dir, ignore_errors=True)
                raise
            native_text = get_format(ext).read_text(original)
            if any("가" <= ch <= "힣" for ch in native_text):
                try:
                    validate_korean_proof(native_text, self.source_proof_pdf(doc_id))
                except Exception:
                    # An unsafe proof must not leave an orphaned review session.
                    import shutil

                    shutil.rmtree(doc_dir, ignore_errors=True)
                    raise
            with PdfDocument(self.source_proof_pdf(doc_id)) as pdoc:
                meta = pdoc.meta(doc_id, filename)
            meta = meta.model_copy(
                update={
                    "kind": ext,
                    # record the ORIGINAL upload's hash (the .doc when converted)
                    "sha256": doc_sha or upload_sha,
                    # scanned-page detection is meaningless on a converted
                    # proof — the text comes from the office file itself
                    "scanned_pages": [],
                }
            )
        else:
            original_pdf = self.original_pdf(doc_id)
            original_pdf.write_bytes(content)
            _secure_file(original_pdf)
            with PdfDocument(original_pdf) as pdoc:
                meta = pdoc.meta(doc_id, filename)
            # X-ray leak scan on the uploaded original: text hidden under
            # opaque fills (a "blackbox" the author drew) is reported, never
            # refused. Reports only; the route re-scans on demand.
            from redactor.pdf.bad_redactions import scan_pdf

            if scan_pdf(original_pdf).source_had_covered_text:
                meta = meta.model_copy(update={"source_had_covered_text": True})
            if image_sha:  # record the ORIGINAL image's hash, not the wrapper PDF's
                meta = meta.model_copy(update={"sha256": image_sha})
        proof = self.source_proof_pdf(doc_id)
        if proof.is_file():
            _secure_file(proof)
        state = DocumentState(meta=meta)
        if ext in OFFICE_KINDS:
            from redactor.office.convert import native_proof_warning

            warning = native_proof_warning(self.source_proof_pdf(doc_id))
            if warning:
                state.detection.warnings.append(warning)
        self.save(doc_id, state)
        return doc_id

    def exists(self, doc_id: str) -> bool:
        try:
            path = self._state_path(doc_id)
        except ValueError:
            return False
        return path.is_file()

    def load(self, doc_id: str) -> DocumentState:
        return DocumentState.model_validate_json(self._state_path(doc_id).read_text())

    def save(self, doc_id: str, state: DocumentState) -> None:
        path = self._state_path(doc_id)
        if path.is_file():
            previous = self.load(doc_id)
            # Revoke only when an export exists to revoke — skip deep compares
            # on the hot path while review is still in progress (not exported).
            if previous.exported and (
                previous.meta != state.meta
                or previous.proposals != state.proposals
                or previous.detection != state.detection
            ):
                state.exported = False
                self.remove_exports(doc_id)
        tmp = path.with_suffix(".json.tmp")
        # Compact JSON on hot saves (no indent) — state.json can be MBs of proposals.
        tmp.write_text(state.model_dump_json())
        _secure_file(tmp)
        tmp.replace(path)
        _secure_file(path)
        export = self.export_dir(doc_id)
        if export.is_dir():
            _secure_dir(export)
            for child in export.iterdir():
                if child.is_file():
                    _secure_file(child)

    def remove_exports(self, doc_id: str) -> None:
        """Discard stale or partially written artifacts; caller holds doc lock."""
        import shutil

        directory = self.export_dir(doc_id)
        if directory.exists():
            shutil.rmtree(directory)

    def list_documents(self) -> list[str]:
        return sorted(
            p.name for p in self.base_dir.iterdir() if (p / "state.json").is_file()
        )

    def delete_document(self, doc_id: str) -> bool:
        """Remove the document workdir (originals, state, exports). Returns
        True if something was deleted. Invalid ids raise ValueError."""
        import shutil

        from redactor.pdf.document import clear_pdf_index_cache

        path = self.doc_dir(doc_id)
        if not path.is_dir():
            return False
        # Drop word-index cache entries for this session's PDFs before unlink.
        for candidate in (
            self.original_pdf(doc_id),
            self.source_proof_pdf(doc_id),
        ):
            if candidate.is_file():
                clear_pdf_index_cache(candidate)
        shutil.rmtree(path)
        with self._locks_guard:
            self._locks.pop(doc_id, None)
        return True

    # --- watchlist (machine-wide, persists across documents) ---

    def _watchlist_path(self) -> Path:
        return self.base_dir / "watchlist.json"

    def load_watchlist(self) -> list[str]:
        import json

        path = self._watchlist_path()
        if not path.is_file():
            return []
        try:
            terms = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            return []
        return [t for t in terms if isinstance(t, str) and t.strip()]

    def save_watchlist(self, terms: list[str]) -> list[str]:
        import json

        cleaned = sorted({t.strip() for t in terms if t.strip()})
        path = self._watchlist_path()
        path.write_text(json.dumps(cleaned, indent=2) + "\n")
        _secure_file(path)
        return cleaned
