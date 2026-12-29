"""Detection and export services shared by the API routes and the CLI.

One detection job runs at a time (module-level lock): spaCy pipelines are not
thread-safe and large OCR/NER jobs should not overlap on a local workstation.
"""

from __future__ import annotations

import logging
import re
import threading
import unicodedata
import uuid
from functools import lru_cache
from pathlib import Path

from redactor.config import Settings, get_settings
from redactor.detection.engine import HybridDetector, build_engine
from redactor.models import REGION_LABELS, Proposal, ProposalStatus, RedactionBox, Source
from redactor.office.registry import OFFICE_KINDS
from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import locate
from redactor.pdf.redact import (
    TextInsertionError,
    TextRequirement,
    VerificationResult,
    apply_redactions,
    apply_replacements,
    merge_collinear_boxes,
    _text_anchor,
    verify_redaction,
)
from redactor.pseudonyms import PseudonymVault
from redactor.session.manifest import build_manifest
from redactor.session.store import DetectionStatus, DocumentState, SessionStore

log = logging.getLogger(__name__)

_detection_lock = threading.Lock()


@lru_cache(maxsize=2)
def _cached_engine(mode: str) -> HybridDetector:
    """Engine construction is expensive (spaCy model load) — cache per config."""
    return build_engine(mode, settings=get_settings())


def warm_standard_engine() -> None:
    """Load Standard (EN) spaCy at serve time so first detect is warm.

    KO/XX stay lazy until Hangul / non-ASCII text needs them. Baseline on
    nda_two_party.pdf: Standard detect cold ~3.1s / warm ~43ms.
    """
    try:
        engine = _cached_engine("deterministic")
        # Tiny pass so the EN pipeline's first inference is paid at serve.
        engine.detect("Alice Smith of Acme Corp signed on 2024-01-15.")
    except Exception:
        log.exception("Standard engine warmup failed; first detect may be cold")


def normalize_level(level: str | None = None, deep: bool | None = None) -> str:
    """Map API/CLI inputs to counsel-facing level: standard | thorough.

    Prefer explicit ``level``. Deprecated ``deep=True`` → thorough;
    ``deep=False`` → standard. Default is **standard** (high precision).
    """
    if level is not None:
        key = str(level).strip().lower()
        if key in ("standard", "std", "fast", "deterministic"):
            return "standard"
        if key in ("thorough", "deep", "enhanced", "more"):
            return "thorough"
        return "standard"
    if deep is True:
        return "thorough"
    return "standard"


def choose_mode(
    settings: Settings,
    deep: bool | None = None,
    level: str | None = None,
) -> tuple[str, list[str]]:
    """Pick engine mode from level. Default **standard** → deterministic.

    Thorough → enhanced (GLiNER/Presidio if installed and enabled). Missing
    optional packages are silent — env chip / doctor report them.
    """
    _ = settings
    if normalize_level(level=level, deep=deep) == "thorough":
        return "enhanced", []
    return "deterministic", []


def _level_for_mode(mode: str) -> str:
    return "thorough" if mode == "enhanced" else "standard"


def run_detection(
    store: SessionStore,
    doc_id: str,
    mode: str | None = None,
    deep: bool | None = None,
    level: str | None = None,
) -> None:
    """Detect entities for a stored document and persist proposals.

    Runs synchronously; callers wanting a background job wrap it in a thread.
    Warnings are persisted into DocumentState.detection as they happen, so
    pollers see live status. mode=None picks from level (default standard).

    The entire body is under one try/except: the API may already have claimed
    RUNNING under the doc lock before starting this worker, so failures in
    setup (e.g. get_settings) must still persist ERROR — never leave RUNNING.
    """

    def mark_error(exc: BaseException) -> None:
        log.exception("detection failed for %s", doc_id)
        try:
            with store.lock(doc_id):
                state = store.load(doc_id)
                state.detection.status = DetectionStatus.ERROR
                state.detection.active_level = None
                state.detection.error = str(exc)
                store.save(doc_id, state)
        except Exception:
            log.exception("could not persist detection ERROR for %s", doc_id)

    try:
        settings = get_settings()
        forced_mode = mode
        resolved_level = normalize_level(level=level, deep=deep)

        def update(mutator) -> DocumentState:
            with store.lock(doc_id):
                state = store.load(doc_id)
                mutator(state)
                store.save(doc_id, state)
                return state

        with _detection_lock:
            # Resolve mode before the RUNNING write so status + warnings coalesce
            # into one hot save (was: mark_running + set_mode).
            if forced_mode:
                mode, warnings = forced_mode, []
                resolved_level = _level_for_mode(forced_mode)
            else:
                mode, warnings = choose_mode(
                    settings, deep=deep, level=resolved_level
                )

            def mark_running(s: DocumentState) -> None:
                # Re-assert RUNNING (API may have claimed it already). Clears
                # prior warnings/error so a re-run starts clean.
                s.detection.status = DetectionStatus.RUNNING
                s.detection.warnings = list(warnings)
                s.detection.error = None
                s.detection.done_chunks = 0
                s.detection.total_chunks = 0
                s.detection.active_level = resolved_level

            update(mark_running)

            from redactor.detection.unsearched import unsearched_note

            engine = _cached_engine(mode)

            kind = store.load(doc_id).meta.kind
            ocr_pages: set[int] = set()
            ocr_skips: dict[int, str] = {}
            unsure: dict[int, list[RedactionBox]] = {}
            office_image_ocr = False
            unsearched: str | None = None
            if kind in OFFICE_KINDS:
                from redactor.office.service import (
                    office_text_and_images,
                    review_boxes,
                    tag_image_span,
                )

                text, doc_len, image_index = office_text_and_images(store, doc_id, kind)
                from redactor.office.convert import native_proof_warning

                warning = native_proof_warning(store.source_proof_pdf(doc_id))
                if warning:
                    update(lambda s: s.detection.warnings.append(warning))
                spans = engine.detect(text)
                unsearched = unsearched_note(text)
                watch_spans = _watchlist_spans(text, store.load_watchlist())
                if watch_spans:
                    from redactor.detection.engine import merge_spans

                    spans = merge_spans(spans + watch_spans)
                # OCR-fuzzy recovery for embedded images: re-emit checksummed
                # IDs the regex layer dropped because OCR misread one digit,
                # scoped to the image region (start >= doc_len). Document-layer
                # near-misses stay dropped. Mirrors the PDF branch below.
                if image_index:
                    from redactor.detection.engine import merge_spans
                    from redactor.detection.ocr_fuzzy import recover_fuzzy_checksums

                    from redactor.detection.ocr_shapes import recover_scan_shapes

                    fuzzy = recover_fuzzy_checksums(text, lambda s, e: s >= doc_len)
                    fuzzy += recover_scan_shapes(text, lambda s, e: s >= doc_len)
                    if fuzzy:
                        spans = merge_spans(spans + fuzzy)
                spans = sorted(spans, key=lambda s: s.start)
                # Tag spans falling in the embedded-image region with OCR
                # confidence + source (the rest are document-text spans).
                spans = [tag_image_span(s, doc_len, image_index) for s in spans]
                boxes_list = review_boxes(
                    store, doc_id, kind, spans, text=text, doc_len=doc_len, image_index=image_index)
                # Proof boxes are advisory for office formats (review display
                # only); the applied edit is offset-exact in the XML, so spans
                # without a located box are kept, not dropped.
                proposals = [
                    Proposal(id=uuid.uuid4().hex[:10], span=span, boxes=boxes)
                    for span, boxes in zip(spans, boxes_list)
                ]
                office_image_ocr = any(s.start >= doc_len for s in spans)
            else:
                with PdfDocument(store.original_pdf(doc_id), ocr=True) as pdoc:
                    spans = engine.detect(pdoc.text)
                    unsearched = unsearched_note(pdoc.text)
                    watch_spans = _watchlist_spans(pdoc.text, store.load_watchlist())
                    if watch_spans:
                        from redactor.detection.engine import merge_spans

                        spans = merge_spans(spans + watch_spans)
                    # OCR-fuzzy recovery: re-emit checksummed IDs the regex layer
                    # dropped because OCR misread one digit, scoped to OCR'd
                    # text only (clean text near-misses stay dropped).
                    if pdoc.ocr_pages:
                        from redactor.detection.engine import merge_spans
                        from redactor.detection.ocr_fuzzy import recover_fuzzy_checksums

                        fuzzy = recover_fuzzy_checksums(
                            pdoc.text,
                            lambda s, e: any(
                                w.confidence < 1.0 for w in pdoc.words_in_range(s, e)
                            ),
                        )
                        from redactor.detection.ocr_shapes import recover_scan_shapes

                        fuzzy += recover_scan_shapes(
                            pdoc.text,
                            lambda s, e: any(
                                w.confidence < 1.0 for w in pdoc.words_in_range(s, e)
                            ),
                        )
                        if fuzzy:
                            spans = merge_spans(spans + fuzzy)
                    proposals = [
                        Proposal(
                            id=uuid.uuid4().hex[:10],
                            span=_with_ocr_confidence(pdoc, span),
                            boxes=locate(pdoc, span.start, span.end),
                        )
                        for span in spans
                    ]
                    proposals = [p for p in proposals if p.boxes]
                    # Two-column pages (Two Column style): pair opposite entities
                    # and keep the same surface text in lockstep.
                    from redactor.pdf.twocolumn import (
                        pair_twocolumn_proposals,
                        sync_same_text_status,
                    )

                    proposals = pair_twocolumn_proposals(pdoc, proposals)
                    proposals = sync_same_text_status(proposals)
                    ocr_pages = pdoc.ocr_pages
                    ocr_skips = dict(pdoc.ocr_skip_reasons)
                    if ocr_pages:
                        from redactor.ocr.name_cells import name_cell_boxes
                        from redactor.ocr.unsure import unsure_places

                        proposals += [
                            Proposal(id=uuid.uuid4().hex[:10], span=None, boxes=[box])
                            for box in name_cell_boxes(pdoc, [b for p in proposals for b in p.boxes])]
                        unsure = unsure_places(pdoc)

            def mark_done(s: DocumentState) -> None:
                # Fold OCR page tags + warnings into the DONE write (was a
                # separate mid-run save).
                if kind not in OFFICE_KINDS:
                    s.meta.scanned_pages = [
                        sp.model_copy(
                            update={
                                "ocr_used": sp.page in ocr_pages,
                                "ocr_skip_reason": (
                                    None
                                    if sp.page in ocr_pages
                                    else ocr_skips.get(sp.page)
                                ),
                                "unsure_boxes": unsure.get(sp.page, []),
                            }
                        )
                        for sp in s.meta.scanned_pages
                    ]
                    if ocr_pages:
                        s.detection.warnings.append(
                            f"OCR indexed {len(ocr_pages)} scanned page(s) — review "
                            "low-confidence proposals carefully; OCR can misread."
                        )
                if unsearched:
                    s.detection.warnings.append(unsearched)
                s.detection.status = DetectionStatus.DONE
                s.detection.active_level = None
                s.detection.mode = mode
                s.detection.level = resolved_level
                profile = engine.profile_info()
                for name in profile["skipped_optional_detectors"]:
                    s.detection.warnings.append(f"Optional detection layer skipped: {name}.")
                s.proposals = proposals
                if office_image_ocr:
                    s.detection.warnings.append(
                        "OCR found text inside embedded image(s) — those regions "
                        "are box-redacted on export regardless of style; review "
                        "low-confidence proposals carefully."
                    )
                s.detection.profile = dict(profile, provenance="completed_scan", mode=mode,
                    level=resolved_level, document_kind=kind, warnings=list(s.detection.warnings),
                    ocr_configured={"enabled": settings.ocr_enabled, "backend": settings.ocr_backend})

            update(mark_done)
    except Exception as exc:
        mark_error(exc)


