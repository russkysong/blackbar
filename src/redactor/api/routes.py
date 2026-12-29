"""All /api/v1 routes.

The app is a single-user localhost tool: jobs are threads, the job id is the
document id, and state lives in the SessionStore (server-authoritative).
"""

from __future__ import annotations

from importlib.util import find_spec
import os
from pathlib import Path
import shutil
import subprocess
import threading

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask

from redactor import service
from redactor.api.schemas import (
    BoxCreate,
    ConfigResponse,
    DetectRequest,
    DocumentResponse,
    ExportRequest,
    ExportResponse,
    ImageRegion,
    ImageRegionsResponse,
    JobStatus,
    LeakItem,
    LeakResponse,
    PreviewRequest,
    ProposalBulkPatch,
    ProposalList,
    ProposalPatch,
    RedactTextRequest,
    RedactTextResponse,
    RegionCreate,
    SearchResponse,
    StyleLabelsResponse,
    Watchlist,
)
from redactor.config import get_settings
from redactor.models import Proposal, ProposalStatus, RedactionBox
from redactor.ocr.engine import OcrError, ocr_available, tesseract_available
from redactor.office.convert import ConversionError, soffice_held_by_crash_guard, soffice_status
from redactor.session.store import SessionStore

router = APIRouter(prefix="/api/v1")
_UPLOAD_CHUNK_BYTES = 1024 * 1024


def _store(request: Request) -> SessionStore:
    return request.app.state.store


def _apply_twocolumn_consistency(
    store: SessionStore, doc_id: str, proposals: list[Proposal]
) -> list[Proposal]:
    """Keep Two Column EN/KO surfaces and short opposite-line partners aligned."""
    from redactor.office.registry import OFFICE_KINDS
    from redactor.pdf.document import PdfDocument
    from redactor.pdf.twocolumn import pair_twocolumn_proposals, sync_same_text_status

    state = store.load(doc_id)
    if state.meta.kind in OFFICE_KINDS:
        return sync_same_text_status(proposals)
    with PdfDocument(store.original_pdf(doc_id), ocr=True) as pdoc:
        proposals = pair_twocolumn_proposals(pdoc, proposals)
        return sync_same_text_status(proposals)


def _state_or_404(store: SessionStore, doc_id: str):
    if not store.exists(doc_id):
        raise HTTPException(404, f"unknown document {doc_id}")
    return store.load(doc_id)


def _format_bytes(value: int) -> str:
    if value >= 1024 * 1024:
        return f"{value / (1024 * 1024):.0f} MB"
    if value >= 1024:
        return f"{value / 1024:.0f} KB"
    return f"{value} bytes"


async def _read_upload(file: UploadFile) -> bytes:
    limit = get_settings().max_upload_bytes
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                413,
                f"file is too large; maximum upload size is {_format_bytes(limit)}",
            )
        chunks.append(chunk)
    return b"".join(chunks)


# --- documents ---------------------------------------------------------------


