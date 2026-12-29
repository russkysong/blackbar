"""Shared Office pipeline: detection input, proof-located display boxes, and
dual-output export (censored.{docx,pptx,xlsx} + verified redacted PDF proof).

Format-agnostic via redactor.office.registry. The office canonical text is
authoritative — review decisions and edits are character-offset-exact. The
LibreOffice proof is the review surface and one verification target; a second,
independent check re-opens the censored file with its own library (native
re-read) so anything the proof rendering might hide is still caught.
"""

from __future__ import annotations

import io
import logging
import uuid
from collections import Counter
from pathlib import Path

from redactor.models import Proposal, ProposalStatus, RedactionBox, TextSpan
from redactor.office.convert import convert_to_pdf
from redactor.office.registry import get_format
from redactor.session.store import DocumentState, SessionStore

log = logging.getLogger(__name__)

# Forces allowed-remaining = 0 in occurrence-count verification: when every
# office occurrence of a surface is accepted, none may survive in the proof
# (repeated headers/notes multiply across proof pages, so the accepted-count
# alone would under-constrain).
_ALL_OCCURRENCES = 10**6


def _merge_adjacent_search_rects(rects):
    """Join fragments from one same-line search hit without swallowing prose."""
    import fitz

    merged: list[fitz.Rect] = []
    for rect in sorted(rects, key=lambda item: (item.y0, item.x0)):
        if merged:
            previous = merged[-1]
            vertical_overlap = min(previous.y1, rect.y1) - max(previous.y0, rect.y0)
            same_line = vertical_overlap >= min(previous.height, rect.height) * 0.5
            if same_line and rect.x0 - previous.x1 <= 12.0:
                merged[-1] = fitz.Rect(
                    min(previous.x0, rect.x0),
                    min(previous.y0, rect.y0),
                    max(previous.x1, rect.x1),
                    max(previous.y1, rect.y1),
                )
                continue
        merged.append(fitz.Rect(rect))
    return merged


def _tighten_proof_boxes(pdoc, surface: str, coarse_boxes, search_cache):
    """Refine word-snapped Office proof boxes with exact glyph geometry.

    LibreOffice sometimes exposes an entire Korean clause as one PDF word.
    The coarse word box remains the fallback, while PyMuPDF search geometry
    gives a tight review highlight when the proof text is searchable.
    """
    import fitz

    normalized = " ".join(surface.split())
    collapsed = "".join(surface.split())
    key = normalized.casefold()
    if key not in search_cache:
        matches_by_page: dict[int, list[fitz.Rect]] = {}
        for term in dict.fromkeys((normalized, collapsed)):
            matches_by_page = {
                page_no: list(page.search_for(term))
                for page_no, page in enumerate(pdoc.doc)
            }
            if any(matches_by_page.values()):
                break
        search_cache[key] = matches_by_page

    tightened: list[RedactionBox] = []
    for box in coarse_boxes:
        coarse = fitz.Rect(box.x0, box.y0, box.x1, box.y1)
        candidates = [
            rect
            for rect in search_cache[key].get(box.page, [])
            if not (rect & coarse).is_empty
        ]
        if not candidates:
            tightened.append(box)
            continue
        tightened.extend(
            RedactionBox(
                page=box.page,
                x0=rect.x0,
                y0=rect.y0,
                x1=rect.x1,
                y1=rect.y1,
            )
            for rect in _merge_adjacent_search_rects(candidates)
        )
    return tightened


def proof_boxes(
    proof_path: Path,
    spans: list[TextSpan],
    *,
    source_text: str | None = None,
) -> list[list[RedactionBox]]:
    """Best-effort display boxes on the proof, ordinal-matched per surface."""
    from redactor.pdf.document import PdfDocument
    from redactor.pdf.locate import find_all_occurrences, locate

    with PdfDocument(proof_path) as pdoc:
        occurrence_cache: dict[str, list[tuple[int, int]]] = {}
        source_occurrence_cache: dict[str, list[tuple[int, int]]] = {}
        search_cache: dict[str, dict[int, list]] = {}
        ordinals: dict[str, int] = {}
        out: list[list[RedactionBox]] = []
        for span in sorted(spans, key=lambda s: s.start):
            key = " ".join(span.text.split()).casefold()
            if key not in occurrence_cache:
                occurrence_cache[key] = find_all_occurrences(
                    pdoc.text,
                    span.text,
                    flexible_whitespace=True,
                )
            if source_text is not None:
                if key not in source_occurrence_cache:
                    source_occurrence_cache[key] = find_all_occurrences(
                        source_text,
                        span.text,
                    )
                k = sum(
                    1
                    for start, _end in source_occurrence_cache[key]
                    if start < span.start
                )
            else:
                k = ordinals.get(key, 0)
                ordinals[key] = k + 1
            hits = occurrence_cache[key]
            if k >= len(hits):
                out.append([])
                continue
            coarse = locate(pdoc, hits[k][0], hits[k][1])
            out.append(_tighten_proof_boxes(pdoc, span.text, coarse, search_cache))
        return out