def _with_ocr_confidence(pdoc: PdfDocument, span):
    """Spans over OCR'd words inherit the weakest word confidence and gain
    the OCR source tag, so review can prioritize shaky reads."""
    from redactor.models import Source

    words = pdoc.words_in_range(span.start, span.end)
    min_conf = min((w.confidence for w in words), default=1.0)
    if min_conf >= 1.0:
        return span
    return span.model_copy(
        update={
            "confidence": round(span.confidence * min_conf, 3),
            "sources": list(dict.fromkeys([*span.sources, Source.OCR])),
        }
    )


def _watchlist_spans(text: str, terms: list[str]):
    """Every occurrence of every watchlist term, as spans.

    Delegates to ``detection.watchlist`` (shared with search-and-redact) so
    pre-listed terms match robustly (case, Unicode folding, phrase/identifier
    gaps, word boundaries).
    """
    from redactor.detection.watchlist import watchlist_spans

    return watchlist_spans(text, terms)


def _canonical_text(store: SessionStore, doc_id: str) -> tuple[str, str]:
    """(kind, canonical text) — the string detection/search offsets index."""
    kind = store.load(doc_id).meta.kind
    if kind in OFFICE_KINDS:
        from redactor.office.service import office_canonical_text

        return kind, office_canonical_text(store, doc_id, kind)
    with PdfDocument(store.original_pdf(doc_id), ocr=True) as pdoc:
        return kind, pdoc.text


def search_text(store: SessionStore, doc_id: str, query: str) -> list[dict]:
    """All occurrences of query in the document, with locations and snippets.

    Uses the same robust term matcher as the watchlist (case-insensitive,
    Unicode-folded, phrase/identifier gaps, whole-term boundaries).
    """
    from redactor.detection.broken import find_every_form

    kind, text = _canonical_text(store, doc_id)
    occurrences = find_every_form(text, query)
    boxes_per = _boxes_for_ranges(store, doc_id, kind, text, occurrences)
    out = []
    for (start, end), boxes in zip(occurrences, boxes_per):
        if kind not in OFFICE_KINDS and not boxes:
            continue
        snippet_start = max(0, start - 40)
        out.append(
            {
                "start": start,
                "end": end,
                "page": boxes[0].page if boxes else 0,
                "snippet": text[snippet_start : end + 40].replace("\f", " ⏎ "),
            }
        )
    return out


def _boxes_for_ranges(
    store: SessionStore,
    doc_id: str,
    kind: str,
    text: str,
    ranges: list[tuple[int, int]],
) -> list[list[RedactionBox]]:
    """Display boxes for canonical-text ranges (advisory for office formats)."""
    if not ranges:
        return []
    if kind in OFFICE_KINDS:
        from redactor.models import Category, Source, TextSpan
        from redactor.office.service import office_text_and_images, review_boxes

        spans = [
            TextSpan(
                start=s, end=e, text=text[s:e], category=Category.OTHER,
                confidence=1.0, sources=[Source.SEARCH],
            )
            for s, e in ranges
        ]
        doc_len, image_index = len(text), []
        if any(e > text.find("\f") >= 0 for _, e in ranges):  # may lie in a picture
            _, doc_len, image_index = office_text_and_images(store, doc_id, kind)
        return review_boxes(
            store, doc_id, kind, spans, text=text, doc_len=doc_len, image_index=image_index)
    with PdfDocument(store.original_pdf(doc_id), ocr=True) as pdoc:
        return [locate(pdoc, s, e) for s, e in ranges]


