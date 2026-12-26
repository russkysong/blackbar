"""Apply visual redactions and independently verify extraction safety.

The verifier deliberately does NOT reuse the offset index that produced the
boxes — it re-opens the written file and searches with fitz text extraction,
fitz search_for, and pdfminer.six (a second, independent extractor). Export
must refuse unless verification passes.

Staged verify (perf): fitz paths always run. pdfminer runs only when fitz
found no leaks, as a confirmatory independent extractor. A *safe* result
still requires that confirmatory pdfminer pass — semantics are not weakened
(see docs/LIMITATIONS.md section Extraction safety).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from io import BytesIO, StringIO
from math import ceil, floor
from pathlib import Path

import fitz
from PIL import Image, ImageChops

from redactor.models import RedactionBox
from redactor.pdf.image_meta import strip_document_image_metadata


def _annot_rect(page: fitz.Page, box: RedactionBox) -> fitz.Rect:
    """Map an upright box onto the page content stream.

    OCR and the review UI use the upright page (top-left, y down), which is
    also what PDF.js displays. A page with /Rotate stores its scan in the
    unrotated content space. Redaction annots use that space, so an upright
    box has to be derotated or the black rectangle misses the glyphs.
    """
    rect = fitz.Rect(box.x0, box.y0, box.x1, box.y1)
    if page.rotation:
        rect = rect * page.derotation_matrix
    return rect

def merge_collinear_boxes(
    items: list[tuple[RedactionBox, str | None]],
) -> list[tuple[RedactionBox, str | None]]:
    """Join aligned overlapping boxes, never bridge public gaps or drop accepted pixels."""
    by_page: dict[int, list[tuple[RedactionBox, str | None]]] = {}
    for box, label in items:
        by_page.setdefault(box.page, []).append((box, label))
    out: list[tuple[RedactionBox, str | None]] = []
    for page, page_items in sorted(by_page.items()):
        page_items.sort(key=lambda item: (item[0].y0, item[0].x0))
        merged: list[tuple[RedactionBox, str | None]] = []
        for box, label in page_items:
            if merged:
                prev_box, prev_label = merged[-1]
                if (
                    prev_label == label
                    and prev_box.y0 == box.y0 and prev_box.y1 == box.y1
                    and box.x0 <= prev_box.x1
                ):
                    merged[-1] = (
                        RedactionBox(
                            page=page,
                            x0=min(prev_box.x0, box.x0),
                            y0=prev_box.y0,
                            x1=max(prev_box.x1, box.x1),
                            y1=prev_box.y1,
                        ),
                        label,
                    )
                    continue
            merged.append((box, label))
        out.extend(merged)
    return out


def apply_redactions(
    src: str | Path,
    boxes: list[RedactionBox] | list[tuple[RedactionBox, str | None]],
    out: str | Path,
) -> None:
    """Burn black-box redactions into a copy of src and scrub metadata.

    Items may be bare boxes or (box, label) pairs; a label ("Person 1") is
    drawn in white inside the black box, keeping the redacted document
    readable for downstream use without exposing the original text.
    """
    doc = fitz.open(src)
    try:
        labeled: list[tuple[RedactionBox, str | None]] = []
        for item in boxes:
            box, label = item if isinstance(item, tuple) else (item, None)
            labeled.append((box, label))
        labeled = merge_collinear_boxes(labeled)
        by_page: dict[int, list[tuple[RedactionBox, str | None]]] = {}
        for box, label in labeled:
            by_page.setdefault(box.page, []).append((box, label))
        for page_no, page_boxes in by_page.items():
            page = doc[page_no]
            for box, label in page_boxes:
                page.add_redact_annot(
                    _annot_rect(page, box),
                    fill=(0, 0, 0),
                )
            # PDF_REDACT_IMAGE_PIXELS: image content under each box is
            # destroyed, not just covered — true redaction on scanned pages.
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
        for box, label in labeled:
            if label:
                _insert_fitted(doc[box.page], box, label,
                               color=(1, 1, 1), maximum=7)
        _scrub_metadata(doc)
        doc.save(out, garbage=4, deflate=True, clean=True)
    finally:
        doc.close()


def wipe_pages(src: str | Path, pages: set[int], out: str | Path) -> None:
    """Replace each listed page with a blank page of the same upright size.

    Whole-page redaction: the page object, its content stream, images, fonts,
    annotations and widgets are dropped, not covered. Later passes draw the
    black box (and label) on the blank page."""
    doc = fitz.open(src)
    try:
        for page_no in sorted(pages):
            rect = doc[page_no].rect  # upright size (rotation applied)
            doc.delete_page(page_no)
            doc.new_page(pno=page_no, width=rect.width, height=rect.height)
        doc.save(out, garbage=4, deflate=True, clean=True)
    finally:
        doc.close()


def verify_wiped_pages(out: str | Path, pages: set[int], allowed: dict[int, str]) -> VerificationResult:
    """A wiped page may carry only its black box and, in Label style, its label."""
    leaks: list[str] = []
    with fitz.open(out) as doc:
        for page_no in sorted(pages):
            page = doc[page_no]
            if page.get_images(full=True):
                leaks.append(f"whole-page redaction: page {page_no + 1} still holds an image")
            text = _normalize(page.get_text("text"))
            if text != _normalize(allowed.get(page_no, "")):
                leaks.append(f"whole-page redaction: page {page_no + 1} still holds text")
    return VerificationResult(safe=not leaks, leaks=leaks)


def pdf_image_regions(src: str | Path, *, min_side: float = 24.0) -> list[RedactionBox]:
    """Visible raster images per page, as upright page rectangles.

    Images smaller than `min_side` points on either side (bullets, rules) are
    skipped; rectangles are clipped to the page and de-duplicated."""
    out: list[RedactionBox] = []
    with fitz.open(src) as doc:
        for page in doc:
            seen: set[tuple[float, float, float, float]] = set()
            for info in page.get_image_info():
                rect = (fitz.Rect(info["bbox"]) * page.rotation_matrix) & page.rect
                if rect.is_empty or rect.width < min_side or rect.height < min_side:
                    continue
                key = tuple(round(v, 1) for v in rect)
                if key in seen:
                    continue
                seen.add(key)
                out.append(RedactionBox(page=page.number, x0=rect.x0, y0=rect.y0, x1=rect.x1, y1=rect.y1))
    return out


_MARKER_FILL = (0.91, 0.95, 1.0)
_MARKER_LINE = (0.35, 0.55, 0.85)


class TextInsertionError(ValueError):
    """An intended label or replacement cannot be rendered within accepted bounds."""


def apply_replacements(
    src: str | Path,
    items: list[tuple[list[RedactionBox], str | None]],
    out: str | Path,
) -> list[str]:
    """Replace-mode redaction: remove originals, draw replacements as REAL
    extractable text with a subtle substitution marker.

    Each item is one accepted proposal: its boxes plus the replacement text
    (None means no text is known — e.g. a manual box without an override —
    and falls back to a black box). The replacement is fitted into the first usable
    box (font 11→4pt, wrapped when needed; otherwise export refuses);
    further boxes of a line-wrapped span get the marker only.

    Returns the complete texts actually inserted, so the caller can
    positively verify each one is extractable from the output.
    """
    doc = fitz.open(src)
    inserted: list[str] = []
    try:
        # Pass 1: redaction annots remove the original content. No fill for
        # replaced spans (the marker is drawn after); black for fallbacks.
        by_page: dict[int, bool] = {}
        for boxes, replacement in items:
            for box in boxes:
                page = doc[box.page]
                page.add_redact_annot(
                    _annot_rect(page, box),
                    fill=False if replacement is not None else (0, 0, 0),
                )
                by_page[box.page] = True
        for page_no in by_page:
            doc[page_no].apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)

        # Pass 2: markers + replacement text on top of the cleared areas.
        for boxes, replacement in items:
            if replacement is None:
                continue
            for box in boxes:
                page = doc[box.page]
                rect = _annot_rect(page, box)
                page.draw_rect(rect, fill=_MARKER_FILL, color=None, fill_opacity=0.55)
                if _runs_sideways(page, box):
                    under = (rect.bl, rect.br)
                else:
                    under = tuple(fitz.Point(x, box.y1) * page.derotation_matrix
                                  for x in (box.x0, box.x1))
                page.draw_line(
                    *under,
                    color=_MARKER_LINE,
                    width=0.7,
                )
            first = _text_anchor(boxes, replacement, doc=doc)
            inserted.append(_insert_fitted(doc[first.page], first, replacement))

        _scrub_metadata(doc)
        doc.save(out, garbage=4, deflate=True, clean=True)
        return inserted
    finally:
        doc.close()


def _fit_lines(rect: fitz.Rect, text: str, maximum: int = 11):
    """Plan complete text without mutating a page or silently shortening it."""
    from redactor.office.convert import _wrap_native_proof_lines

    font = fitz.Font("cjk")
    if any(not c.isspace() and not font.has_glyph(ord(c), fallback=True) for c in text):
        raise TextInsertionError("Replacement contains unsupported characters; choose a supported replacement")
    for size in range(maximum, 3, -1):
        lines = _wrap_native_proof_lines(text, font, size, rect.width)
        height = (font.ascender - font.descender) * size
        if len(lines) * height > rect.height or any(font.text_length(line, fontsize=size) > rect.width for line in lines):
            continue
        return font, size, lines
    raise TextInsertionError("Replacement text cannot fit inside the accepted region; use a shorter replacement")


def _runs_sideways(page: fitz.Page | None, box: RedactionBox) -> bool:
    """A tall, narrow box on a turned page: its text runs along the stored page."""
    return page is not None and page.rotation in (90, 270) and box.y1 - box.y0 > box.x1 - box.x0


def _plan_text(page: fitz.Page | None, box: RedactionBox, text: str, maximum: int = 11):
    """Lay the text out as the reader sees the page: (font, size, lines, sideways).

    Most pages stored sideways display upright, and so must the text. Where the
    original ran sideways on screen, following it avoids stacking single letters.
    """
    upright = None
    try:
        upright = _fit_lines(fitz.Rect(box.x0, box.y0, box.x1, box.y1), text, maximum)
    except TextInsertionError:
        if not _runs_sideways(page, box):
            raise
    if _runs_sideways(page, box) and (upright is None or len(upright[2]) > 1):
        try:
            along = _fit_lines(_annot_rect(page, box), text, maximum)
        except TextInsertionError:
            along = None
        if along is not None and (upright is None or len(along[2]) < len(upright[2])):
            return *along, True
    if upright is None:
        raise TextInsertionError("Replacement text cannot fit inside the accepted region; use a shorter replacement")
    return *upright, False


def _text_anchor(boxes: list[RedactionBox], text: str, maximum: int = 11, *, doc=None) -> RedactionBox:
    """Use an existing accepted rectangle; never enlarge over public content."""
    fits: list[tuple[int, int, int, RedactionBox]] = []
    for i, box in enumerate(boxes):
        try:
            _, size, lines, _ = _plan_text(doc[box.page] if doc is not None else None, box, text, maximum)
        except TextInsertionError:
            continue
        fits.append((len(lines), -size, i, box))
    # A wrapped number starts in a stub at the line's end, where a label breaks in two and cannot be read back.
    if fits:
        return min(fits, key=lambda f: f[:3])[3]
    # Name the stand-in, so the reviewer knows which row to shorten.
    raise TextInsertionError(
        f"Replacement “{text}” cannot fit inside the accepted region; "
        "type a shorter replacement for it in the review list"
    )


def _insert_fitted(page: fitz.Page, box: RedactionBox, text: str, *,
                   color=(0, 0, 0), maximum: int = 11) -> str:
    """Render the complete Unicode value inside accepted bounds, or refuse."""
    font, size, lines, sideways = _plan_text(page, box, text, maximum)
    corner = _annot_rect(page, box).tl if sideways else fitz.Point(box.x0, box.y0) * page.derotation_matrix
    height = (font.ascender - font.descender) * size
    writer = fitz.TextWriter(page.rect)
    for i, line in enumerate(lines):
        writer.append((corner.x, corner.y + font.ascender * size + i * height), line, font=font, fontsize=size)
    turn = (corner, fitz.Matrix(page.rotation)) if page.rotation and not sideways else None
    writer.write_text(page, color=color, morph=turn)
    return text


def _scrub_metadata(doc: fitz.Document) -> None:
    doc.set_metadata({})
    doc.del_xml_metadata()
    # Page extractors cannot see these carriers. Remove them wholesale,
    # including attachments whose payload is an entirely different format.
    for name in doc.embfile_names():
        doc.embfile_del(name)
    doc.set_toc([])
    for page in doc:
        for link in page.get_links():
            page.delete_link(link)
        for annot in list(page.annots() or []):
            page.delete_annot(annot)
    strip_document_image_metadata(doc)


def _nonpage_carrier_leaks(doc: fitz.Document) -> list[str]:
    """Independent structural gate: an export must not retain these carriers."""
    leaks = []
    if doc.embfile_count():
        leaks.append("PDF still contains embedded attachments")
    if doc.get_toc():
        leaks.append("PDF still contains bookmarks")
    for page in doc:
        if page.get_links():
            leaks.append(f"PDF still contains links on page {page.number + 1}")
        if list(page.annots() or []):
            leaks.append(f"PDF still contains annotations on page {page.number + 1}")
    return leaks


_WS = re.compile(r"\s+")
# PyMuPDF fills these after set_metadata({}). They are not author/title/subject.
_STRUCTURAL_METADATA_KEYS = frozenset({"format", "encryption"})


def _normalize(s: str) -> str:
    return _WS.sub(" ", s).casefold().strip()


def _user_metadata_blob(doc: fitz.Document) -> str:
    return _normalize(
        " ".join(
            v or ""
            for k, v in doc.metadata.items()
            if k not in _STRUCTURAL_METADATA_KEYS
        )
    )


@dataclass
class VerificationResult:
    safe: bool
    leaks: list[str] = field(default_factory=list)  # human-readable findings


@dataclass(frozen=True)
class TextRequirement:
    """One accepted surface form and how many occurrences the user redacted."""

    text: str
    accepted_occurrences: int


def _contains_surface(haystack: str, needle: str) -> bool:
    """True when `needle` starts at a token boundary.

    "Pres" inside "President" still matches: a short accepted token can be
    the start of a longer OCR word. "irs" inside "first" does not, because
    the match would begin mid-token.
    """
    if not needle:
        return False
    start = 0
    while True:
        found = haystack.find(needle, start)
        if found < 0:
            return False
        if found == 0 or not haystack[found - 1].isalnum():
            return True
        start = found + 1


def _count(haystack_norm: str, needle_norm: str) -> int:
    if not needle_norm:
        return 0
    count = 0
    start = 0
    while True:
        found = haystack_norm.find(needle_norm, start)
        if found < 0:
            return count
        if found == 0 or not haystack_norm[found - 1].isalnum():
            count += 1
        start = found + 1


# Justified CJK in a LibreOffice proof is often drawn as one glyph per syllable
# with a 2–4pt gap. PyMuPDF then returns one search rect per glyph, so a single
# surviving occurrence is counted several times and fails the allowance.
# Distinct hits on these proofs sit at least ~5pt apart; only tighter gaps, or
# a gap beside a too-narrow fragment, are pieces of one hit.
_SEARCH_FRAGMENT_GAP = 4.0
_SEARCH_FRAGMENT_TIGHT = 2.5
_SEARCH_FRAGMENT_NARROW = 10.0


def _cluster_search_rects(rects) -> list[fitz.Rect]:
    """Collapse per-glyph search fragments into one rect per occurrence."""
    ordered = sorted((fitz.Rect(rect) for rect in rects), key=lambda r: (round(r.y0, 1), r.x0))
    groups: list[fitz.Rect] = []
    for rect in ordered:
        if groups:
            prev = groups[-1]
            same_line = abs(prev.y0 - rect.y0) <= 0.8 and abs(prev.y1 - rect.y1) <= 0.8
            gap = rect.x0 - prev.x1
            narrow = min(prev.width, rect.width) <= _SEARCH_FRAGMENT_NARROW
            if same_line and 0.0 <= gap <= _SEARCH_FRAGMENT_GAP and (
                gap <= _SEARCH_FRAGMENT_TIGHT or narrow
            ):
                groups[-1] = prev | rect
                continue
        groups.append(rect)
    return groups


def _search_hit_count(page: fitz.Page, needle: str) -> int:
    return len(_cluster_search_rects(page.search_for(needle)))


def verify_redaction(
    original_pdf: str | Path,
    redacted_pdf: str | Path,
    requirements: list[TextRequirement],
) -> VerificationResult:
    """Occurrence-count verification, per independent extractor.

    A user may accept five occurrences of a name and deliberately reject the
    sixth — global absence would be a false alarm. Instead, for every
    extractor E and accepted text T:  count(E(redacted), T) must be at most
    count(E(original), T) - accepted_occurrences. Metadata must not contain
    any accepted text at all.
    """
    leaks: list[str] = []
    reqs = [
        (r, _normalize(r.text)) for r in requirements if _normalize(r.text)
    ]

    def fitz_norm_text(path: str | Path) -> str:
        doc = fitz.open(path)
        try:
            return _normalize("\n".join(page.get_text() for page in doc))
        finally:
            doc.close()

    # Stage 1: fitz get_text (always).
    before = fitz_norm_text(original_pdf)
    after = fitz_norm_text(redacted_pdf)
    for req, needle in reqs:
        allowed = max(0, _count(before, needle) - req.accepted_occurrences)
        remaining = _count(after, needle)
        if remaining > allowed:
            leaks.append(
                f"fitz get_text: {req.text!r} — {remaining} occurrence(s) remain, "
                f"at most {allowed} allowed"
            )

    doc = fitz.open(redacted_pdf)
    try:
        leaks.extend(_nonpage_carrier_leaks(doc))
        orig = fitz.open(original_pdf)
        try:
            for req, _needle in reqs:
                before_hits = sum(_search_hit_count(p, req.text) for p in orig)
                after_hits = sum(_search_hit_count(p, req.text) for p in doc)
                allowed = max(0, before_hits - req.accepted_occurrences)
                if after_hits > allowed:
                    leaks.append(
                        f"fitz search_for: {req.text!r} — {after_hits} hit(s) remain, "
                        f"at most {allowed} allowed"
                    )
        finally:
            orig.close()
        meta_blob = _user_metadata_blob(doc)
        for req, needle in reqs:
            if _contains_surface(meta_blob, needle):
                leaks.append(f"metadata: {req.text!r}")
    finally:
        doc.close()

    # Stage 2: pdfminer only when fitz stage is clean (confirmatory).
    if not leaks:
        before_m = _normalize(_pdfminer_text(original_pdf))
        after_m = _normalize(_pdfminer_text(redacted_pdf))
        for req, needle in reqs:
            allowed = max(0, _count(before_m, needle) - req.accepted_occurrences)
            remaining = _count(after_m, needle)
            if remaining > allowed:
                leaks.append(
                    f"pdfminer: {req.text!r} — {remaining} occurrence(s) remain, "
                    f"at most {allowed} allowed"
                )

    return VerificationResult(safe=not leaks, leaks=leaks)


def verify_absent(pdf_path: str | Path, sensitive_texts: list[str]) -> VerificationResult:
    """Check that none of the given strings survive in the written PDF.

    Matching is whitespace-collapsed and case-insensitive: stricter than the
    redaction itself, on purpose.
    """
    leaks: list[str] = []
    needles = [(t, _normalize(t)) for t in sensitive_texts if _normalize(t)]

    doc = fitz.open(pdf_path)
    try:
        leaks.extend(_nonpage_carrier_leaks(doc))
        fitz_text = _normalize("\n".join(page.get_text() for page in doc))
        for original, needle in needles:
            if _contains_surface(fitz_text, needle):
                leaks.append(f"fitz get_text: {original!r}")
        for page_no, page in enumerate(doc):
            for original, _needle in needles:
                if page.search_for(original):
                    leaks.append(f"fitz search_for on page {page_no}: {original!r}")
        meta_blob = _user_metadata_blob(doc)
        for original, needle in needles:
            if _contains_surface(meta_blob, needle):
                leaks.append(f"metadata: {original!r}")
    finally:
        doc.close()

    # pdfminer only when fitz found nothing — still required for a safe result.
    if not leaks:
        miner_text = _normalize(_pdfminer_text(pdf_path))
        for original, needle in needles:
            if _contains_surface(miner_text, needle):
                leaks.append(f"pdfminer: {original!r}")

    return VerificationResult(safe=not leaks, leaks=leaks)


def verify_ocr_pages(
    redacted_pdf: str | Path,
    pages: list[int],
    sensitive_texts: list[str],
    *,
    sensitive_by_page: dict[int, list[str]] | None = None,
    kept: dict[int, Counter[str]] | None = None,
    bars: list[RedactionBox] | None = None,
    visible: dict[int, str] | None = None,
    labels: list[tuple[RedactionBox, str | None]] | None = None,
) -> VerificationResult:
    """Re-OCR scanned pages of the redacted output: accepted text must not be
    recognizable anymore. Text-layer extractors cannot see image content, so
    this is the only meaningful check for OCR'd pages.

    With page scopes, only surfaces accepted on that page are required absent.
    With ``kept``, every surface is also checked on every page, and may appear
    only as often as a reviewer knowingly left it there.
    With ``visible``, the text each page should still show, a required surface
    that OCR misread by one letter is caught as well.
    Every selected page still runs the same whole-page OCR quality guard. OCR
    reads black bars as junk letters, which on a mostly redacted page outvote the
    real ones; such a page is read again with its solid ``bars`` painted out.
    Deliberately blunt: ANY recognizable required occurrence on a page fails —
    partial acceptance of a surface on a scanned page is not distinguishable
    after rasterization, and refusing is the safe direction.
    """
    from redactor.ocr.engine import OcrQualityError, ocr_text

    leaks: list[str] = []
    needles = [(t, _normalize(t)) for t in sensitive_texts if _normalize(t)]
    doc = fitz.open(redacted_pdf)
    try:
        if not pages or any(type(p) is not int or not 0 <= p < len(doc) for p in pages):
            return VerificationResult(safe=False, leaks=["Invalid OCR verification page"])
        if sensitive_by_page is not None:
            allowed = {needle for _, needle in needles}
            if (not isinstance(sensitive_by_page, dict)
                    or set(sensitive_by_page) != set(pages)
                    or any(type(p) is not int for p in sensitive_by_page)
                    or any(not isinstance(items, list)
                           or any(not isinstance(t, str) or _normalize(t) not in allowed for t in items)
                           for items in sensitive_by_page.values())):
                return VerificationResult(safe=False, leaks=["Invalid OCR verification text scope"])
        for page_no in pages:
            try:
                raw = ocr_text(doc[page_no])
            except OcrQualityError:
                raw = _ocr_text_without_bars(
                    doc[page_no], [b for b in bars or [] if b.page == page_no],
                    [(b, text) for b, text in labels or [] if text and b.page == page_no])
                if raw is None:
                    raise
            recognized = _normalize(raw)
            page_needles = (needles if sensitive_by_page is None else
                            [(t, _normalize(t)) for t in sensitive_by_page[page_no]])
            for original, needle in page_needles:
                if _contains_surface(recognized, needle):
                    leaks.append(f"re-OCR page {page_no}: {original!r}")
            if kept is not None:
                from redactor.survivors import still_readable

                leaks.extend(f"re-OCR page {page_no}: {original!r}"
                             for original in still_readable(raw, page_no, sensitive_texts, kept))
            if visible is not None:
                from redactor.survivors import misread_survivors

                leaks.extend(f"re-OCR page {page_no}: {original!r}" for original in misread_survivors(
                    raw, visible.get(page_no, ""), [original for original, _ in page_needles]))
    finally:
        doc.close()
    return VerificationResult(safe=not leaks, leaks=list(dict.fromkeys(leaks)))


# MuPDF outlines a filled redaction with its default 1 pt line.
_BAR_OUTLINE = 1.0


def _holds_only_its_label(
    page: fitz.Page, bar: RedactionBox, labels: list[tuple[RedactionBox, str]],
) -> bool:
    area = fitz.Rect(bar.x0, bar.y0, bar.x1, bar.y1)
    expected = [text for box, text in labels if fitz.Rect(box.x0, box.y0, box.x1, box.y1) in area]
    written = "".join(w[4] for w in page.get_text("words") if fitz.Rect(w[:4]).intersects(area))
    return bool(expected) and _normalize(written) == _normalize("".join(expected))


def _ocr_text_without_bars(
    page: fitz.Page, bars: list[RedactionBox], labels: list[tuple[RedactionBox, str]],
) -> str | None:
    """Text of the page with its solid black bars painted out, or None if it has none.

    A bar with anything but black in it stays, so nothing legible is hidden from
    the check. One that holds exactly the label written there becomes black on white. What the first, poor reading made out is returned as well.
    """
    from redactor.config import get_settings
    from redactor.ocr.engine import OcrQualityError, lines_of, ocr_page, ocr_quality_ok, page_ocr_lang

    settings = get_settings()
    scale = settings.ocr_dpi / 72
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, colorspace=fitz.csGRAY)
    image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    painted = image.copy()
    for bar, _ in merge_collinear_boxes([(b, None) for b in bars]):
        x0, y0, x1, y1 = (v * scale for v in fitz.Rect(bar.x0, bar.y0, bar.x1, bar.y1))
        inside = (ceil(x0) + 1, ceil(y0) + 1, floor(x1) - 1, floor(y1) - 1)
        if inside[0] >= inside[2] or inside[1] >= inside[3]:
            continue
        content = image.crop(inside)
        black = content.getextrema()[1] == 0
        if black or _holds_only_its_label(page, bar, labels):
            # The 1 pt outline straddles the box edge, then one blended pixel. A
            # frame left behind still reads as letters.
            edge = _BAR_OUTLINE / 2 * scale + 1
            painted.paste(255, (max(floor(x0 - edge), 0), max(floor(y0 - edge), 0),
                                ceil(x1 + edge), ceil(y1 + edge)))
            if not black:
                painted.paste(ImageChops.invert(content), inside[:2])
    if painted.tobytes() == image.tobytes():
        return None
    buffer = BytesIO()
    painted.save(buffer, format="PNG")
    with fitz.open() as probe:
        copy = probe.new_page(width=page.rect.width, height=page.rect.height)
        copy.insert_image(copy.rect, stream=buffer.getvalue(), keep_proportion=False)
        # Too little text is left to guess the language from again, or to wave
        # through as a small sample: a wrong guess would miss a name in plain sight.
        words = ocr_page(copy, page_ocr_lang(page))
    if not ocr_quality_ok(words, settings.ocr_min_median_confidence):
        raise OcrQualityError(
            f"OCR quality is too low to check page {page.number + 1} after redaction. "
            "Use a clearer scan."
        )
    return lines_of(words) + "\n" + lines_of(ocr_page(page, enforce_quality=False))


def _pdfminer_text(pdf_path: str | Path) -> str:
    from pdfminer.high_level import extract_text_to_fp
    from pdfminer.layout import LAParams

    buf = StringIO()
    with open(pdf_path, "rb") as f:
        extract_text_to_fp(f, buf, laparams=LAParams())
    return buf.getvalue()