@router.post("/documents", response_model=DocumentResponse)
async def upload_document(request: Request, file: UploadFile) -> DocumentResponse:
    from redactor.session.store import IMAGE_EXTS

    name = (file.filename or "").lower()
    office_exts = tuple(f".{k}" for k in ("docx", "pptx", "xlsx", "hwpx"))
    text_exts = (".html", ".htm", ".md", ".markdown")
    image_exts = tuple(f".{k}" for k in IMAGE_EXTS)
    if not name.endswith(
        (".pdf", ".doc", ".hwp") + office_exts + text_exts + image_exts
    ):
        raise HTTPException(
            400,
            "only PDF, DOC, HWP, HWPX, DOCX, PPTX, XLSX, HTML, Markdown, and image "
            "(PNG/JPG/TIFF/BMP/GIF) files are supported",
        )
    content = await _read_upload(file)
    if name.endswith(".pdf") and not content.startswith(b"%PDF"):
        raise HTTPException(400, "file does not look like a PDF")
    if name.endswith(office_exts) and not content.startswith(b"PK\x03\x04"):
        raise HTTPException(400, "file does not look like an Office (zip) document")
    if name.endswith(".doc") and not content.startswith(b"\xd0\xcf\x11\xe0"):
        raise HTTPException(400, "file does not look like a legacy .doc")
    # Legacy formats have no native reader. Zip Office / HTML / Markdown write a
    # native text PDF when LibreOffice cannot run.
    if name.endswith((".doc", ".hwp")):
        from redactor.hwpx.from_hwp import hwp_converter_available
        from redactor.office.convert import soffice_status

        ok, _diagnostic = soffice_status(for_proofs=False)
        ok = ok or (name.endswith(".hwp") and hwp_converter_available())
        if not ok:
            # `redactor doctor` reports the technical reason; the upload says
            # what the file is and how to convert it.
            if name.endswith(".doc"):
                kind, app, targets = "an older Word file (.doc)", "Word", ".docx or PDF"
            else:
                kind, app, targets = (
                    "an older Hangul file (.hwp)", "Hancom Office (Hangul)", ".hwpx, .docx or PDF"
                )
            raise HTTPException(
                422,
                f"\u201c{file.filename}\u201d is {kind}. Blackbar cannot open this "
                f"format on this machine. Open it in {app}, choose File \u2192 Save As, "
                f"pick {targets}, then choose the new file here.",
            )
    store = _store(request)
    from redactor.hwpx.from_hwp import HwpConversionError

    try:
        doc_id = store.create_document(file.filename, content)
    except HwpConversionError as exc:
        raise HTTPException(
            422,
            f"\u201c{file.filename}\u201d could not be opened in full: {exc}. "
            "Open it in Hancom Office (Hangul), choose File \u2192 Save As, pick .hwpx, "
            "then choose the new file here.",
        ) from exc
    except ConversionError as exc:
        from redactor.api.errors import http_error

        raise http_error(422, "native_tool_failed", str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"could not open document: {exc}") from exc
    return _document_response(store, doc_id)


@router.get("/documents/{doc_id}", response_model=DocumentResponse)
def get_document(request: Request, doc_id: str) -> DocumentResponse:
    _state_or_404(_store(request), doc_id)
    return _document_response(_store(request), doc_id)


@router.delete("/documents/{doc_id}")
def delete_document(request: Request, doc_id: str) -> dict:
    """Wipe the session workdir (original, state, previews, exports)."""
    store = _store(request)
    _state_or_404(store, doc_id)
    with store.lock(doc_id):
        deleted = store.delete_document(doc_id)
    if not deleted:
        raise HTTPException(404, f"unknown document {doc_id}")
    return {"deleted": doc_id}


@router.get("/documents/{doc_id}/file")
def get_file(request: Request, doc_id: str) -> FileResponse:
    """The PDF the viewer renders: the original for PDFs, the source proof for
    Office/HTML/Markdown (highlight boxes are approximate there)."""
    store = _store(request)
    state = _state_or_404(store, doc_id)
    return FileResponse(
        store.render_pdf(doc_id, state.meta.kind), media_type="application/pdf"
    )


@router.get("/documents/{doc_id}/leaks", response_model=LeakResponse)
def get_leaks(request: Request, doc_id: str) -> LeakResponse:
    """X-ray leak scan of the uploaded source: text an opaque fill covers.

    PDFs are scanned from the original file; Office/HTML/Markdown sources go
    through their LibreOffice proof (Word's own shape layer is not visible in
    the proof). Reports only — never a refusal.
    """
    store = _store(request)
    state = _state_or_404(store, doc_id)
    from redactor.pdf.bad_redactions import scan_pdf

    if state.meta.kind == "pdf":
        source = store.original_pdf(doc_id)
    else:
        source = store.source_proof_pdf(doc_id)
        if not source.is_file():
            return LeakResponse(doc_id=doc_id, source_had_covered_text=False, leaks=[])
    scan = scan_pdf(source)
    leaks = [
        LeakItem(page=leak.page, text=leak.text, bbox=leak.bbox)
        for page in sorted(scan.pages)
        for leak in scan.pages[page]
    ]
    return LeakResponse(
        doc_id=doc_id,
        source_had_covered_text=scan.source_had_covered_text,
        leaks=leaks,
    )


def _document_response(store: SessionStore, doc_id: str) -> DocumentResponse:
    state = store.load(doc_id)
    return DocumentResponse(
        meta=state.meta,
        detection=state.detection,
        proposal_count=len(state.proposals),
        exported=state.exported,
    )