def redact_text_everywhere(
    store: SessionStore, doc_id: str, query: str, replacement: str | None = None
) -> list[Proposal]:
    """Search-and-redact: every occurrence of query ends up accepted.

    Returns the proposals created or changed.

    An occurrence that already has a suggestion with the same range reuses it:
    an open or rejected suggestion becomes accepted (the user just asked for
    this text everywhere). An occurrence inside an already accepted, larger
    redaction is left alone. Anything else gets a new accepted proposal.

    Matching matches the watchlist matcher (case, Unicode fold, wraps/dashes,
    whole-term boundaries). With `replacement`, every touched proposal carries
    it (dashboard replace-all: "physically change every X into Y" on
    replace-mode export)."""
    from redactor.models import Category, Source, TextSpan
    from redactor.detection.broken import find_every_form, letters_of

    kind, text = _canonical_text(store, doc_id)
    created: list[Proposal] = []
    changed: list[Proposal] = []
    with store.lock(doc_id):
        state = store.load(doc_id)
        occurrences = find_every_form(text, query)
        by_range: dict[tuple[int, int], list[Proposal]] = {}
        for p in state.proposals:
            if p.span is not None:
                by_range.setdefault((p.span.start, p.span.end), []).append(p)
        accepted = [
            (p.span.start, p.span.end)
            for p in state.proposals
            if p.span is not None and p.status is ProposalStatus.ACCEPTED
        ]
        new_ranges: list[tuple[int, int]] = []
        for start, end in occurrences:
            same = by_range.get((start, end), [])
            if same:
                for p in same:
                    touched = False
                    if p.status is not ProposalStatus.ACCEPTED:
                        p.status = ProposalStatus.ACCEPTED
                        touched = True
                    if replacement is not None and p.replacement != replacement:
                        p.replacement = replacement
                        touched = True
                    if touched:
                        changed.append(p)
                continue
            if any(s <= start and e >= end for s, e in accepted):
                continue
            new_ranges.append((start, end))
        boxes_per = _boxes_for_ranges(store, doc_id, kind, text, new_ranges)
        for (start, end), boxes in zip(new_ranges, boxes_per):
            if kind not in OFFICE_KINDS and not boxes:
                continue
            created.append(
                Proposal(
                    id=uuid.uuid4().hex[:10],
                    span=TextSpan(
                        start=start,
                        end=end,
                        text=text[start:end],
                        category=Category.OTHER,
                        confidence=1.0,
                        sources=[Source.SEARCH],
                        # "설윤⏎재" is the searched "설윤재": same label, same stand-in.
                        entity_key=query.strip() if letters_of(text[start:end])[0] == letters_of(query)[0]
                        and " ".join(text[start:end].split()).casefold() != " ".join(query.split()).casefold()
                        else None,
                    ),
                    boxes=boxes,
                    status=ProposalStatus.ACCEPTED,
                    replacement=replacement,
                )
            )
        if kind not in OFFICE_KINDS and created:
            from redactor.pdf.twocolumn import pair_twocolumn_proposals

            with PdfDocument(store.original_pdf(doc_id), ocr=True) as pdoc:
                paired = pair_twocolumn_proposals(pdoc, created)
            # pair_twocolumn returns seed+extras; only append the new partners.
            created_ids = {p.id for p in created}
            extras = [p for p in paired if p.id not in created_ids]
            created.extend(extras)
        state.proposals.extend(created)
        store.save(doc_id, state)
    return changed + created


class ExportRefused(Exception):
    def __init__(self, code: str, detail: str, leaks: list[str] | None = None,
                 missed: list[Proposal] | None = None):
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.leaks = leaks or []
        # Occurrences to add to the review list so the refusal can be resolved.
        self.missed = missed or []


# Alias label prefixes per category, for "renaming" exports that keep the
# document readable for downstream cloud AI.
_ALIAS_PREFIX = {
    "person": "Person",
    "org": "Organization",
    "address": "Address",
    "phone": "Phone",
    "email": "Email",
    "amount": "Amount",
    "date": "Date",
    "date_operative": "Date",
    "id": "ID",
    "ssn": "SSN",
    "credit_card": "Card",
    "bank": "Bank Account",
    "gov_id": "Gov ID",
    "ip": "IP",
    "url": "URL",
    "crypto": "Wallet",
    "jurisdiction": "Jurisdiction",
    "other": "Term",
}

_SUBTYPE_ALIAS_PREFIX = {
    "attorney": "Attorney",
    "executive": "Executive",
    "representative": "Representative",
    "law_firm": "Law Firm",
    "company": "Company",
    "registered_address": "Registered Address",
    "office_address": "Office Address",
    "passport": "Passport",
    "driver_license": "Driver License",
    "national_id": "National ID",
}

_KO_ALIAS_PREFIX = {
    "person": "인물",
    "org": "기관",
    "address": "주소",
    "phone": "전화번호",
    "email": "이메일",
    "amount": "금액",
    "date": "날짜",
    "date_operative": "날짜",
    "id": "식별번호",
    "ssn": "신분증번호",
    "credit_card": "카드번호",
    "bank": "계좌번호",
    "gov_id": "신분증번호",
    "ip": "IP",
    "url": "URL",
    "crypto": "지갑주소",
    "jurisdiction": "관할",
    "other": "항목",
}

_KO_SUBTYPE_ALIAS_PREFIX = {
    "attorney": "인물",
    "executive": "인물",
    "representative": "인물",
    "law_firm": "기관",
    "company": "회사",
    "registered_address": "주소",
    "office_address": "주소",
    "passport": "신분증번호",
    "driver_license": "신분증번호",
    "national_id": "신분증번호",
}


def _contains_hangul(value: str) -> bool:
    return any("가" <= ch <= "힣" for ch in value)


def build_alias_map(state: DocumentState, *, doc=None) -> dict[str, str]:
    """Stable surface-text -> label assignment ("Person 1", "Organization 2"),
    numbered by first appearance in the document."""
    accepted = sorted(
        (p for p in state.proposals if p.status is ProposalStatus.ACCEPTED and p.span),
        key=lambda p: p.span.start,
    )
    korean_context = any(_contains_hangul(p.span.text) for p in accepted)
    entity_prefixes: dict[tuple[str, str], str] = {}
    for p in accepted:
        category = p.span.category.value
        identity = (category, p.span.entity_key or p.span.text)
        use_korean = _contains_hangul(p.span.text) or (
            korean_context
            and p.span.category.value in {"phone", "gov_id", "ssn", "credit_card", "bank", "id"}
        )
        subtype_prefixes = _KO_SUBTYPE_ALIAS_PREFIX if use_korean else _SUBTYPE_ALIAS_PREFIX
        specific = subtype_prefixes.get(p.span.subtype or "")
        if specific is not None:
            entity_prefixes.setdefault(identity, specific)
    alias_map: dict[str, str] = {}
    counters: dict[str, int] = {}
    entity_labels: dict[tuple[str, str], str] = {}
    for p in accepted:
        text = p.span.text
        if text in alias_map:
            continue
        category = p.span.category.value
        identity = (category, p.span.entity_key or text)
        label = entity_labels.get(identity)
        if label is None:
            use_korean = _contains_hangul(text) or (
                korean_context
                and category in {"phone", "gov_id", "ssn", "credit_card", "bank", "id"}
            )
            defaults = _KO_ALIAS_PREFIX if use_korean else _ALIAS_PREFIX
            prefix = entity_prefixes.get(identity, defaults.get(category, "항목" if use_korean else "Term"))
            counters[prefix] = counters.get(prefix, 0) + 1
            label = f"{prefix} {counters[prefix]}"
            entity_labels[identity] = label
        alias_map[text] = label
    if state.meta.kind == "pdf":
        ordinals = {label: i for i, label in enumerate(dict.fromkeys(alias_map.values()), 1)}
        compact = set()
        for proposal in accepted:
            label = alias_map[proposal.span.text]
            for page in {box.page for box in proposal.boxes}:
                try:
                    _text_anchor([box for box in proposal.boxes if box.page == page], label, maximum=7, doc=doc)
                except TextInsertionError:
                    compact.add(label)
        alias_map = {text: f"{label[0]}{ordinals[label]}" if label in compact else label
                     for text, label in alias_map.items()}
    # A category name can itself be selected (e.g. "Address"); do not echo it.
    surfaces = [_norm_ws(text) for text in alias_map]
    safe_labels = {}
    used = set(alias_map.values())
    for ordinal, label in enumerate(dict.fromkeys(alias_map.values()), 1):
        if not any(surface in _norm_ws(label) for surface in surfaces):
            continue
        candidate = next((f"{prefix}{number}" for number in range(ordinal, ordinal + 1000)
                          for prefix in "XABCDEFGHIJKLMNOPQRSTUVWXYZ"
                          if f"{prefix}{number}" not in used
                          and not any(surface in _norm_ws(f"{prefix}{number}") for surface in surfaces)), None)
        if candidate is None:
            raise ExportRefused("replacement_collision", "No safe alias is available; use an explicit replacement or black-box mode")
        safe_labels[label] = candidate
        used.add(candidate)
    alias_map = {text: safe_labels.get(label, label) for text, label in alias_map.items()}
    return alias_map