# Embedded-image OCR text is appended to the document text after a form feed
# (detection rules never cross "\f"), so a span lands wholly in the document
# layer or wholly in the image layer.
_IMAGE_SEP = "\f"


def office_text_and_images(store: SessionStore, doc_id: str, kind: str):
    """(combined_text, doc_text_len, image_index) for an office file.

    combined_text = document text + "\\f" + OCR'd embedded-image text. The
    image_index is a list of (start, end, ImageWord) over the appended region.
    OCR is skipped (and the image section empty) when the OCR backend is absent.
    """
    from redactor.config import get_settings
    from redactor.office.media import ocr_media
    from redactor.office.registry import ZIP_OFFICE_KINDS

    src = store.original_office(doc_id, kind)
    doc_text = get_format(kind).read_text(src)
    doc_len = len(doc_text)
    # Only OOXML zip formats have an embedded-image layer; HTML/Markdown are
    # flat text (external/base64 images are out of scope for the proof pixels).
    if kind not in ZIP_OFFICE_KINDS:
        return doc_text, doc_len, []
    if not get_settings().ocr_enabled:
        return doc_text, doc_len, []
    from redactor.ocr.engine import ocr_available

    if not ocr_available():
        return doc_text, doc_len, []

    words = ocr_media(src)
    if not words:
        return doc_text, doc_len, []

    parts: list[str] = []
    index: list[tuple[int, int, object]] = []
    offset = doc_len + len(_IMAGE_SEP)
    prev_part: str | None = None
    for w in words:
        if prev_part is not None:
            sep = " " if w.part == prev_part else "\n"
            parts.append(sep)
            offset += len(sep)
        index.append((offset, offset + len(w.text), w))
        parts.append(w.text)
        offset += len(w.text)
        prev_part = w.part
    combined = doc_text + _IMAGE_SEP + "".join(parts)
    return combined, doc_len, index


def office_canonical_text(store: SessionStore, doc_id: str, kind: str) -> str:
    """Document text plus OCR'd embedded-image text (detection/search index)."""
    combined, _, _ = office_text_and_images(store, doc_id, kind)
    return combined


def tag_image_span(span: TextSpan, doc_len: int, image_index):
    """A span landing in the embedded-image region inherits the weakest
    overlapped OCR-word confidence and an OCR source tag, for review."""
    from redactor.models import Source

    if span.start < doc_len:
        return span  # document-text span, unchanged
    confs = [
        w.confidence for (s, e, w) in image_index if s < span.end and e > span.start
    ]
    min_conf = min(confs, default=1.0)
    return span.model_copy(
        update={
            "confidence": round(span.confidence * min_conf, 3),
            "sources": list(dict.fromkeys([*span.sources, Source.OCR])),
        }
    )


def image_boxes_for_spans(spans, image_index) -> dict[str, list[tuple]]:
    """Map accepted image-region spans to pixel rects per media part."""
    by_part: dict[str, list[tuple]] = {}
    for span in spans:
        for s, e, w in image_index:
            if s < span.end and e > span.start:
                by_part.setdefault(w.part, []).append((w.x0, w.y0, w.x1, w.y1))
    return by_part


def picture_review_boxes(proof_path: Path, office_path: Path, spans, image_index) -> list[list[RedactionBox]]:
    """Where each span inside an embedded picture shows on the review PDF."""
    import fitz
    from PIL import Image, ImageChops, ImageStat

    from redactor.office.media import read_media

    def thumb(image: Image.Image) -> Image.Image:
        return image.convert("L").resize((32, 32))

    words = [[w for s, e, w in image_index if s < span.end and e > span.start] for span in spans]
    media: dict[str, tuple[tuple[int, int], Image.Image]] = {}
    for part in {w.part for found in words for w in found}:
        with Image.open(io.BytesIO(read_media(office_path, part))) as image:
            media[part] = (image.size, thumb(image))
    if not media:
        return [[] for _ in spans]
    placed: dict[str, list[tuple[int, fitz.Rect]]] = {}
    with fitz.open(proof_path) as proof:
        for page in proof:
            for info in page.get_image_info(xrefs=True):
                if not info["xref"]:
                    continue
                pixels = fitz.Pixmap(proof, info["xref"])
                if pixels.colorspace is None:
                    continue
                shown = thumb(Image.open(io.BytesIO(fitz.Pixmap(fitz.csGRAY, pixels).tobytes("png"))))
                for part, ((width, height), original) in media.items():
                    same_shape = abs(pixels.width * height - pixels.height * width) <= .03 * pixels.width * height
                    if same_shape and ImageStat.Stat(ImageChops.difference(shown, original)).mean[0] < 6:
                        placed.setdefault(part, []).append((page.number, fitz.Rect(info["bbox"])))
    out = []
    for found in words:
        boxes = []
        for w in found:
            (width, height), _ = media[w.part]
            for page_no, rect in placed.get(w.part, []):
                sx, sy = rect.width / width, rect.height / height
                boxes.append(RedactionBox(page=page_no, x0=rect.x0 + w.x0 * sx, y0=rect.y0 + w.y0 * sy,
                                          x1=rect.x0 + w.x1 * sx, y1=rect.y0 + w.y1 * sy))
        out.append(boxes)
    return out