# --- detection ---------------------------------------------------------------


@router.post("/documents/{doc_id}/detect", response_model=JobStatus)
def start_detection(request: Request, doc_id: str, body: DetectRequest | None = None) -> JobStatus:
    from redactor.session.store import DetectionStatus

    store = _store(request)
    _state_or_404(store, doc_id)
    from redactor.service import normalize_level

    level = normalize_level(
        level=(body.level if body else None),
        deep=(body.deep if body else None),
    )
    # Claim RUNNING under the doc lock *before* starting the worker so two
    # concurrent POSTs cannot both pass an unlocked status check, and so a
    # poll never sees idle after a 200 start response.
    with store.lock(doc_id):
        state = store.load(doc_id)
        if state.detection.status is DetectionStatus.RUNNING:
            raise HTTPException(409, "detection already running for this document")
        state.detection.status = DetectionStatus.RUNNING
        state.detection.warnings = []
        state.detection.error = None
        state.detection.done_chunks = 0
        state.detection.total_chunks = 0
        state.detection.active_level = level
        store.save(doc_id, state)
    thread = threading.Thread(
        target=service.run_detection,
        args=(store, doc_id),
        kwargs={"level": level},
        daemon=True,
    )
    try:
        thread.start()
    except Exception as exc:
        # Claim already persisted; if the OS refuses the thread we must not
        # leave the document stuck RUNNING forever.
        with store.lock(doc_id):
            state = store.load(doc_id)
            state.detection.status = DetectionStatus.ERROR
            state.detection.active_level = None
            state.detection.error = f"could not start detection worker: {exc}"
            store.save(doc_id, state)
        raise HTTPException(500, state.detection.error) from exc
    return JobStatus(doc_id=doc_id, status="running", done_chunks=0, total_chunks=0)


@router.get("/jobs/{doc_id}", response_model=JobStatus)
def job_status(request: Request, doc_id: str) -> JobStatus:
    store = _store(request)
    state = _state_or_404(store, doc_id)
    d = state.detection
    return JobStatus(
        doc_id=doc_id,
        status=d.status.value,
        done_chunks=d.done_chunks,
        total_chunks=d.total_chunks,
        warnings=d.warnings,
        error=d.error,
        proposal_count=len(state.proposals),
    )


# --- proposals & manual boxes -------------------------------------------------


@router.get("/documents/{doc_id}/proposals", response_model=ProposalList)
def list_proposals(request: Request, doc_id: str) -> ProposalList:
    state = _state_or_404(_store(request), doc_id)
    return ProposalList(proposals=state.proposals)


@router.patch("/documents/{doc_id}/proposals", response_model=ProposalList)
def bulk_patch_proposals(
    request: Request, doc_id: str, body: ProposalBulkPatch
) -> ProposalList:
    """Set status on many proposals in one round-trip (bulk accept/reject)."""
    store = _store(request)
    _state_or_404(store, doc_id)
    if not body.ids:
        raise HTTPException(400, "ids must not be empty")
    with store.lock(doc_id):
        state = store.load(doc_id)
        by_id = {p.id: i for i, p in enumerate(state.proposals)}
        missing = [i for i in body.ids if i not in by_id]
        if missing:
            raise HTTPException(404, f"unknown proposal(s): {', '.join(missing[:5])}")
        for pid in body.ids:
            idx = by_id[pid]
            state.proposals[idx] = state.proposals[idx].model_copy(
                update={"status": body.status}
            )
        state.proposals = _apply_twocolumn_consistency(store, doc_id, state.proposals)
        store.save(doc_id, state)
        proposals = list(state.proposals)
    return ProposalList(proposals=proposals)