def wiped_pages(state: DocumentState) -> set[int]:
    """Pages an accepted whole-page redaction removes entirely."""
    return {
        box.page
        for p in state.proposals
        if p.status is ProposalStatus.ACCEPTED and p.scope == "page"
        for box in p.boxes
    }


def _visible_boxes(p: Proposal, wiped: set[int]) -> list[RedactionBox]:
    """A wiped page keeps only its own page box; other boxes there are moot."""
    if p.scope == "page":
        return p.boxes
    return [box for box in p.boxes if box.page not in wiped]


def image_layer_ids(state: DocumentState) -> set[str]:
    """Accepted proposals whose content is pixels, not text: whole-image and
    whole-page regions, and anything on an OCR'd scanned page. Replace style
    never types a stand-in onto pixels — these always render as Label."""
    ocr_pages = {s.page for s in state.meta.scanned_pages if s.ocr_used}
    return {
        p.id
        for p in state.proposals
        if p.status is ProposalStatus.ACCEPTED
        and (p.scope is not None
             or any(b.page in ocr_pages for b in p.boxes)
             or (p.span is not None and Source.OCR in p.span.sources))
    }


def proposal_label(p: Proposal, alias_map: dict[str, str]) -> str | None:
    """Label text for one accepted proposal in Label style."""
    if p.scope in REGION_LABELS:
        return REGION_LABELS[p.scope]
    if p.span is not None:
        return alias_map.get(p.span.text)
    return "Redacted"


def _labeled_boxes(
    state: DocumentState, alias_map: dict[str, str] | None, *, doc=None,
    only: set[str] | None = None,
) -> list[tuple[RedactionBox, str | None]]:
    out: list[tuple[RedactionBox, str | None]] = []
    wiped = wiped_pages(state)
    for p in state.proposals:
        if p.status is not ProposalStatus.ACCEPTED:
            continue
        if only is not None and p.id not in only:
            continue
        boxes = _visible_boxes(p, wiped)
        label = proposal_label(p, alias_map) if alias_map is not None else None
        anchors = []
        if label:
            for page in sorted({box.page for box in boxes}):
                try:
                    anchors.append(_text_anchor([box for box in boxes if box.page == page], label,
                                                maximum=7, doc=doc))
                except TextInsertionError:
                    # Even the compact label ("기256") is wider than every box on
                    # this page, and a label cannot be retyped shorter: black box.
                    continue
        out.extend((box, label if box in anchors else None) for box in boxes)
    return out


def get_vault() -> PseudonymVault:
    return PseudonymVault(get_settings().pseudonyms_path)


def build_replacement_map(
    state: DocumentState, vault: PseudonymVault
) -> dict[str, str | None]:
    """proposal id -> replacement text for replace-mode rendering.

    User override wins; otherwise the machine-wide vault supplies a stable
    fake (same surface+category -> same fake, in every document). Manual
    boxes without an override have no known text and map to None (black box).
    """
    out: dict[str, str | None] = {}
    originals = [
        p.span.text for p in state.proposals
        if p.status is ProposalStatus.ACCEPTED and p.span is not None
    ]
    vault.protect(originals)
    for p in state.proposals:
        if p.status is not ProposalStatus.ACCEPTED:
            continue
        if p.replacement:
            out[p.id] = p.replacement
        elif p.span is not None:
            try:
                out[p.id] = vault.get_or_create(
                    p.span.text,
                    p.span.category,
                    subtype=p.span.subtype,
                    entity_key=p.span.entity_key,
                )
            except RuntimeError:
                # No safe stand-in exists: black out this one item rather than
                # fail the whole export.
                log.warning("no unique pseudonym; blacking out proposal %s", p.id)
                out[p.id] = None
                continue
            # A stand-in stored from an earlier document can contain one of
            # this document's originals ("2026년 10월 07일" beside a real
            # "2026년 10월"). Stored fakes never change, so black out this item.
            fake = _norm_ws(out[p.id] or "")
            if fake and any(_surface_as_token(fake, _norm_ws(o))
                            # Numbers are checked as plain text, the way the
                            # export check reads them: "2026.10.03" re-shows "2026.1".
                            or (any(ch.isdigit() for ch in o) and _norm_ws(o) in fake)
                            for o in originals):
                log.warning("stored pseudonym contains another original; blacking out %s", p.id)
                out[p.id] = None
        else:
            out[p.id] = None
    return out


def _replacement_items(
    state: DocumentState, replacement_map: dict[str, str | None]
) -> list[tuple[list[RedactionBox], str | None]]:
    wiped = wiped_pages(state)
    images = image_layer_ids(state)
    items = []
    for p in state.proposals:
        if p.status is not ProposalStatus.ACCEPTED or p.id in images:
            continue
        boxes = _visible_boxes(p, wiped)
        if boxes:
            items.append((boxes, replacement_map.get(p.id)))
    return items


def _render(
    state: DocumentState, mode: str, src: Path, out: Path, policy=None
) -> tuple[dict[str, str], list[str], dict[str, str | None]]:
    """Write the redacted/replaced PDF for the given mode.

    Returns (alias_map, inserted_texts, replacement_map); empties where not
    applicable. Raises ExportRefused("no_redactions") when nothing is accepted.
    Whole-page redactions first swap the page for a blank one. In Replace
    style, image content (scans, whole images, whole pages) is drawn as Label.

    A policy overrides the box/label rendering per category: pseudonym spans
    draw the vault stand-in, mask spans draw the tail display, hash spans draw
    the salted prefix.
    """
    import fitz
    import tempfile

    if not any(p.status is ProposalStatus.ACCEPTED and p.boxes for p in state.proposals):
        raise ExportRefused("no_redactions", "No accepted redactions to apply.")
    from redactor.policies import policy_replacements

    # Policy text first; a per-proposal replacement override still wins.
    policy_texts = policy_replacements(state.proposals, policy) if policy else {}
    for p in state.proposals:
        text = policy_texts.get(p.id)
        if text is not None and p.status is ProposalStatus.ACCEPTED and not p.replacement:
            p.replacement = text

    with tempfile.TemporaryDirectory(prefix="blackbar-render-", dir=out.parent) as tmp:
        wiped = wiped_pages(state)
        if wiped:
            from redactor.pdf.redact import wipe_pages

            wiped_src = Path(tmp) / "wiped.pdf"
            wipe_pages(src, wiped, wiped_src)
            src = wiped_src
        if mode == "replace" or policy_texts:
            replacement_map = image_free_replacement_map(state)
            # The policy's drawn text (mask tail / hash prefix) overrides the
            # vault stand-in; only proposals without a user override.
            for pid, text in policy_texts.items():
                p = next((q for q in state.proposals if q.id == pid), None)
                if p is not None and p.status is ProposalStatus.ACCEPTED and not p.replacement:
                    replacement_map[pid] = text
            items = _replacement_items(state, replacement_map)
            images = image_layer_ids(state)
            alias_map: dict[str, str] = {}
            try:
                if images:
                    with fitz.open(src) as doc:
                        alias_map = image_alias_map(state, doc=doc)
                        labeled = _labeled_boxes(state, alias_map, doc=doc, only=images)
                    if labeled:
                        labeled_src = Path(tmp) / "labeled.pdf"
                        apply_redactions(src, labeled, labeled_src)
                        src = labeled_src
                inserted = apply_replacements(src, items, out)
            except TextInsertionError as exc:
                raise ExportRefused("replacement_does_not_fit", str(exc)) from exc
            return alias_map, inserted, replacement_map
        try:
            with fitz.open(src) as doc:
                alias_map = build_alias_map(state, doc=doc) if mode == "label" else None
                labeled = _labeled_boxes(state, alias_map, doc=doc)
            if not labeled:
                raise ExportRefused("no_redactions", "No accepted redactions to apply.")
            apply_redactions(src, labeled, out)
        except TextInsertionError as exc:
            raise ExportRefused("replacement_does_not_fit", str(exc)) from exc
        return alias_map or {}, [], {}