def review_boxes(store: SessionStore, doc_id: str, kind: str, spans, *,
                 text: str, doc_len: int, image_index) -> list[list[RedactionBox]]:
    """Display boxes for spans in the document text and inside its pictures."""
    out = proof_boxes(store.source_proof_pdf(doc_id), spans, source_text=text)
    inside = [i for i, span in enumerate(spans) if span.start >= doc_len]
    if inside:
        try:
            found = picture_review_boxes(store.source_proof_pdf(doc_id), store.original_office(doc_id, kind),
                                         [spans[i] for i in inside], image_index)
        except Exception:  # display only: the redaction itself uses the picture's own pixels
            log.warning("could not place picture boxes on the review page", exc_info=True)
            return out
        for i, boxes in zip(inside, found):
            out[i] = boxes
    return out


def _refuse_unreviewed_copies(store: SessionStore, doc_id: str, state: DocumentState,
                              kind: str) -> dict[str, Counter[str]]:
    """Refuse while a copy the reviewer could not have noticed still shows accepted text.

    That is a copy broken by a line break, hyphen or spacing, or any copy inside a
    picture. Plain unselected copies in the document text stay, as chosen in review.
    Returns the accepted texts knowingly left in each picture.
    """
    from redactor.detection.broken import find_broken_occurrences
    from redactor.detection.watchlist import find_term_occurrences
    from redactor.models import Source
    from redactor.service import ExportRefused
    from redactor.survivors import copy_of, readable_occurrences

    text, doc_len, image_index = office_text_and_images(store, doc_id, kind)
    accepted = _accepted_with_spans(state)
    others = [p.span for p in state.proposals
              if p.span is not None and p.status is not ProposalStatus.ACCEPTED]
    whole = {p.part for p in state.proposals if p.scope == "image"}
    kept: dict[str, Counter[str]] = {}
    claimed = [(p.span.start, p.span.end) for p in accepted]
    spans = []
    surfaces = {p.span.text: p.span for p in reversed(accepted)}
    for surface in sorted(surfaces, key=len, reverse=True):
        plain = find_term_occurrences(text, surface)
        hits = [(s, e) for s, e in find_broken_occurrences(text, surface)
                if s < doc_len and not any(s < b and a < e for a, b in plain)]
        hits += [hit for hit in readable_occurrences(text, surface) if hit[0] >= doc_len]
        for start, end in hits:
            parts = {w.part for s, e, w in image_index if s < end and e > start}
            if any(s < end and start < e for s, e in claimed) or parts & whole:
                continue
            if any(s.start < end and start < s.end for s in others):
                for part in parts:
                    kept.setdefault(part, Counter())[surface] += 1
                continue
            claimed.append((start, end))
            sources = [Source.PROPAGATION, Source.OCR] if parts else [Source.PROPAGATION]
            spans.append(copy_of(surfaces[surface], start, end, text[start:end], sources))
    if spans:
        spans.sort(key=lambda s: s.start)
        boxes = review_boxes(store, doc_id, kind, spans, text=text, doc_len=doc_len, image_index=image_index)
        raise ExportRefused(
            "unreviewed_text",
            f"Export blocked: text you redacted also appears in {len(spans)} place(s) that "
            "were never reviewed. They are now open changes: accept or reject each, "
            "then export again.",
            leaks=list(dict.fromkeys(
                f"{'in a picture' if s.start >= doc_len else 'in the text'}: {s.text!r}" for s in spans)),
            missed=[Proposal(id=uuid.uuid4().hex[:10], span=s, boxes=b) for s, b in zip(spans, boxes)],
        )
    return kept


def _pictures_left(censored: Path, state: DocumentState, kept: dict[str, Counter[str]]):
    """Pictures in the finished file that nobody blacked out or kept as a whole."""
    from redactor.office.media import list_media, read_media
    from redactor.pictures import Picture

    decided = {p.part for p in state.proposals if p.scope == "image"}
    return [Picture(name=f"picture {Path(part).name}", data=read_media(censored, part), part=part,
                    kept=kept.get(part, Counter()))
            for part in list_media(censored) if part not in decided]


def whole_image_proposals(state: DocumentState, *, src_path: Path) -> list[Proposal]:
    """Accepted whole-image redactions whose media part exists in the file."""
    from redactor.office.media import list_media
    from redactor.office.registry import ZIP_OFFICE_KINDS

    if state.meta.kind not in ZIP_OFFICE_KINDS:
        return []  # HTML / Markdown carry no embedded picture parts
    parts = set(list_media(src_path))
    return [p for p in state.proposals
            if p.status is ProposalStatus.ACCEPTED and p.scope == "image"
            and p.part is not None and p.part in parts]


def _accepted_with_spans(state: DocumentState) -> list[Proposal]:
    return [
        p
        for p in state.proposals
        if p.status is ProposalStatus.ACCEPTED and p.span is not None
    ]