@router.patch("/documents/{doc_id}/proposals/{proposal_id}", response_model=Proposal)
def patch_proposal(
    request: Request, doc_id: str, proposal_id: str, patch: ProposalPatch
) -> Proposal:
    store = _store(request)
    _state_or_404(store, doc_id)
    with store.lock(doc_id):
        state = store.load(doc_id)
        proposal = next((p for p in state.proposals if p.id == proposal_id), None)
        if proposal is None:
            raise HTTPException(404, f"unknown proposal {proposal_id}")
        update: dict = {}
        if patch.status is not None:
            update["status"] = patch.status
        if patch.boxes is not None:
            if not patch.boxes:
                raise HTTPException(400, "a proposal needs at least one box")
            if proposal.scope is not None:
                raise HTTPException(400, "a whole image or page redaction cannot be resized")
            update["boxes"] = patch.boxes
        if patch.replacement is not None:
            # empty string clears the override back to the vault default
            update["replacement"] = patch.replacement.strip() or None
        updated = proposal.model_copy(update=update)
        state.proposals[state.proposals.index(proposal)] = updated
        if patch.status is not None:
            state.proposals = _apply_twocolumn_consistency(store, doc_id, state.proposals)
            updated = next(p for p in state.proposals if p.id == proposal_id)
        store.save(doc_id, state)
    return updated


@router.delete("/documents/{doc_id}/proposals/{proposal_id}")
def delete_proposal(request: Request, doc_id: str, proposal_id: str) -> dict:
    store = _store(request)
    _state_or_404(store, doc_id)
    with store.lock(doc_id):
        state = store.load(doc_id)
        before = len(state.proposals)
        state.proposals = [p for p in state.proposals if p.id != proposal_id]
        if len(state.proposals) == before:
            raise HTTPException(404, f"unknown proposal {proposal_id}")
        store.save(doc_id, state)
    return {"deleted": proposal_id}


@router.post("/documents/{doc_id}/boxes", response_model=Proposal)
def add_manual_box(request: Request, doc_id: str, box: BoxCreate) -> Proposal:
    store = _store(request)
    state = _state_or_404(store, doc_id)
    if not 0 <= box.page < state.meta.page_count:
        raise HTTPException(400, f"page {box.page} out of range")
    if box.x1 <= box.x0 or box.y1 <= box.y0:
        raise HTTPException(400, "box has no area")
    import uuid

    proposal = Proposal(
        id=uuid.uuid4().hex[:10],
        span=None,
        boxes=[RedactionBox(**box.model_dump())],
        status=ProposalStatus.ACCEPTED,  # user drew it — it's a decision
    )
    with store.lock(doc_id):
        fresh = store.load(doc_id)
        fresh.proposals.append(proposal)
        store.save(doc_id, fresh)
    return proposal


def _image_regions(store: SessionStore, state) -> list[ImageRegion]:
    """Pictures in the uploaded file, in a stable order (index = position)."""
    if state.meta.kind == "pdf":
        from redactor.pdf.redact import pdf_image_regions

        return [ImageRegion(index=i, **box.model_dump())
                for i, box in enumerate(pdf_image_regions(store.original_pdf(state.meta.id)))]
    from redactor.office.registry import ZIP_OFFICE_KINDS

    if state.meta.kind not in ZIP_OFFICE_KINDS:
        return []
    from redactor.office.media import list_media, media_size

    src = store.original_office(state.meta.id, state.meta.kind)
    out = []
    for part in list_media(src):
        try:
            width, height = media_size(src, part)
        except Exception:
            continue  # an unreadable picture cannot be painted out either
        out.append(ImageRegion(index=len(out), part=part, width=width, height=height))
    return out


@router.get("/documents/{doc_id}/images", response_model=ImageRegionsResponse)
def list_images(request: Request, doc_id: str) -> ImageRegionsResponse:
    store = _store(request)
    return ImageRegionsResponse(images=_image_regions(store, _state_or_404(store, doc_id)))


@router.get("/documents/{doc_id}/images/{index}/file")
def get_image_file(request: Request, doc_id: str, index: int) -> StreamingResponse:
    """The original bytes of one office picture, for the review thumbnail."""
    store = _store(request)
    state = _state_or_404(store, doc_id)
    images = _image_regions(store, state)
    if not 0 <= index < len(images) or images[index].part is None:
        raise HTTPException(404, "no such image")
    from mimetypes import guess_type

    from redactor.office.media import read_media

    part = images[index].part
    data = read_media(store.original_office(doc_id, state.meta.kind), part)
    return StreamingResponse(iter([data]), media_type=guess_type(part)[0] or "application/octet-stream",
                             headers={"Cache-Control": "no-store"})