IMAGE_LABEL_NOTE = (
    "Images and scanned pages use Label in Replace style: stand-in text is "
    "never typed onto pixels."
)


def image_free_replacement_map(state: DocumentState) -> dict[str, str | None]:
    """Replace-style stand-ins, leaving out image content (drawn as Label)."""
    images = image_layer_ids(state)
    return {pid: text for pid, text in build_replacement_map(state, get_vault()).items()
            if pid not in images}


def image_alias_map(state: DocumentState, *, doc=None) -> dict[str, str]:
    """Label-style aliases for the image-content proposals of a Replace export,
    numbered exactly as a Label export would number them."""
    images = image_layer_ids(state)
    surfaces = {p.span.text for p in state.proposals if p.id in images and p.span is not None}
    return {text: label for text, label in build_alias_map(state, doc=doc).items() if text in surfaces}


def build_preview(store: SessionStore, doc_id: str, mode: str = "box", policy=None) -> Path:
    state = store.load(doc_id)
    if state.meta.kind in OFFICE_KINDS:
        from redactor.office.service import build_office_preview

        return build_office_preview(store, doc_id, mode, state.meta.kind)
    _render(state, mode, store.original_pdf(doc_id), store.preview_pdf(doc_id), policy=policy)
    return store.preview_pdf(doc_id)


def build_manifest_for(
    state: DocumentState,
    out: Path,
    extraction_safe: bool,
    notes: list[str],
    mode: str,
    *,
    ocr_pages: list[int] | None = None,
    office_native_reread: bool = False,
    unattended_accept_all: bool = False,
    raster_pages: list[int] | None = None,
    embedded_image_ocr_pages: list[int] | None = None,
    flatten: bool = False,
    flatten_page_hashes: list[str] | None = None,
    policy=None,
    masked_originals: dict[str, str] | None = None,
):
    """build_manifest + the replacement-mode fields shared by PDF and DOCX."""
    manifest = build_manifest(
        state,
        out,
        extraction_safe=extraction_safe,
        notes=notes,
        ocr_pages=ocr_pages,
        office_native_reread=office_native_reread,
        unattended_accept_all=unattended_accept_all,
        raster_pages=raster_pages,
        embedded_image_ocr_pages=embedded_image_ocr_pages,
    )
    vault_supplied = sum(
        1
        for p in state.proposals
        if p.status is ProposalStatus.ACCEPTED and p.span and not p.replacement
    )
    update: dict = {
        "replacement_mode": mode,
        "flatten": flatten,
        "flatten_page_hashes": list(flatten_page_hashes or []),
        "pseudonyms_used": vault_supplied if mode == "replace" else 0,
    }
    if policy is not None:
        update["policy"] = {
            "strategies": dict(policy.strategies),
            "default": policy.default,
        }
    if masked_originals:
        update["masked_originals"] = dict(masked_originals)
    return manifest.model_copy(update=update)


def export_document(
    store: SessionStore,
    doc_id: str,
    acknowledge_scanned: bool = False,
    mode: str = "box",
    require_all_reviewed: bool = False,
    unattended_accept_all: bool = False,
    flatten: bool = False,
    policy=None,
) -> tuple[Path, Path, VerificationResult]:
    """Serialize export with review edits and publish only a verified result.

    A failed re-export revokes the previous result and deletes partial output.
    Nested service writes use the store's reentrant document lock.
    flatten=True rewrites the verified PDF as pixels (no text layer).
    """
    import json

    from redactor.models import Manifest
    from redactor.session.manifest import build_receipt

    with store.lock(doc_id):
        state = store.load(doc_id)
        state.exported = False
        store.save(doc_id, state)
        store.remove_exports(doc_id)
        try:
            if state.detection.status is DetectionStatus.RUNNING:
                raise ExportRefused("detection_running", "Detection is still running; review its results before export.")
            result = _export_document(
                store, doc_id, acknowledge_scanned, mode,
                require_all_reviewed, unattended_accept_all, flatten=flatten,
                policy=policy,
            )
            manifest = Manifest.model_validate_json(result[1].read_text())
            store.receipt_json(doc_id).write_text(json.dumps(build_receipt(manifest), indent=2))
            fresh = store.load(doc_id)
            fresh.exported = True
            store.save(doc_id, fresh)
            return result
        except Exception as exc:
            fresh = store.load(doc_id)
            fresh.exported = False
            if isinstance(exc, ExportRefused):
                fresh.proposals.extend(exc.missed)
            store.save(doc_id, fresh)
            store.remove_exports(doc_id)
            raise


def _boxes_cover_rect(rect, boxes) -> bool:
    """Require the union of accepted boxes to cover a complete source word."""
    # PyMuPDF rectangle intersections round to float32 and create false uncovered slivers.
    remaining = [tuple(rect)]
    for box in boxes:
        next_parts = []
        for part in remaining:
            hit = (max(part[0], box.x0), max(part[1], box.y0),
                   min(part[2], box.x1), min(part[3], box.y1))
            if hit[0] >= hit[2] or hit[1] >= hit[3]:
                next_parts.append(part)
            else:
                next_parts.extend(r for r in (
                    (part[0], part[1], part[2], hit[1]),
                    (part[0], hit[3], part[2], part[3]),
                    (part[0], hit[1], hit[0], hit[3]),
                    (hit[2], hit[1], part[2], hit[3]),
                ) if r[0] < r[2] and r[1] < r[3])
        remaining = next_parts
    return not remaining


PICTURES_NOT_CHECKED_NOTE = (
    "Pictures were not re-read for accepted text, because OCR is off or not installed.")


def refuse_pictures(found) -> None:
    """Stop while a picture shows accepted text, or cannot be read, and nobody decided."""
    if not found:
        return
    from redactor.pictures import picture_proposals

    missed = picture_proposals(found)
    raise ExportRefused(
        "unreviewed_text",
        f"Export blocked: {len(missed)} picture(s) may still show text you redacted. "
        "Each is now an open change: accept it to black out the picture, or reject it "
        "to keep the picture, then export again.",
        leaks=list(dict.fromkeys(f"{picture.name}: {reason}" for picture, reason in found)),
        missed=missed,
    )


def unsure_note(state: DocumentState) -> str | None:
    """What to tell someone about doubtful places on scans that no accepted box covers."""
    covering = [b for p in state.proposals if p.status is ProposalStatus.ACCEPTED for b in p.boxes]
    pages = {}
    for scanned in state.meta.scanned_pages:
        open_places = [b for b in scanned.unsure_boxes if not _boxes_cover_rect(
            (b.x0 + 2, b.y0 + 2, b.x1 - 2, b.y1 - 2), [c for c in covering if c.page == b.page])]
        if open_places:
            pages[scanned.page + 1] = len(open_places)
    if not pages:
        return None
    where = ", ".join(f"page {page}: {count}" for page, count in pages.items())
    return ("Some places on scanned pages could not be read clearly, so names there may have been "
            f"missed ({where}). Check them by eye.")