def _replacement_text_map(state: DocumentState, mode: str, policy=None) -> dict[str, str]:
    """proposal id -> replacement text written into the office file for `mode`.

    A policy overrides the per-category rendering: mask keeps the value's tail
    display, hash draws the salted SHA-256 prefix. Pseudonym spans still defer
    to the vault in Replace style.
    """
    from redactor.policies import policy_replacements
    from redactor.service import build_alias_map, build_replacement_map, get_vault

    accepted = _accepted_with_spans(state)
    base: dict[str, str]
    if mode == "label":
        alias_map = build_alias_map(state)
        base = {p.id: f"[{alias_map.get(p.span.text, 'Redacted')}]" for p in accepted}
    elif mode == "replace":
        rmap = build_replacement_map(state, get_vault())
        base = {p.id: rmap[p.id] for p in accepted if rmap.get(p.id)}
    else:
        base = {p.id: "[REDACTED]" for p in accepted}
    if policy is not None:
        base.update(policy_replacements(state.proposals, policy))
    return base


def _casefold_index(text: str) -> tuple[str, list[int]]:
    """Whitespace-collapsed, case-folded text plus a map back to source offsets.

    Matches the verifier's ``_normalize`` count: every run of whitespace becomes
    one space, then ``casefold`` is applied per character (so a fold that
    expands, such as ß → ss, still points at the source character).
    """
    chars: list[str] = []
    omap: list[int] = []
    pending = False
    started = False
    for index, ch in enumerate(text):
        if ch.isspace():
            if started:
                pending = True
            continue
        if pending:
            chars.append(" ")
            omap.append(index)
            pending = False
        folded = ch.casefold()
        if not folded:
            continue
        for piece in folded:
            chars.append(piece)
            omap.append(index)
        started = True
    return "".join(chars), omap


def _casefold_occurrence_spans(norm: str, omap: list[int], needle: str) -> list[tuple[int, int]]:
    needle_norm = " ".join(needle.split()).casefold()
    if not needle_norm or not norm:
        return []
    spans: list[tuple[int, int]] = []
    pos = 0
    while True:
        found = norm.find(needle_norm, pos)
        if found < 0:
            break
        end = found + len(needle_norm)
        src_start = omap[found]
        src_end = omap[end - 1] + 1
        if src_end > src_start:
            spans.append((src_start, src_end))
        pos = end
    return spans


def _fully_covered(edits: list[tuple[int, int, str]], start: int, end: int) -> bool:
    return any(edit_start <= start and edit_end >= end for edit_start, edit_end, _ in edits)


def _residual_casefold_edits(
    text: str,
    edits: list[tuple[int, int, str]],
    surfaces: list[str],
    protected: list[tuple[int, int]] | None = None,
) -> list[tuple[int, int, str]]:
    """Edits for verifier hits that exact accepted spans did not cover.

    When every case-sensitive occurrence of a surface was accepted, export
    allows zero survivors. Verification case-folds and counts substrings, so
    ``EMA`` still matches ``remain`` / ``email`` and ``CLIENT`` still matches
    ``clients``. Those leftovers are not separate proposals; burn them with
    the same replacement path or the proof correctly refuses. Ranges covered
    by a rejected proposal are left alone so a deliberate rejection survives.
    """
    if not surfaces:
        return []
    norm, omap = _casefold_index(text)
    extra: list[tuple[int, int, str]] = []
    seen: set[tuple[int, int]] = set()
    protected = protected or []
    for surface in surfaces:
        for start, end in _casefold_occurrence_spans(norm, omap, surface):
            key = (start, end)
            if (
                key in seen
                or _fully_covered(edits, start, end)
                or _fully_covered(extra, start, end)
                or any(lo <= start and hi >= end for lo, hi in protected)
            ):
                continue
            seen.add(key)
            extra.append((start, end, "[REDACTED]"))
    return extra


def _surfaces_named_in_leaks(leaks: list[str], surfaces: list[str]) -> list[str]:
    """Accepted surfaces a verifier leak line actually names (repr match)."""
    found: list[str] = []
    for surface in surfaces:
        token = f"{surface!r}"
        if any(token in leak for leak in leaks):
            found.append(surface)
    return found