@router.post("/documents/{doc_id}/regions", response_model=Proposal)
def add_region(request: Request, doc_id: str, body: RegionCreate) -> Proposal:
    """Redact one whole picture or one whole PDF page. The server computes the
    rectangle from the file itself; a client never supplies it."""
    import uuid

    store = _store(request)
    state = _state_or_404(store, doc_id)
    if body.scope == "page":
        if state.meta.kind != "pdf":
            raise HTTPException(400, "whole-page redaction is for PDF and image uploads only")
        if body.page is None or not 0 <= body.page < state.meta.page_count:
            raise HTTPException(400, "page out of range")
        width, height = state.meta.page_sizes[body.page]
        boxes = [RedactionBox(page=body.page, x0=0, y0=0, x1=width, y1=height)]
        part = None
    elif body.scope == "image":
        images = _image_regions(store, state)
        if body.image is None or not 0 <= body.image < len(images):
            raise HTTPException(400, "image out of range")
        image = images[body.image]
        part = image.part
        boxes = [] if part else [RedactionBox(page=image.page, x0=image.x0, y0=image.y0,
                                              x1=image.x1, y1=image.y1)]
    else:
        raise HTTPException(400, "scope must be page or image")
    with store.lock(doc_id):
        fresh = store.load(doc_id)
        existing = next((p for p in fresh.proposals if p.scope == body.scope
                         and p.part == part and p.boxes == boxes), None)
        if existing is not None:
            existing.status = ProposalStatus.ACCEPTED
            store.save(doc_id, fresh)
            return existing
        proposal = Proposal(
            id=uuid.uuid4().hex[:10],
            span=None,
            boxes=boxes,
            status=ProposalStatus.ACCEPTED,  # the user chose it — it's a decision
            scope=body.scope,
            part=part,
        )
        fresh.proposals.append(proposal)
        store.save(doc_id, fresh)
    return proposal


# --- preview & export ----------------------------------------------------------


@router.get("/documents/{doc_id}/style-labels", response_model=StyleLabelsResponse)
def style_labels(request: Request, doc_id: str, mode: str = "box") -> StyleLabelsResponse:
    """Proposal-id → display text for the main-viewer overlay (alias / pseudonym).

    Same maps export/preview use. Does not burn a PDF — review UI only.
    """
    store = _store(request)
    state = _state_or_404(store, doc_id)
    if mode not in {"box", "label", "replace"}:
        raise HTTPException(400, "mode must be box, label, or replace")
    if mode == "box":
        return StyleLabelsResponse(mode=mode, labels={})
    from redactor.service import (
        build_alias_map, image_free_replacement_map, image_layer_ids, proposal_label,
    )

    labels: dict[str, str] = {}
    alias_map = build_alias_map(state)
    # Label style everywhere; Replace style for text only — image content
    # (scans, pictures, whole pages) keeps its Label-style alias.
    label_ids = image_layer_ids(state) if mode == "replace" else None
    for p in state.proposals:
        if p.status is not ProposalStatus.ACCEPTED:
            continue
        if label_ids is not None and p.id not in label_ids:
            continue
        if p.span is None and p.scope is None:
            continue
        text = proposal_label(p, alias_map)
        if text:
            labels[p.id] = text
    if mode == "replace":
        for pid, text in image_free_replacement_map(state).items():
            if text:
                labels[pid] = text
    return StyleLabelsResponse(mode=mode, labels=labels)


def _policy_for(body) -> object | None:
    """Resolve the request's policy name to a loaded Policy, or None."""
    name = getattr(body, "policy", None)
    if not name:
        return None
    from redactor.policies import ensure_salt, load_policy

    path = get_settings().policies_dir / f"{name}.json"
    if not path.is_file():
        raise HTTPException(422, f"unknown policy {name!r}")
    return ensure_salt(load_policy(path))