def _offer_text_found_on_scans(
    out: Path, state: DocumentState, leaks: list[str], reread_words: dict[int, list],
) -> None:
    """Turn accepted text that only the re-read made out into changes to review.

    Without a box to accept, the reviewer would be told that a scan still shows
    a name but not where.
    """
    import ast

    import fitz

    from redactor.ocr.engine import OcrError, ocr_page
    from redactor.survivors import found_on_page

    by_page: dict[int, list[str]] = {}
    for leak in leaks:
        m = re.fullmatch(r"re-OCR page (\d+): (.+)", leak, re.S)
        if m is None:
            return
        by_page.setdefault(int(m.group(1)), []).append(ast.literal_eval(m.group(2)))
    missed = []
    with fitz.open(out) as doc:
        for page_no, surfaces in by_page.items():
            try:
                words = reread_words.get(page_no) or ocr_page(doc[page_no])
            except OcrError:
                return
            decided = [b for p in state.proposals for b in p.boxes if b.page == page_no]
            here = found_on_page(words, surfaces, decided, page_no)
            limits = doc[page_no].rect
            for p in here:
                box = p.boxes[0]
                p.boxes = [box.model_copy(update={
                    "x0": max(box.x0, limits.x0), "y0": max(box.y0, limits.y0),
                    "x1": min(box.x1, limits.x1), "y1": min(box.y1, limits.y1)})]
            missed.extend(here)
    if not missed:
        return
    out.unlink(missing_ok=True)
    raise ExportRefused(
        "unreviewed_text",
        f"Export blocked: text you redacted can still be read in {len(missed)} place(s) on a scanned page. "
        "Each is now an open box: accept or remove it, then export again.",
        leaks=leaks,
        missed=missed,
    )


def _refuse_unreviewed_text(store: SessionStore, doc_id: str, state: DocumentState):
    """Refuse while accepted text also appears where nobody has reviewed it.

    Returns the survey: what was knowingly kept and what should stay visible.
    """
    from redactor.survivors import survey

    with PdfDocument(store.original_pdf(doc_id), ocr=True) as source:
        found = survey(source, state.proposals, wiped_pages(state))
    if found.missed:
        count = len(found.missed)
        raise ExportRefused(
            "unreviewed_text",
            f"Export blocked: text you redacted also appears in {count} place(s) that "
            "were never reviewed. They are now open changes: accept or reject each, "
            "then export again.",
            leaks=list(dict.fromkeys(
                f"page {p.boxes[0].page + 1}: {p.span.text!r}" for p in found.missed)),
            missed=found.missed,
        )
    return found


def _refuse_cut_letters(store: SessionStore, doc_id: str, state: DocumentState) -> None:
    """Refuse when a box on a scanned page leaves part of a letter showing.

    Hand-drawn boxes are exempt: people use them on figures, stamps and tables,
    where crossing a line is intended.
    """
    import fitz

    from redactor.pdf.edge_ink import cut_letters

    wiped = wiped_pages(state)
    pages = {s.page for s in state.meta.scanned_pages if s.ocr_used} - wiped
    accepted = [p for p in state.proposals if p.status is ProposalStatus.ACCEPTED]
    leaks: list[str] = []
    with fitz.open(store.original_pdf(doc_id)) as source:
        for page_no in sorted(pages):
            covering = [b for p in accepted for b in p.boxes if b.page == page_no]
            checked = [(b, p.span.text) for p in accepted if p.span is not None
                       for b in p.boxes if b.page == page_no]
            cuts = cut_letters(source[page_no], [b for b, _ in checked], covering,
                               dpi=get_settings().ocr_dpi)
            for (_, text), sides in zip(checked, cuts):
                if sides:
                    leaks.append(f"page {page_no + 1}: {text!r} ({', '.join(sides)} edge)")
    if leaks:
        raise ExportRefused(
            "cut_letters",
            "Export blocked: part of a letter would still show beside a redaction box. "
            "Draw a box over the visible part, then export again.",
            leaks=list(dict.fromkeys(leaks)),
        )