def _render_censored(
    store: SessionStore, doc_id: str, state: DocumentState, mode: str, kind: str, out: Path,
    *, all_occurrences: bool = False, policy=None,
) -> tuple[dict[str, str], dict, dict]:
    """Write the censored office file: text-layer edits applied to runs/cells,
    embedded-image regions painted black. Returns (text_map, hardening, info)
    where info splits accepted spans into text vs image layers."""
    import shutil

    from redactor.service import ExportRefused

    fmt = get_format(kind)
    _, doc_len, image_index = office_text_and_images(store, doc_id, kind)
    text_map = _replacement_text_map(state, mode, policy=policy)
    accepted = _accepted_with_spans(state)
    # A span lands wholly in the document layer or wholly in the image layer
    # (they are separated by "\f", which detection never crosses).
    text_accepted = [p for p in accepted if p.span.end <= doc_len and p.id in text_map]
    image_accepted = [p for p in accepted if p.span.start >= doc_len]
    whole_images = whole_image_proposals(state, src_path=store.original_office(doc_id, kind))
    if not text_accepted and not image_accepted and not whole_images:
        raise ExportRefused("no_redactions", "No accepted redactions to apply.")

    out.parent.mkdir(parents=True, exist_ok=True)
    src = store.original_office(doc_id, kind)
    edits = [(p.span.start, p.span.end, text_map[p.id]) for p in text_accepted]
    if edits:
        protected = [(p.span.start, p.span.end) for p in state.proposals
                     if p.status is ProposalStatus.REJECTED and p.span is not None
                     and p.span.end <= doc_len]
        extra = _residual_casefold_edits(
            fmt.read_text(src), edits, [p.span.text for p in text_accepted], protected,
        )
        if kind == "docx" and not all_occurrences:
            from redactor.docx.document import DocxDocument

            # Reviewed body edits keep their offsets; note stories retain strict absence.
            document = DocxDocument(src)
            note_ranges = []
            for root in document.roots:
                if root.tag.endswith(("}footnotes", "}endnotes")):
                    nodes = [n for n in document.nodes if n.elem.getroottree().getroot() is root]
                    if nodes:
                        note_ranges.append((nodes[0].start, nodes[-1].end))
            extra = [edit for edit in extra if any(
                lo <= edit[0] and edit[1] <= hi for lo, hi in note_ranges
            )]
        edits.extend(extra)
        fmt.apply_edits(src, edits, out)
    else:
        shutil.copyfile(src, out)
    hardening = fmt.harden(out)

    image_parts = 0
    if image_accepted or whole_images:
        from redactor.models import REGION_LABELS
        from redactor.office.media import media_size, redact_media
        from redactor.service import build_alias_map

        alias_map = build_alias_map(state) if mode in {"label", "replace"} else None
        padded: dict[str, list[tuple]] = {}
        labels: dict[str, list[tuple]] = {}
        for p in image_accepted:
            for part, rects in image_boxes_for_spans([p.span], image_index).items():
                rects = [(x0 - 2, y0 - 2, x1 + 2, y1 + 2) for (x0, y0, x1, y1) in rects]
                padded.setdefault(part, []).extend(rects)
                label = alias_map.get(p.span.text) if alias_map is not None else None
                if label:
                    widest = max(rects, key=lambda r: r[2] - r[0])
                    labels.setdefault(part, []).append((widest, label))
        for p in whole_images:
            width, height = media_size(src, p.part)
            whole = (0, 0, width, height)
            padded[p.part] = [whole]  # the whole picture: nothing else matters
            labels[p.part] = [(whole, REGION_LABELS["image"])] if alias_map is not None else []
        image_parts = redact_media(out, out, padded, labels)

    # Neutralize any relationship Target still carrying an accepted literal
    # (e.g. a hyperlink URL) — the rels-layer leak vector. Surgical: other
    # external links are kept and reported, not destroyed.
    from redactor.office.registry import ZIP_OFFICE_KINDS

    if kind in ZIP_OFFICE_KINDS and text_accepted:
        from redactor.office.ooxml_rels import neutralize_leaking_rels

        rels_report = neutralize_leaking_rels(out, [p.span.text for p in text_accepted])
        if rels_report["neutralized"]:
            hardening["rels_targets_neutralized"] = rels_report["neutralized"]
        if rels_report["external_removed"]:
            hardening["external_rels_removed_count"] = len(rels_report["external_removed"])

    if kind in ZIP_OFFICE_KINDS and accepted:
        from redactor.office import hidden_names

        cleaned = hidden_names.clean(out, [p.span.text for p in accepted])
        if cleaned:
            hardening["hidden_fields_cleaned"] = cleaned

    info = {
        "doc_len": doc_len,
        "text_edits": edits,
        "text_accepted": text_accepted,
        "image_accepted": image_accepted,
        "whole_images": whole_images,
        "image_parts": image_parts,
    }
    return text_map, hardening, info


def build_office_preview(store: SessionStore, doc_id: str, mode: str, kind: str) -> Path:
    import tempfile

    state = store.load(doc_id)
    with tempfile.TemporaryDirectory() as tmp:
        censored = Path(tmp) / f"censored.{kind}"
        _render_censored(store, doc_id, state, mode, kind, censored)
        convert_to_pdf(censored, store.preview_pdf(doc_id))
    return store.preview_pdf(doc_id)


def verify_office_images(censored: Path, kind: str, surfaces: list[str]):
    """Re-OCR the censored file's embedded images: accepted image-text must no
    longer be recognizable. The image analog of the scanned-page re-OCR gate."""
    from redactor.office.media import ocr_media
    from redactor.pdf.redact import VerificationResult

    recognized = " ".join(w.text for w in ocr_media(censored))
    norm = " ".join(recognized.split()).casefold()
    leaks = [
        f"re-OCR embedded image ({kind}): {s!r}"
        for s in surfaces
        if " ".join(s.split()).casefold() in norm
    ]
    return VerificationResult(safe=not leaks, leaks=leaks)


