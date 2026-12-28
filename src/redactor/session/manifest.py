"""Build the export manifest — the auditable record of a redaction session."""

from __future__ import annotations

import hashlib
from pathlib import Path

from redactor import __version__
from redactor.config import get_settings
from redactor.models import Manifest, ProposalStatus
from redactor.pdf.document import sha256_file
from redactor.session.store import DocumentState


def build_receipt(manifest: Manifest) -> dict:
    """Shareable receipt. Explicit allowlist: never serialize source text,
    filenames, proposals, replacements, warnings, notes, or vault identity.
    The output hash binds this receipt to the verified PDF only.
    """
    return {
        "schema_version": 1,
        "tool_version": manifest.tool_version,
        "created_at": manifest.created_at.isoformat(),
        "output_sha256": manifest.output_sha256,
        "accepted_count": manifest.accepted_count,
        "rejected_count": manifest.rejected_count,
        "review_complete": manifest.review_complete,
        "unattended_accept_all": manifest.unattended_accept_all,
        "extraction_safe": manifest.extraction_safe,
        "source_had_covered_text": manifest.source_had_covered_text,
        # Flatten export record: style + per-page pixel hashes. Page hashes are
        # pixel digests — no text — so they stay receipt-safe.
        **({"flatten": True, "flatten_page_hashes": [h for h in manifest.flatten_page_hashes
                                                     if isinstance(h, str) and h]}
           if manifest.flatten else {}),
        "verification": {
            "extraction_safe": manifest.extraction_safe,
            "extractors": [item for item in manifest.verification.get("extractors", [])
                           if isinstance(item, str) and item in {"fitz get_text", "pdfminer", "fitz search_for", "metadata",
                                       "native office re-read", "raster pixel comparison",
                                       "tesseract re-ocr", "paddle re-ocr",
                                       "tesseract embedded image re-ocr", "paddle embedded image re-ocr"}],
            **{key: [page for page in manifest.verification.get(key, [])
                     if type(page) is int and 0 <= page < manifest.page_count]
               for key in ("ocr_pages_checked", "raster_pages_checked", "embedded_image_ocr_pages_checked")},
        },
        "scope": "Checks cover accepted redactions in the PDF; they do not guarantee "
                 "that all sensitive content was detected or reviewed. Unreviewed "
                 "text and images may remain. Attachments, bookmarks, links and "
                 "annotations are removed from the PDF.",
    }


def _vault_fingerprint(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def detection_profile_for(state: DocumentState) -> dict:
    """Non-PII snapshot of what ran for detection (for the audit trail)."""
    if state.detection.profile:
        from copy import deepcopy
        return deepcopy(state.detection.profile)
    mode = state.detection.mode or "deterministic"
    level = state.detection.level or (
        "thorough" if mode == "enhanced" else "standard"
    )
    profile: dict = {
        "level": level,
        "mode": mode,
        "provenance": "legacy_unknown",
        "document_kind": state.meta.kind,
    }
    if state.detection.warnings:
        # Warnings are operator-facing status (OCR used, optional detectors
        # missing) — no span text is stored there by design.
        profile["warnings"] = list(state.detection.warnings)
    return profile


def verification_report(
    extraction_safe: bool,
    *,
    ocr_pages: list[int] | None = None,
    office_native_reread: bool = False,
    raster_pages: list[int] | None = None,
    embedded_image_ocr_pages: list[int] | None = None,
    text_search: bool = True,
) -> dict:
    extractors = ["fitz get_text", "pdfminer"]
    if text_search:
        extractors.append("fitz search_for")
    extractors.append("metadata")
    backend = "paddle" if get_settings().ocr_backend.strip().lower() == "paddle" else "tesseract"
    if ocr_pages:
        extractors.append(f"{backend} re-ocr")
    if office_native_reread:
        extractors.append("native office re-read")
    if raster_pages:
        extractors.append("raster pixel comparison")
    if embedded_image_ocr_pages:
        extractors.append(f"{backend} embedded image re-ocr")
    return {
        "extraction_safe": extraction_safe,
        "extractors": extractors,
        "ocr_pages_checked": list(ocr_pages or []),
        "raster_pages_checked": list(raster_pages or []),
        "embedded_image_ocr_pages_checked": list(embedded_image_ocr_pages or []),
    }


def build_manifest(
    state: DocumentState,
    output_pdf: Path,
    extraction_safe: bool,
    notes: list[str] | None = None,
    *,
    ocr_pages: list[int] | None = None,
    office_native_reread: bool = False,
    unattended_accept_all: bool = False,
    raster_pages: list[int] | None = None,
    embedded_image_ocr_pages: list[int] | None = None,
) -> Manifest:
    accepted = [p for p in state.proposals if p.status is ProposalStatus.ACCEPTED]
    rejected = [p for p in state.proposals if p.status is ProposalStatus.REJECTED]
    pending = [p for p in state.proposals if p.status is ProposalStatus.PROPOSED]
    settings = get_settings()
    return Manifest(
        schema_version=2,
        tool_version=__version__,
        input_filename=state.meta.filename,
        input_sha256=state.meta.sha256,
        output_sha256=sha256_file(output_pdf),
        page_count=state.meta.page_count,
        proposals=state.proposals,
        accepted_count=len(accepted),
        rejected_count=len(rejected),
        extraction_safe=extraction_safe,
        notes=list(notes or []),
        detection_profile=detection_profile_for(state),
        verification=verification_report(
            extraction_safe,
            ocr_pages=ocr_pages,
            office_native_reread=office_native_reread,
            raster_pages=raster_pages,
            embedded_image_ocr_pages=embedded_image_ocr_pages,
            text_search=any(p.span and p.span.text.strip() for p in accepted),
        ),
        review_complete=len(pending) == 0,
        unattended_accept_all=unattended_accept_all,
        vault_fingerprint=_vault_fingerprint(settings.pseudonyms_path),
        source_had_covered_text=state.meta.source_had_covered_text,
    )