def _export_document(
    store: SessionStore,
    doc_id: str,
    acknowledge_scanned: bool = False,
    mode: str = "box",
    require_all_reviewed: bool = False,
    unattended_accept_all: bool = False,
    flatten: bool = False,
    policy=None,
) -> tuple[Path, Path, VerificationResult]:
    """Apply accepted redactions, verify, and write redacted.pdf + manifest.

    Refuses (raises ExportRefused) when there is nothing accepted, when
    scanned pages are unacknowledged, or when verification finds leaks.
    mode="label" draws stable alias labels and records the alias map in the
    manifest; mode="replace" substitutes pseudonyms as real extractable text
    and writes the sensitive original->fake legend to a separate legend.json
    (never the manifest). A policy (redactor.policies.Policy) overrides the
    per-category rendering on top of the mode.
    """
    state = store.load(doc_id)

    if require_all_reviewed:
        pending = [
            p for p in state.proposals if p.status is ProposalStatus.PROPOSED
        ]
        if pending:
            raise ExportRefused(
                "review_incomplete",
                f"{len(pending)} proposal(s) still unreviewed — accept or reject "
                "all proposals before export.",
            )

    un_ocrd = [s for s in state.meta.scanned_pages if not s.ocr_used]
    if un_ocrd and not acknowledge_scanned:
        pages = [s.page + 1 for s in un_ocrd]
        raise ExportRefused(
            "scanned_pages",
            f"Pages {pages} look scanned/image-only and were NOT OCR'd "
            "(OCR engine missing, OCR disabled, or detection not run) — text on "
            "those pages is not detected or redacted. Export requires explicit "
            "acknowledgement.",
        )

    if mode == "replace":
        _refuse_replacement_collisions(state)

    if state.meta.kind in OFFICE_KINDS:
        from redactor.office.service import export_office

        return export_office(
            store,
            doc_id,
            state,
            mode,
            unattended_accept_all=unattended_accept_all,
            flatten=flatten,
            policy=policy,
        )

    accepted_surfaces = [
        p.span.text
        for p in state.proposals
        if p.status is ProposalStatus.ACCEPTED and p.span is not None
    ]
    from redactor.pdf.forms import scan_form_field_leaks

    form_leaks = scan_form_field_leaks(store.original_pdf(doc_id), accepted_surfaces)
    if form_leaks:
        raise ExportRefused(
            "pdf_form_fields",
            "Export blocked: this PDF has AcroForm/XFA fields that still contain "
            "accepted text (or XFA data that cannot be redacted safely). Clear or "
            "flatten the form fields, then export again.",
            leaks=form_leaks,
        )

    survey = _refuse_unreviewed_text(store, doc_id, state)
    kept = survey.kept
    _refuse_cut_letters(store, doc_id, state)

    store.export_dir(doc_id).mkdir(parents=True, exist_ok=True)
    out = store.redacted_pdf(doc_id)
    alias_map, inserted, replacement_map = _render(
        state, mode, store.original_pdf(doc_id), out, policy=policy
    )

    accepted_counts: dict[str, int] = {}
    for p in state.proposals:
        if p.status is ProposalStatus.ACCEPTED and p.span is not None:
            accepted_counts[p.span.text] = accepted_counts.get(p.span.text, 0) + 1
    requirements = [
        TextRequirement(text=text, accepted_occurrences=count)
        for text, count in accepted_counts.items()
    ]
    result = verify_redaction(store.original_pdf(doc_id), out, requirements)
    wiped = wiped_pages(state)
    # Wiped pages hold no source content any more; they get their own check below.
    ocr_page_idxs = [s.page for s in state.meta.scanned_pages if s.ocr_used and s.page not in wiped]
    raster_pages: list[int] = []
    embedded_image_ocr_pages: list[int] = []
    reread_words: dict[int, list] = {}
    if result.safe and ocr_page_idxs:
        from redactor.pdf.redact import verify_ocr_pages
        accepted = [p for p in state.proposals if p.status is ProposalStatus.ACCEPTED]
        image_bytes = None
        if (mode == "box" and Path(state.meta.filename).suffix.lower() == ".png"
                and ocr_page_idxs == [0] and accepted and all(p.span is None for p in accepted)
                and not unattended_accept_all):
            from redactor.pdf.raster_verify import RasterVerificationError, verify_manual_raster

            try:
                image_bytes = verify_manual_raster(store.original_pdf(doc_id), out,
                                                   [b for p in accepted for b in p.boxes])
            except RasterVerificationError as exc:
                raise ExportRefused("verification_failed", str(exc)) from exc
        if image_bytes is None:
            by_page = None
            scan_geometry_safe = True
            text_accepted = [p for p in accepted if p.span is not None]
            if all(p.boxes and all(0 <= b.page < state.meta.page_count for b in p.boxes)
                   for p in text_accepted):
                by_page = {page: [] for page in ocr_page_idxs}
                if text_accepted:
                    with PdfDocument(store.original_pdf(doc_id), ocr=True) as source:
                        for proposal in text_accepted:
                            span = proposal.span
                            words = source.words_in_range(span.start, span.end)
                            pages = {w.page for w in words}
                            # Edited boxes must not exclude the canonical source page.
                            if (not pages or source.text[span.start:span.end] != span.text
                                    or pages != {box.page for box in proposal.boxes}):
                                by_page = None
                                scan_geometry_safe = False
                                break
                            if any(not _boxes_cover_rect(w.rect, [b for b in proposal.boxes if b.page == w.page])
                                   for w in words if w.page in ocr_page_idxs):
                                scan_geometry_safe = False
                            for page in pages:
                                if page in by_page and span.text not in by_page[page]:
                                    by_page[page].append(span.text)
            verified_images = {}
            if (mode in {"box", "label"} and require_all_reviewed and not unattended_accept_all
                    and Path(state.meta.filename).suffix.lower() == ".pdf"
                    and by_page is not None and scan_geometry_safe):
                from redactor.pdf.raster_verify import RasterVerificationError, verify_scan_pages

                try:
                    scan_boxes = [b for p in accepted for b in p.boxes if b.page in ocr_page_idxs]
                    if mode == "label":
                        import fitz
                        with fitz.open(out) as labeled_pdf:
                            labels = [(b, text) for b, text in _labeled_boxes(state, alias_map, doc=labeled_pdf)
                                      if b.page in ocr_page_idxs]
                        verified_images = verify_scan_pages(store.original_pdf(doc_id), out, scan_boxes, labels=labels)
                    else:
                        verified_images = verify_scan_pages(store.original_pdf(doc_id), out, scan_boxes)
                except RasterVerificationError as exc:
                    raise ExportRefused("verification_failed", str(exc)) from exc
            if verified_images:
                import fitz
                from math import ceil
                from redactor.ocr.engine import lines_of, ocr_page
                from redactor.pdf.raster_verify import _MAX_PIXELS
                from redactor.survivors import still_readable

                with fitz.open(store.original_pdf(doc_id)) as source:
                    for page_no, image in verified_images.items():
                        original = source[page_no]
                        dpi = get_settings().ocr_dpi
                        if (dpi <= 0 or ceil(original.rect.width * dpi / 72)
                                * ceil(original.rect.height * dpi / 72) > _MAX_PIXELS):
                            raise ExportRefused("verification_failed", "Verified scan OCR probe exceeds its size limit")
                        with fitz.open() as probe:
                            page = probe.new_page(width=original.rect.width, height=original.rect.height)
                            rect = original.get_image_rects(original.get_images()[0][0])[0]
                            page.insert_image(rect, stream=image, keep_proportion=False)
                            # Keep displayed aspect and normal OCR preprocessing, without bar-shaped noise.
                            reread_words[page_no] = ocr_page(page)
                            reread = lines_of(reread_words[page_no])
                        result.leaks.extend(
                            f"re-OCR page {page_no}: {text!r}"
                            for text in still_readable(reread, page_no, list(accepted_counts), kept))
                result = VerificationResult(safe=not result.leaks, leaks=result.leaks)
                raster_pages = sorted(verified_images)
                embedded_image_ocr_pages = list(raster_pages)
            remaining_pages = [p for p in ocr_page_idxs if p not in verified_images]
            if remaining_pages and result.safe:
                visible = dict(survey.visible)
                for p in accepted if alias_map else []:
                    # Labels are meant to be read, even one that resembles a name.
                    for page in {b.page for b in p.boxes}:
                        visible[page] = f"{visible.get(page, '')} {proposal_label(p, alias_map) or ''}"
                shown_labels = []
                if alias_map:
                    import fitz
                    with fitz.open(out) as written:
                        shown_labels = _labeled_boxes(state, alias_map, doc=written)
                result = verify_ocr_pages(out, remaining_pages, [r.text for r in requirements],
                    labels=shown_labels,
                    sensitive_by_page=None if by_page is None else {p: by_page[p] for p in remaining_pages},
                    kept=kept, visible=visible, bars=[b for p in accepted for b in p.boxes])
        else:
            import tempfile
            from redactor.ocr.engine import ocr_image

            with tempfile.TemporaryDirectory(prefix="blackbar-verified-raster-") as tmp:
                image_path = Path(tmp) / "verified.png"
                image_path.write_bytes(image_bytes)
                ocr_image(image_path)  # Same configured backend and quality gate, without bar-shaped OCR noise.
            raster_pages = [0]
            embedded_image_ocr_pages = [0]
    if result.safe:
        import fitz

        from redactor.survivors import extra_copies

        with fitz.open(out) as written:
            shown = "\n".join(page.get_text() for page in written)
        leaks = [f"text left in the export: {text!r}" for text in extra_copies(
            survey.text, survey.removed, shown, accepted_surfaces)]
        result = VerificationResult(safe=not leaks, leaks=leaks)
    pictures_checked = True
    if result.safe:
        from redactor.pictures import can_read_pictures, check_pictures, pdf_pictures

        decided = [b for p in state.proposals if p.scope == "image"
                   and p.status is not ProposalStatus.ACCEPTED for b in p.boxes]
        pictures = pdf_pictures(out, {s.page for s in state.meta.scanned_pages} | wiped, kept, decided)
        pictures_checked = not pictures or can_read_pictures()
        if pictures_checked:
            refuse_pictures(check_pictures(pictures, accepted_surfaces))
    if result.safe:
        from redactor.pdf.cover_check import uncovered_spots

        proven = wiped | set(raster_pages)
        # Replace style types stand-ins over real text, which has no black box.
        images = image_layer_ids(state) if mode == "replace" else {p.id for p in state.proposals}
        spots: dict[bool, list[tuple[RedactionBox, str]]] = {True: [], False: []}
        for p in state.proposals:
            if p.status is ProposalStatus.ACCEPTED:
                name = repr(p.span.text) if p.span is not None else "a marked area"
                spots[p.id in images].extend((b, name) for b in p.boxes if b.page not in proven)
        leaks = uncovered_spots(out, spots[True], {s.page for s in state.meta.scanned_pages},
                                typed_over=spots[False])
        leaks += [f"page {page + 1}: {text!r} is not under its box"
                  for page, text in survey.moved if page not in proven]
        result = VerificationResult(safe=not leaks, leaks=leaks)
    if result.safe and mode == "replace":
        import fitz
        with fitz.open(out) as doc:
            locations = [_text_anchor(boxes, replacement, doc=doc) for boxes, replacement in _replacement_items(state, replacement_map)
                         if replacement is not None]
        result = _verify_replacements_present(out, inserted, result, locations=locations)
    if result.safe and mode in {"label", "replace"}:
        import fitz
        only = image_layer_ids(state) if mode == "replace" else None
        with fitz.open(out) as doc:
            labeled = [(box, label) for box, label in merge_collinear_boxes(
                _labeled_boxes(state, alias_map, doc=doc, only=only)) if label]
        if labeled:
            result = _verify_replacements_present(out, [label for box, label in labeled], result,
                                                  locations=[box for box, label in labeled])
    if result.safe and wiped:
        from redactor.pdf.redact import verify_wiped_pages

        allowed = {box.page: REGION_LABELS["page"] for p in state.proposals
                   if p.status is ProposalStatus.ACCEPTED and p.scope == "page"
                   for box in p.boxes} if mode != "box" else {}
        result = verify_wiped_pages(out, wiped, allowed)
    if not result.safe:
        _offer_text_found_on_scans(out, state, result.leaks, reread_words)
        out.unlink(missing_ok=True)
        raise ExportRefused(
            "verification_failed",
            "Export blocked: some accepted text may still be extractable. "
            "The incomplete export was destroyed. Adjust boxes, re-preview, "
            "and export again.",
            leaks=result.leaks,
        )

    flatten_page_hashes: list[str] = []
    if flatten:
        # Verified text layer is gone by design: rebuild every page as opaque
        # pixels. Runs after verification because the check needs the text.
        from redactor.pdf.render import flatten_to_images

        flatten_page_hashes = flatten_to_images(out, out.with_suffix(".flat.pdf"))
        out.with_suffix(".flat.pdf").replace(out)

    notes = list(state.detection.warnings)
    ocr_pages_1based = [s.page + 1 for s in state.meta.scanned_pages if s.ocr_used]
    un_ocrd_pages = [s.page + 1 for s in state.meta.scanned_pages if not s.ocr_used]
    if ocr_pages_1based:
        notes.append(f"OCR was used on page(s) {ocr_pages_1based}; " + (
            "eligible raster regions were pixel-verified and embedded images were re-OCR'd on export; "
            "other OCR pages retained whole-page verification."
            if embedded_image_ocr_pages else "those pages were text-detected and re-checked on export."))
    unsure = unsure_note(state)
    if unsure:
        notes.append(unsure)
    if un_ocrd_pages:
        notes.append(
            f"Image-only page(s) {un_ocrd_pages} were not OCR'd; user acknowledged "
            "residual risk on export."
        )
    if not pictures_checked:
        notes.append(PICTURES_NOT_CHECKED_NOTE)
    if mode == "replace":
        _write_legend(store, doc_id, state, replacement_map)
        notes.append(
            "Replace mode: a legend.json mapping replacements to originals was "
            "written next to this manifest. It contains the original sensitive "
            "values — never share it with the redacted file."
        )
        if image_layer_ids(state):
            notes.append(IMAGE_LABEL_NOTE)
    if wiped:
        notes.append(f"Whole page(s) {sorted(p + 1 for p in wiped)} were removed and replaced by a blank black page.")
    if unattended_accept_all:
        notes.append(
            "Unattended accept-all export (CLI): every proposal was accepted "
            "without interactive review."
        )
    if flatten:
        notes.append(
            "Flatten export: pages were rebuilt as 300 dpi pixels with no text "
            "layer — nothing is selectable, searchable or copyable."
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
        hashed = sum(
            1 for p in state.proposals
            if p.status is ProposalStatus.ACCEPTED and p.span is not None
            and policy.strategy_for(p.span.category) == "hash"
        )
        if hashed:
            notes.append(
                f"Policy export: {hashed} hashed value(s) drawn as salted SHA-256 "
                "prefixes — the same original links across documents, nothing "
                "original is exposed."
            )
    manifest = build_manifest_for(
        state,
        out,
        result.safe,
        notes,
        mode,
        ocr_pages=[p for p in ocr_page_idxs if p not in embedded_image_ocr_pages],
        unattended_accept_all=unattended_accept_all,
        raster_pages=raster_pages,
        embedded_image_ocr_pages=embedded_image_ocr_pages,
        flatten=flatten,
        flatten_page_hashes=flatten_page_hashes,
        policy=policy,
        masked_originals=masked_originals_map,
    )
    if alias_map:
        manifest = manifest.model_copy(update={"alias_map": alias_map})
    store.manifest_json(doc_id).write_text(manifest.model_dump_json(indent=2))

    return out, store.manifest_json(doc_id), result


def _norm_ws(s: str) -> str:
    return " ".join(s.split()).casefold()


def _surface_as_token(haystack: str, surface: str) -> bool:
    """True when `surface` appears in `haystack` as a whole token.

    Boundaries are non-alphanumeric (not just whitespace), so digit IDs still
    match inside hyphenated fakes (`555` in `555-0100`) while person-name
    substrings do not (`ann` must not match inside `joanna`).
    """
    if not surface:
        return False
    return (
        re.search(
            rf"(?<![0-9a-z]){re.escape(surface)}(?![0-9a-z])",
            haystack,
        )
        is not None
    )


def _refuse_replacement_collisions(state: DocumentState) -> None:
    """A replacement that contains an accepted original would re-introduce the
    very text being removed; verify_redaction would catch it after the fact,
    but refusing up front gives an actionable error instead of a destroyed
    export.

    Match on token boundaries (not raw substring): a short accepted name like
    ``Ann`` must not refuse a vault fake ``Joanna Smith`` just because
    ``ann`` is a letter-run inside ``joanna``.
    """
    accepted_surfaces = [
        _norm_ws(p.span.text)
        for p in state.proposals
        if p.status is ProposalStatus.ACCEPTED and p.span
    ]
    replacements = image_free_replacement_map(state)
    for p in state.proposals:
        if p.status is not ProposalStatus.ACCEPTED:
            continue
        replacement = replacements.get(p.id)
        if not replacement:
            continue
        norm_rep = _norm_ws(replacement)
        hit = next(
            (s for s in accepted_surfaces if _surface_as_token(norm_rep, s)),
            None,
        )
        if hit:
            raise ExportRefused(
                "replacement_collision",
                f"Replacement {replacement!r} contains the accepted original "
                f"{hit!r} — change the replacement before exporting.",
            )


def _verify_replacements_present(
    out: Path, inserted: list[str], base: VerificationResult, *, locations=None,
) -> VerificationResult:
    """Positive check: every inserted replacement must be extractable — that
    readability is the whole point of replace mode.

    Matching ignores ALL whitespace: re-flowed documents (LibreOffice proofs)
    may wrap a replacement at a hyphen with no extra character, splitting it
    in extraction ("412-555-\\n0120"). Loose matching is fine here — this is
    a presence/readability check, not the safety gate."""
    import fitz
    from pdfminer.high_level import extract_text

    def squash(s: str) -> str:
        # The CJK font writes "₩" with the glyph of its full-width twin "￦".
        return "".join(unicodedata.normalize("NFKC", s).split()).casefold()

    doc = fitz.open(out)
    try:
        text = squash("\n".join(page.get_text() for page in doc))
        local_missing = []
        if locations is not None:
            if len(locations) != len(inserted):
                return VerificationResult(False, ["Replacement verification region mismatch"])
            from redactor.pdf.redact import _annot_rect

            pages = {}
            for value, box in zip(inserted, locations):
                if box.page not in pages:
                    pages[box.page] = [c for b in doc[box.page].get_text("rawdict")["blocks"]
                        for line in b.get("lines", []) for span in line["spans"] for c in span["chars"]]
                rect = _annot_rect(doc[box.page], box)
                local = "".join(c["c"] for c in pages[box.page]
                    if rect.x0 <= (c["bbox"][0]+c["bbox"][2])/2 <= rect.x1
                    and rect.y0 <= (c["bbox"][1]+c["bbox"][3])/2 <= rect.y1)
                if squash(value) not in squash(local):
                    local_missing.append(value)
    finally:
        doc.close()
    miner = squash(extract_text(out))
    missing = local_missing + [t for t in inserted if squash(t) and (squash(t) not in text or squash(t) not in miner)]
    if missing:
        return VerificationResult(
            safe=False,
            leaks=[f"replacement not extractable: {t!r}" for t in missing],
        )
    return base


def _write_legend(
    store: SessionStore,
    doc_id: str,
    state: DocumentState,
    replacement_map: dict[str, str | None],
) -> None:
    """legend.json: replacement -> original, one row per accepted proposal.
    As sensitive as the source document; written 0600, never in the manifest."""
    import json
    import os

    rows = []
    for p in state.proposals:
        if p.status is not ProposalStatus.ACCEPTED or not replacement_map.get(p.id):
            continue
        rows.append(
            {
                "original": p.span.text if p.span else None,
                "replacement": replacement_map[p.id],
                "category": p.span.category.value if p.span else "manual",
            }
        )
    path = store.legend_json(doc_id)
    path.write_text(json.dumps(rows, indent=2) + "\n")
    os.chmod(path, 0o600)