def _verify_replacements_present_in_text(text: str, inserted: list[str], base):
    """Each replacement must be present in the censored file's text — the
    readability point of replace mode. Whitespace-insensitive (re-flowed
    runs/cells may split a value)."""
    from redactor.pdf.redact import VerificationResult

    def squash(s: str) -> str:
        return "".join(s.split()).casefold()

    hay = squash(text)
    missing = [t for t in inserted if squash(t) and squash(t) not in hay]
    if missing:
        return VerificationResult(
            safe=False, leaks=[f"replacement not in censored file: {t!r}" for t in missing]
        )
    return base


def _expected_docx_text(text: str, edits: list[tuple[int, int, str]]) -> str:
    """Expected offset edits, including intersecting selections and emit points."""
    covered = bytearray(len(text))
    replacements: dict[int, str] = {}
    for start, end, replacement in edits:
        if not 0 <= start < end <= len(text):
            raise ValueError("DOCX verification edit outside canonical text")
        covered[start:end] = b"\x01" * (end - start)
        replacements[start] = replacement
    return "".join(replacements.get(i, "") + ("" if covered[i] else c)
                   for i, c in enumerate(text))


def _native_reread_leaks(
    kind: str, censored: Path, sensitive: list[str], *, expected_text: str | None = None,
) -> list[str]:
    """Re-open the censored file with its own library and confirm accepted
    originals are gone — independent of how LibreOffice renders the proof.

    Scans the visible canonical text, the non-visible carrier text (field
    instructions, tracked deletions), AND external relationship Targets. The
    carrier scan (B-012) catches an accepted original hiding in a field
    instruction; the rels scan catches one hiding in a hyperlink/relationship
    URL — both previously silent survivors — turning each into a loud failure.
    With expected_text, visible content must match the selected offset edits;
    unselected matches may remain. Hidden carriers and note stories stay strict.
    """
    from redactor.office.registry import ZIP_OFFICE_KINDS

    fmt = get_format(kind)
    actual_text = fmt.read_text(censored)
    visible = " ".join(actual_text.split()).casefold()
    carrier = " ".join(fmt.carrier_text(censored).split()).casefold()
    notes = ""
    if expected_text is not None and kind == "docx":
        from redactor.docx.document import DocxDocument

        # Note stories retain the existing global-absence privacy rule.
        noted = DocxDocument(censored)
        note_parts = []
        for root in noted.roots:
            if root.tag.endswith(("}footnotes", "}endnotes")):
                nodes = [n for n in noted.nodes if n.elem.getroottree().getroot() is root]
                if nodes:
                    note_parts.append(noted.text[nodes[0].start:nodes[-1].end])
        notes = " ".join(" ".join(note_parts).split()).casefold()
    rels = ""
    if kind in ZIP_OFFICE_KINDS:
        from redactor.office.ooxml_rels import external_rel_targets

        rels = " ".join(external_rel_targets(censored)).casefold()
    leaks = []
    # Native paragraph separators may survive edits crossing XML nodes.
    if expected_text is not None and "".join(actual_text.split()) != "".join(expected_text.split()):
        leaks.append(f"native re-read ({kind}): text does not match the selected offset edits")
    for s in sensitive:
        needle = " ".join(s.split()).casefold()
        if not needle:
            continue
        if expected_text is None and needle in visible:
            leaks.append(f"native re-read ({kind}): {s!r}")
        elif needle in carrier:
            leaks.append(f"carrier survivor ({kind} field/deletion): {s!r}")
        elif notes and needle in notes:
            leaks.append(f"native note survivor ({kind}): {s!r}")
        elif rels and s.casefold() in rels:
            leaks.append(f"rels-target survivor ({kind} relationship): {s!r}")
    return leaks