@router.post("/documents/{doc_id}/preview")
def make_preview(request: Request, doc_id: str, body: PreviewRequest | None = None) -> dict:
    store = _store(request)
    _state_or_404(store, doc_id)
    mode = body.effective_mode() if body else "box"
    try:
        service.build_preview(store, doc_id, mode=mode, policy=_policy_for(body))
    except service.ExportRefused as exc:
        from redactor.api.errors import http_error

        raise http_error(
            409, exc.code, exc.detail, leaks=exc.leaks
        ) from exc
    except (ConversionError, OcrError, subprocess.TimeoutExpired) as exc:
        from redactor.api.errors import http_error

        raise http_error(422, "native_tool_failed", str(exc)) from exc
    return {"preview_url": f"/api/v1/documents/{doc_id}/preview.pdf"}


# --- search-and-redact ----------------------------------------------------------


@router.get("/documents/{doc_id}/search", response_model=SearchResponse)
def search(request: Request, doc_id: str, q: str) -> SearchResponse:
    store = _store(request)
    _state_or_404(store, doc_id)
    if len(q.strip()) < 2:
        raise HTTPException(400, "query too short")
    return SearchResponse(query=q, matches=service.search_text(store, doc_id, q.strip()))


@router.post("/documents/{doc_id}/redact-text", response_model=RedactTextResponse)
def redact_text(request: Request, doc_id: str, body: RedactTextRequest) -> RedactTextResponse:
    store = _store(request)
    _state_or_404(store, doc_id)
    if len(body.text.strip()) < 2:
        raise HTTPException(400, "text too short")
    touched = service.redact_text_everywhere(
        store,
        doc_id,
        body.text.strip(),
        replacement=(body.replacement or "").strip() or None,
    )
    matched = len(service.search_text(store, doc_id, body.text.strip()))
    return RedactTextResponse(proposals=touched, matched=matched)


# --- watchlist -------------------------------------------------------------------


@router.get("/watchlist", response_model=Watchlist)
def get_watchlist(request: Request) -> Watchlist:
    return Watchlist(terms=_store(request).load_watchlist())


@router.put("/watchlist", response_model=Watchlist)
def put_watchlist(request: Request, body: Watchlist) -> Watchlist:
    return Watchlist(terms=_store(request).save_watchlist(body.terms))


@router.get("/documents/{doc_id}/preview.pdf")
def get_preview(request: Request, doc_id: str) -> FileResponse:
    store = _store(request)
    _state_or_404(store, doc_id)
    if not store.preview_pdf(doc_id).is_file():
        raise HTTPException(404, "no preview generated yet")
    return FileResponse(store.preview_pdf(doc_id), media_type="application/pdf")


@router.post("/documents/{doc_id}/export", response_model=ExportResponse)
def export(request: Request, doc_id: str, body: ExportRequest | None = None) -> ExportResponse:
    store = _store(request)
    _state_or_404(store, doc_id)
    mode = body.effective_mode() if body else "box"
    try:
        _, _, result = service.export_document(
            store,
            doc_id,
            acknowledge_scanned=bool(body and body.acknowledge_scanned),
            mode=mode,
            require_all_reviewed=bool(body and body.require_all_reviewed),
            flatten=bool(body and body.flatten),
            policy=_policy_for(body),
        )
    except service.ExportRefused as exc:
        from redactor.api.errors import http_error

        raise http_error(
            409, exc.code, exc.detail, leaks=exc.leaks
        ) from exc
    except (ConversionError, OcrError, subprocess.TimeoutExpired) as exc:
        from redactor.api.errors import http_error

        raise http_error(422, "native_tool_failed", str(exc)) from exc
    state = store.load(doc_id)
    return ExportResponse(
        extraction_safe=result.safe,
        redacted_url=f"/api/v1/documents/{doc_id}/export/redacted.pdf",
        manifest_url=f"/api/v1/documents/{doc_id}/export/manifest.json",
        receipt_url=f"/api/v1/documents/{doc_id}/export/receipt.json",
        legend_url=(
            f"/api/v1/documents/{doc_id}/export/legend.json" if mode == "replace" else None
        ),
        censored_url=(
            f"/api/v1/documents/{doc_id}/export/censored.{state.meta.kind}"
            if state.meta.kind in _OFFICE_MEDIA
            else None
        ),
    )


@router.get("/documents/{doc_id}/export/redacted.pdf")
def get_redacted(request: Request, doc_id: str) -> StreamingResponse:
    store = _store(request)
    _exported_or_404(store, doc_id)
    return _verified_download(
        store, doc_id, store.redacted_pdf(doc_id),
        media_type="application/pdf",
        filename=f"redacted_{Path(store.load(doc_id).meta.filename).stem}.pdf",
    )


