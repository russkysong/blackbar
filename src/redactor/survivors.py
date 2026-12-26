"""Find accepted text that would stay readable without anyone having reviewed it.

Detection can miss one occurrence of a name it caught elsewhere, for example when
OCR glues it to the next word. Checking only the accepted occurrences then
reports a clean export that still shows the name.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections import Counter
from dataclasses import dataclass, field

from redactor.detection.broken import find_every_form, letters_of
from redactor.models import Category, Proposal, ProposalStatus, RedactionBox, Source
from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import locate


@dataclass
class Survey:
    # New open proposals, one per occurrence nobody has seen.
    missed: list[Proposal] = field(default_factory=list)
    # page -> accepted text -> occurrences a reviewer saw and did not accept.
    kept: dict[int, Counter[str]] = field(default_factory=dict)
    # page read by OCR -> its text without anything accepted: what should still show.
    visible: dict[int, str] = field(default_factory=dict)
    # (page, accepted text) on OCR pages where no accepted box lies over the text.
    moved: list[tuple[int, str]] = field(default_factory=list)
    # The text that was reviewed, and the ranges of it that must be gone.
    text: str = ""
    removed: list[tuple[int, int]] = field(default_factory=list)


def readable_occurrences(text: str, surface: str) -> list[tuple[int, int]]:
    """Occurrences of an accepted surface that a reader would take for it."""
    if sum(ch.isalnum() for ch in surface) < 2:
        return []
    hits = find_every_form(text, surface)
    if surface.isalpha() and not surface.islower():
        # The matcher ignores case: a person called "Will" is not every "will".
        hits = [(s, e) for s, e in hits if not text[s:e].islower()]
    return hits


def survey(doc: PdfDocument, proposals: list[Proposal], wiped: set[int]) -> Survey:
    """Compare every occurrence of accepted text with what the reviewer decided."""
    accepted = [p for p in proposals if p.status is ProposalStatus.ACCEPTED]
    burned = [box for p in accepted for box in p.boxes]
    accepted_spans = [p.span for p in accepted if p.span is not None]
    open_spans = [p.span for p in proposals
                  if p.span is not None and p.status is not ProposalStatus.ACCEPTED]
    result = Survey(visible=_visible_text(doc, accepted_spans, burned), text=doc.text,
                    removed=[(s.start, s.end) for s in accepted_spans])
    for span in accepted_spans:
        # Without the same text at the same place, its position is not known.
        if doc.text[span.start:span.end] == span.text:
            result.moved.extend(
                (box.page, span.text) for box in locate(doc, span.start, span.end)
                if box.page in doc.ocr_pages and box.page not in wiped
                and not _mostly_covered(box, burned))
    claimed: list[tuple[int, int]] = []
    surfaces: dict[str, Proposal] = {}
    for p in accepted:
        if p.span is not None:
            surfaces.setdefault(p.span.text, p)
    # Longest first, so a full name is proposed whole rather than as its first name.
    for surface in sorted(surfaces, key=len, reverse=True):
        for start, end in readable_occurrences(doc.text, surface):
            boxes = [b for b in locate(doc, start, end) if b.page not in wiped]
            if not boxes or all(_mostly_covered(b, burned) for b in boxes):
                continue
            if any(s.start < end and start < s.end for s in accepted_spans):
                # Accepted but not covered, so its box was moved: verification refuses it.
                continue
            if any(s.start < end and start < s.end for s in open_spans):
                for page in {b.page for b in boxes}:
                    result.kept.setdefault(page, Counter())[surface] += 1
                continue
            if any(s < end and start < e for s, e in claimed):
                continue
            claimed.append((start, end))
            source = surfaces[surface].span
            sources = [Source.PROPAGATION]
            if any(b.page in doc.ocr_pages for b in boxes):
                sources.append(Source.OCR)
            result.missed.append(
                Proposal(
                    id=uuid.uuid4().hex[:10],
                    span=copy_of(source, start, end, doc.text[start:end], sources),
                    boxes=boxes,
                )
            )
    if doc.ocr_pages:
        for surface in sorted(surfaces, key=len, reverse=True):
            source = surfaces[surface].span
            for start, end in misread_copies(doc.text, surface, person=source.category is Category.PERSON):
                boxes = [b for b in locate(doc, start, end) if b.page not in wiped]
                if (not boxes or any(b.page not in doc.ocr_pages for b in boxes)
                        or all(_mostly_covered(b, burned) for b in boxes)
                        or any(s.start < end and start < s.end for s in accepted_spans + open_spans)
                        or any(s < end and start < e for s, e in claimed)):
                    continue
                claimed.append((start, end))
                boxes = _whole_lines(boxes)
                result.missed.append(Proposal(
                    id=uuid.uuid4().hex[:10],
                    span=copy_of(source, start, end, doc.text[start:end], [Source.PROPAGATION, Source.OCR]),
                    boxes=boxes,
                ))
    return result


def _whole_lines(boxes: list[RedactionBox]) -> list[RedactionBox]:
    """One box per line, a little wider: where a misread word ends is a guess too."""
    lines: list[RedactionBox] = []
    for box in sorted(boxes, key=lambda b: (b.page, b.y0)):
        last = lines[-1] if lines else None
        if last and last.page == box.page and box.y0 < (last.y0 + last.y1) / 2:
            lines[-1] = RedactionBox(page=box.page, x0=min(last.x0, box.x0), y0=min(last.y0, box.y0),
                                     x1=max(last.x1, box.x1), y1=max(last.y1, box.y1))
        else:
            lines.append(box)
    return [b.model_copy(update={"x0": max(b.x0 - 2, 0), "x1": b.x1 + 2}) for b in lines]


def _no_word(token: str) -> bool:
    if len(token) == 1 and "\u3131" <= token <= "\u3163":  # a lone jamo
        return True
    return any(c.isdigit() for c in token) and (
        any(c in "\\|<>{}[]" for c in token) or re.fullmatch(r"\d{5,}\W*", token) is not None)


def near_copies(text: str, surface: str) -> list[tuple[int, int]]:
    """Where ``surface`` shows in OCR text, allowing one misread letter."""
    wanted, _ = _letters(surface)
    letters: list[str] = []
    starts: set[int] = set()
    at_text: list[int] = []
    inside = False
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFC", ch).casefold():
            if c.isalnum():
                if not inside or _is_cjk(c):
                    starts.add(len(letters))
                letters.append(c)
                at_text.append(i)
            inside = c.isalnum()
    joined = "".join(letters)
    found = []
    at = 0
    while wanted and at < len(joined):
        size = _match_within_one_letter(joined, at, wanted) if at in starts else 0
        # "5. Leopold Vance": the list number is not a misread first letter.
        if size > len(wanted) and joined.startswith(wanted, at + 1) and at + 1 in starts:
            size = 0
        if size:
            found.append((at_text[at], at_text[at + size - 1] + 1))
        at += size or 1
    return found


def misread_copies(text: str, surface: str, *, person: bool) -> list[tuple[int, int]]:
    """Places in scanned text that are probably ``surface``, read slightly wrong.

    Only for texts long enough that one wrong letter still leaves no doubt. Of a
    name in two or three words, one long word read right is enough when the word
    beside it came out as no word at all: "Leopold \\82006(".
    """
    wanted, _ = _letters(surface)
    found = []
    if len(wanted) >= (5 if any(map(_is_cjk, wanted)) else 8):
        found = near_copies(text, surface)
    parts = surface.split()
    if person and 2 <= len(parts) <= 3 and all(p.isalpha() and not any(map(_is_cjk, p)) for p in parts):
        for first, second in zip(parts, parts[1:]):
            if len(first) >= 5:
                for m in re.finditer(rf"(?<!\w){re.escape(first)}[ \t]+(\S+)(?:[ \t]+(\S+))?", text, re.IGNORECASE):
                    if _no_word(m.group(1)):
                        more = m.group(2) and _no_word(m.group(2))
                        found.append((m.start(), m.end(2) if more else m.end(1)))
            if len(second) >= 5:
                for m in re.finditer(rf"(\S+)[ \t]+{re.escape(second)}(?![^\W\d_])", text, re.IGNORECASE):
                    if _no_word(m.group(1)):
                        found.append(m.span())
    # A name part inside a whole match says nothing new.
    return [f for i, f in enumerate(found)
            if not any(f[0] < e and s < f[1] for s, e in found[:i])]


def copy_of(span, start: int, end: int, text: str, sources: list[Source]):
    """The same entity at another place; a broken spelling keeps its label."""
    update = {"start": start, "end": end, "text": text, "sources": sources}
    if text != span.text and span.entity_key is None:
        update["entity_key"] = span.text
    return span.model_copy(update=update)


def extra_copies(source: str, removed: list[tuple[int, int]], output: str, surfaces) -> list[str]:
    """Accepted texts the output shows more often than the source without them.

    Counts letters and digits only, with no idea of words, lines or spacing, so it
    does not share a blind spot with the search that decided what to remove.
    """
    pieces = []
    at = 0
    for start, end in sorted(removed):
        pieces.append(letters_of(source[at:start])[0])
        at = max(at, end)
    pieces.append(letters_of(source[at:])[0])
    shown, _ = letters_of(output)
    extra = []
    for surface in dict.fromkeys(surfaces):
        wanted, _ = letters_of(surface)
        if len(wanted) >= (3 if any(map(_is_cjk, wanted)) else 5):
            if shown.count(wanted) > sum(piece.count(wanted) for piece in pieces):
                extra.append(surface)
    return extra


def _visible_text(doc: PdfDocument, accepted, burned: list[RedactionBox]) -> dict[int, str]:
    chars = list(doc.text)
    for span in accepted:
        chars[span.start:span.end] = " " * (span.end - span.start)
    pages: dict[int, list[str]] = {}
    for word in doc.words:
        if word.page in doc.ocr_pages:
            x0, y0, x1, y1 = word.rect
            box = RedactionBox(page=word.page, x0=x0, y0=y0, x1=x1, y1=y1)
            if not _mostly_covered(box, burned):
                pages.setdefault(word.page, []).append("".join(chars[word.start:word.end]))
    return {page: " ".join(words) for page, words in pages.items()}


def _mostly_covered(box: RedactionBox, burned: list[RedactionBox]) -> bool:
    """A hand-drawn box over the text counts as a decision to remove it."""
    area = (box.x1 - box.x0) * (box.y1 - box.y0)
    covered = 0.0
    for other in burned:
        if other.page == box.page:
            width = min(box.x1, other.x1) - max(box.x0, other.x0)
            height = min(box.y1, other.y1) - max(box.y0, other.y0)
            if width > 0 and height > 0:
                covered += width * height
    return area <= 0 or covered >= 0.9 * area


def still_readable(
    recognized: str, page_no: int, surfaces: list[str], kept: dict[int, Counter[str]]
) -> list[str]:
    """Accepted texts a re-read page shows more often than the reviewer kept."""
    allowed = kept.get(page_no, Counter())
    return [s for s in surfaces if len(readable_occurrences(recognized, s)) > allowed[s]]


def _is_cjk(ch: str) -> bool:
    return "\u3040" <= ch <= "\u9fff" or "\uac00" <= ch <= "\ud7a3"


def _letters(text: str) -> tuple[str, set[int]]:
    """Letters and digits only, and where a name could begin among them.

    OCR splits and joins Korean words freely, so any syllable can begin one.
    """
    letters: list[str] = []
    starts: set[int] = set()
    inside = False
    for ch in unicodedata.normalize("NFC", text).casefold():
        if ch.isalnum():
            if not inside or _is_cjk(ch):
                starts.add(len(letters))
            letters.append(ch)
        inside = ch.isalnum()
    return "".join(letters), starts


def _match_within_one_letter(text: str, at: int, wanted: str) -> int:
    """How many letters from ``at`` read as ``wanted``, give or take one; 0 if none."""
    size = len(wanted)
    same = 0
    while same < size and at + same < len(text) and text[at + same] == wanted[same]:
        same += 1
    if same == size:
        return size
    if at + size <= len(text) and text[at + same + 1:at + size] == wanted[same + 1:]:
        return size
    if text[at + same:at + size - 1] == wanted[same + 1:]:
        return size - 1
    if text[at + same + 1:at + size + 1] == wanted[same:]:
        return size + 1
    return 0


def lookalikes(text: str, surface: str) -> list[str]:
    """Places where ``surface`` shows in OCR text, allowing one misread letter."""
    wanted, _ = _letters(surface)
    if len(wanted) < (3 if any(map(_is_cjk, wanted)) else 4):
        return []
    letters, starts = _letters(text)
    found = []
    at = 0
    while at < len(letters):
        size = _match_within_one_letter(letters, at, wanted) if at in starts else 0
        if size:
            found.append(letters[at:at + size])
        at += size or 1
    return found


def misread_survivors(recognized: str, visible: str, surfaces: list[str]) -> list[str]:
    """Accepted texts that show on a re-read page with one letter misread.

    A similar name the reviewer left in place is no leak, so only more
    look-alikes than the page should still show count.
    """
    return [s for s in surfaces if len(lookalikes(recognized, s)) > len(lookalikes(visible, s))]


def found_on_page(words, surfaces: list[str], decided: list[RedactionBox], page_no: int) -> list[Proposal]:
    """Boxes over accepted text a re-read page still shows, where no box lies yet."""
    from redactor.ocr.engine import lines_of

    text = lines_of(words)
    ranges = []
    at = 0
    for word in words:
        at = text.index(word.text, at)
        ranges.append((at, at + len(word.text), word))
        at += len(word.text)
    boxes: list[RedactionBox] = []
    for surface in sorted(surfaces, key=len, reverse=True):
        wanted, _ = _letters(surface)
        spots = readable_occurrences(text, surface)
        if len(wanted) >= (3 if any(map(_is_cjk, wanted)) else 4):
            spots += near_copies(text, surface)
        for start, end in spots:
            lines: dict[tuple[int, int], list] = {}
            for a, b, word in ranges:
                if a < end and start < b:
                    lines.setdefault((word.block, word.line), []).append(word.redact_rect)
            for rects in lines.values():
                box = RedactionBox(page=page_no, x0=min(r[0] for r in rects), y0=min(r[1] for r in rects),
                                   x1=max(r[2] for r in rects), y1=max(r[3] for r in rects))
                if not _mostly_covered(box, decided + boxes):
                    boxes.append(box)
    return [Proposal(id=uuid.uuid4().hex[:10], span=None, boxes=[box]) for box in boxes]