def export_office(
    store: SessionStore,
    doc_id: str,
    state: DocumentState,
    mode: str,
    *,
    unattended_accept_all: bool = False,
    flatten: bool = False,
    policy=None,
):
    """Dual-output export. Returns (redacted_proof_pdf, manifest_path, result)."""
    from redactor.pdf.locate import find_all_occurrences
    from redactor.pdf.redact import TextRequirement, VerificationResult, verify_redaction
    from redactor.service import ExportRefused, _write_legend, build_manifest_for

    from redactor.office.registry import ZIP_OFFICE_KINDS

    kind = state.meta.kind
    kept_in_pictures = _refuse_unreviewed_copies(store, doc_id, state, kind)
    store.export_dir(doc_id).mkdir(parents=True, exist_ok=True)
    censored = store.censored_office(doc_id, kind)
    text_map, hardening, info = _render_censored(
        store, doc_id, state, mode, kind, censored, all_occurrences=unattended_accept_all,
        policy=policy,
    )
    out = store.redacted_pdf(doc_id)
    # LibreOffice can generate bookmarks and links carrying source text.
    # Apply the same non-page scrub as PDF exports before verification.
    import tempfile
    from redactor.pdf.redact import apply_redactions

    with tempfile.TemporaryDirectory() as tmp:
        converted = convert_to_pdf(censored, Path(tmp) / "proof.pdf")
        from redactor.office.convert import ConversionError, native_proof_warning, verify_native_proof_text
        import fitz

        with fitz.open(converted) as proof:
            native = proof.metadata.get("producer") == "Blackbar native text proof"
        if native:
            try:
                verify_native_proof_text(get_format(kind).read_text(censored), converted)
            except ConversionError as exc:
                raise ExportRefused("verification_failed", str(exc)) from exc
        unicode_warning = native_proof_warning(converted)
        apply_redactions(converted, [], out)

    # Text-layer requirements count occurrences in the DOCUMENT text only
    # (image-layer surfaces are verified separately by re-OCR).
    doc_text = get_format(kind).read_text(store.original_office(doc_id, kind))
    expected_text = None
    expected_norm = None
    if kind == "docx":
        from redactor.pdf.redact import _normalize

        expected_text = _expected_docx_text(
            doc_text,
            info["text_edits"],
        )
        expected_norm = _normalize(expected_text)
    text_counts: dict[str, int] = {}
    for p in info["text_accepted"]:
        text_counts[p.span.text] = text_counts.get(p.span.text, 0) + 1
    requirements = []
    for text, count in text_counts.items():
        if expected_norm is not None:
            # PDF search also finds substrings inside unselected compound words.
            all_removed = _normalize(text) not in expected_norm
        else:
            all_removed = count >= len(find_all_occurrences(doc_text, text))
        requirements.append(
            TextRequirement(
                text=text,
                accepted_occurrences=_ALL_OCCURRENCES if all_removed else count,
            )
        )

    from redactor.office.convert import proof_hangul_text_layer_leaks

    censored_text = get_format(kind).read_text(censored)
    layer_leaks = proof_hangul_text_layer_leaks(
        censored_text, out, accepted=list(text_counts)
    )
    if layer_leaks:
        out.unlink(missing_ok=True)
        censored.unlink(missing_ok=True)
        raise ExportRefused(
            "verification_failed",
            "Export blocked: the PDF proof has near-zero extractable Hangul "
            "while the native file still has Korean text that should survive. "
            "The incomplete export was destroyed. Check LibreOffice Korean "
            "fonts and retry.",
            leaks=layer_leaks,
        )

    from redactor.office.convert import proof_hangul_text_layer_leaks

    layer_leaks = proof_hangul_text_layer_leaks(
        get_format(kind).read_text(censored), out, accepted=list(text_counts),
    )
    if layer_leaks:
        out.unlink(missing_ok=True)
        censored.unlink(missing_ok=True)
        raise ExportRefused(
            "verification_failed",
            "Export blocked: the PDF proof has near-zero extractable Hangul "
            "while the native file still has Korean text that should survive. "
            "The incomplete export was destroyed. Check LibreOffice Korean fonts and retry.",
            leaks=layer_leaks,
        )

    result = verify_redaction(store.source_proof_pdf(doc_id), out, requirements)
    if native and expected_text is not None:
        # Exact offset/projection equality is stronger than fragment hit counts.
        try:
            verify_native_proof_text(expected_text, out, strict=True)
        except ConversionError as exc:
            raise ExportRefused("verification_failed", str(exc)) from exc
        if result.leaks and all(leak.startswith(("fitz get_text:", "fitz search_for:", "pdfminer:"))
                                for leak in result.leaks):
            result = VerificationResult(safe=True)
    # Native re-read of the document text: independent of the proof rendering.
    if result.safe:
        leaks = _native_reread_leaks(kind, censored, list(text_counts), expected_text=expected_text)
        if leaks:
            result = VerificationResult(safe=False, leaks=leaks)
    if result.safe:
        from redactor.survivors import extra_copies

        leaks = [f"text left in the export: {text!r}" for text in extra_copies(
            doc_text, [(start, end) for start, end, _ in info["text_edits"]],
            get_format(kind).read_text(censored), text_counts)]
        if leaks:
            result = VerificationResult(safe=False, leaks=leaks)
    if result.safe and kind in ZIP_OFFICE_KINDS:
        from redactor.office import hidden_names

        leaks = hidden_names.survivors(censored, [p.span.text for p in _accepted_with_spans(state)])
        if leaks:
            result = VerificationResult(safe=False, leaks=leaks)
    # Embedded-image re-OCR: accepted image-text must be gone from the pixels.
    if result.safe and info["image_accepted"]:
        image_surfaces = list({p.span.text for p in info["image_accepted"]})
        img_result = verify_office_images(censored, kind, image_surfaces)
        if not img_result.safe:
            result = img_result
    if result.safe and info["whole_images"]:
        from redactor.office.media import verify_whole_images

        leaks = verify_whole_images(censored, [p.part for p in info["whole_images"]],
                                    labeled=mode in {"label", "replace"})
        if leaks:
            result = VerificationResult(safe=False, leaks=leaks)
    pictures_checked = True
    if result.safe and kind in ZIP_OFFICE_KINDS:
        from redactor.pictures import can_read_pictures, check_pictures
        from redactor.service import refuse_pictures

        pictures = _pictures_left(censored, state, kept_in_pictures)
        pictures_checked = not pictures or can_read_pictures()
        if pictures_checked:
            refuse_pictures(check_pictures(pictures, [p.span.text for p in _accepted_with_spans(state)]))
    if result.safe and mode == "replace":
        # Presence is checked against the censored office file, not the proof:
        # LibreOffice renders slides only (not PPTX speaker notes) and may
        # truncate wide sheets, so a replacement can legitimately be absent
        # from the proof while present in the authoritative file. Image-layer
        # spans are box-redacted (no text replacement), so only text-layer
        # replacements are presence-checked.
        censored_text = get_format(kind).read_text(censored)
        result = _verify_replacements_present_in_text(
            censored_text, [text_map[p.id] for p in info["text_accepted"]], result
        )
    if not result.safe:
        out.unlink(missing_ok=True)
        censored.unlink(missing_ok=True)
        raise ExportRefused(
            "verification_failed",
            "Export blocked: some accepted text may still be extractable from "
            "the PDF proof or the native Office file. The incomplete export "
            "was destroyed. Adjust boxes, re-preview, and export again.",
            leaks=result.leaks,
        )

    # Image content never carries a stand-in, so the legend lists text only.
    text_ids = {p.id for p in info["text_accepted"]}
    replacement_map = {p.id: text_map.get(p.id) for p in state.proposals if p.id in text_ids}
    notes = [note for note in state.detection.warnings
             if not note.startswith("Native PDF proof displays ")]
    if native and expected_text is not None:
        notes.append("Native DOCX proof checked against complete selected-offset text by fitz and pdfminer; fragment hit counts are diagnostic.")
    if unicode_warning:
        notes.append(unicode_warning)
    with store.lock(doc_id):
        fresh = store.load(doc_id)
        fresh.detection.warnings = [note for note in fresh.detection.warnings
                                   if not note.startswith("Native PDF proof displays ")]
        if unicode_warning:
            fresh.detection.warnings.append(unicode_warning)
        store.save(doc_id, fresh)
    notes.append(
        f"{kind.upper()} dual output: censored.{kind} (editable; hardened — "
        f"{ {k: v for k, v in hardening.items() if v} }) + redacted PDF proof. "
        "The PDF proof is the recommended artifact for external/cloud-AI use."
    )
    if not pictures_checked:
        from redactor.service import PICTURES_NOT_CHECKED_NOTE

        notes.append(PICTURES_NOT_CHECKED_NOTE)
    if info["image_parts"]:
        notes.append(
            f"{info['image_parts']} embedded image(s) were box-redacted (pixels "
            "destroyed). In Label and Replace styles the boxes carry Label-style "
            "aliases; stand-in text is never typed onto pixels."
        )
    if info["whole_images"]:
        notes.append(f"{len(info['whole_images'])} whole embedded image(s) were painted out entirely.")
    skipped_manual = [
        p.id
        for p in state.proposals
        if p.status is ProposalStatus.ACCEPTED and p.span is None and p.scope is None
    ]
    if skipped_manual:
        notes.append(
            f"{len(skipped_manual)} manual box(es) were NOT applied — manual boxes "
            f"have no text offsets in a {kind.upper()}. Use search-and-redact instead."
        )
    if mode == "replace":
        _write_legend(store, doc_id, state, replacement_map)
        notes.append(
            "Replace mode: legend.json (replacement -> original) written next to "
            "this manifest — contains originals, never share with the outputs."
        )
    if unattended_accept_all:
        notes.append(
            "Unattended accept-all export (CLI): every proposal was accepted "
            "without interactive review."
        )
    flatten_page_hashes: list[str] = []
    if flatten:
        from redactor.pdf.render import flatten_to_images

        flatten_page_hashes = flatten_to_images(out, out.with_suffix(".flat.pdf"))
        out.with_suffix(".flat.pdf").replace(out)
        notes.append(
            "Flatten export: the PDF proof was rebuilt as 300 dpi pixels with "
            "no text layer — nothing is selectable, searchable or copyable."
        )
    masked_originals_map: dict[str, str] = {}
    if policy is not None:
        from redactor.policies import masked_originals as _masked_originals

        masked_originals_map = _masked_originals(state.proposals, policy)
        if masked_originals_map:
            notes.append(
                "Policy export: masked values keep only their last 4 characters "
                "on the page; the originals are recorded in this manifest only."
            )
    manifest = build_manifest_for(
        state,
        out,
        result.safe,
        notes,
        mode,
        office_native_reread=True,
        unattended_accept_all=unattended_accept_all,
        flatten=flatten,
        flatten_page_hashes=flatten_page_hashes,
        policy=policy,
        masked_originals=masked_originals_map,
    )
    manifest = manifest.model_copy(
        update={"outputs": [f"censored.{kind}", "redacted.pdf"]}
    )
    store.manifest_json(doc_id).write_text(manifest.model_dump_json(indent=2))

    return out, store.manifest_json(doc_id), result