@router.get("/documents/{doc_id}/export/manifest.json")
def get_manifest(request: Request, doc_id: str) -> StreamingResponse:
    store = _store(request)
    _exported_or_404(store, doc_id)
    return _verified_download(store, doc_id, store.manifest_json(doc_id),
                              media_type="application/json", filename="manifest.json")


def _exported_or_404(store: SessionStore, doc_id: str):
    state = _state_or_404(store, doc_id)
    if not state.exported:
        raise HTTPException(404, "no current verified export; export again after review")
    return state


def _verified_download(
    store: SessionStore, doc_id: str, path: Path, *, media_type: str, filename: str,
) -> StreamingResponse:
    # Open the verified inode under the export lock. FileResponse opens its
    # pathname later, after another export may have replaced it with a partial
    # file. An already-started download may finish the old verified artifact.
    _exported_or_404(store, doc_id)
    with store.lock(doc_id):
        _exported_or_404(store, doc_id)
        try:
            stream = path.open("rb")
        except FileNotFoundError:
            raise HTTPException(404, "no artifact; export again") from None
        headers = dict(FileResponse(path, media_type=media_type, filename=filename,
                                    stat_result=os.fstat(stream.fileno())).headers)
    # This stream is a complete attachment download, not a range response.
    headers.pop("accept-ranges", None)

    def chunks():
        with stream:
            while chunk := stream.read(64 * 1024):
                yield chunk

    return StreamingResponse(chunks(), headers=headers, media_type=media_type,
                             background=BackgroundTask(stream.close))


@router.get("/documents/{doc_id}/export/receipt.json")
def get_receipt(request: Request, doc_id: str) -> StreamingResponse:
    store = _store(request)
    _exported_or_404(store, doc_id)
    return _verified_download(store, doc_id, store.receipt_json(doc_id),
                              media_type="application/json", filename="receipt.json")


_OFFICE_MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "hwpx": "application/hwp+zip",
    "html": "text/html",
    "md": "text/markdown",
}


@router.get("/documents/{doc_id}/export/censored.{kind}")
def get_censored_office(request: Request, doc_id: str, kind: str) -> StreamingResponse:
    """The censored, hardened office file (editable). The PDF proof remains the
    recommended artifact for external/cloud-AI use."""
    store = _store(request)
    state = _exported_or_404(store, doc_id)
    if kind not in _OFFICE_MEDIA or state.meta.kind != kind:
        raise HTTPException(404, "no censored office file for this document")
    return _verified_download(
        store, doc_id, store.censored_office(doc_id, kind),
        media_type=_OFFICE_MEDIA[kind],
        filename=f"censored_{Path(state.meta.filename).stem}.{kind}",
    )


@router.get("/documents/{doc_id}/export/legend.json")
def get_legend(request: Request, doc_id: str) -> StreamingResponse:
    """Replace-mode legend: maps replacements back to the ORIGINAL sensitive
    values. Never share it together with the redacted file."""
    store = _store(request)
    _exported_or_404(store, doc_id)
    return _verified_download(store, doc_id, store.legend_json(doc_id),
                              media_type="application/json", filename="legend.json")


# --- config --------------------------------------------------------------------


def _hwp_converter_ready() -> bool:
    from redactor.hwpx.from_hwp import hwp_converter_available

    return hwp_converter_available()


@router.get("/config", response_model=ConfigResponse)
def get_config(request: Request) -> ConfigResponse:
    from redactor.ocr.paddle import paddle_available

    return ConfigResponse(
        tools={
            "libreoffice": soffice_status()[0],
            "hwp": _hwp_converter_ready(),
            "libreoffice_crash_guard": soffice_held_by_crash_guard(),
            "tesseract": tesseract_available(),
            "paddleocr": paddle_available(),
            "ocr": ocr_available(),
            "ocrmypdf": shutil.which("ocrmypdf") is not None
            or find_spec("ocrmypdf") is not None,
            "presidio": find_spec("presidio_analyzer") is not None,
            "gliner": find_spec("gliner") is not None,
        },
        address=request.app.state.address,
    )
