"""A name, number or address that runs over the end of a line: "담당 간호사 박서⏎연이", "IBAN GB29 …⏎1331 9268 19"."""

from __future__ import annotations

import re
from typing import Protocol

from redactor.detection.broken_tokens import broken_tokens
from redactor.models import Category, Source, TextSpan

_BREAK = re.compile(r"[ \t\r]*\n[ \t]*(?=\S)")
_SOLID = "가-힣一-龯々ぁ-んァ-ヶー"
_ENDS_A_THOUGHT = re.compile(r"[.!?。！？:：;|\t]$")
_ABBREVIATED = re.compile(r"(?<![A-Za-zА-Яа-яЁё])(?:[А-Яа-яЁё]{1,4}|[A-Z]|No|no|St|Dr|Mr|Mrs|Ms|Prof|Rd|Ave|Apt|Tel|Ste|str|Nr|n)\.$")
_STARTS_AN_ITEM = re.compile(r"(?:[-•*·▪■□●○◦]|\(?\d{1,2}[.)][ ]|제\d+조|第\d+条|[^\n:：]{1,14}[:：])")
# Language models cost seconds and read whole sentences anyway; "glued" runs one inside.
_MODELS = frozenset({"ner", "korean_ner", "gliner", "glued"})
_KINDS = frozenset({Category.PERSON, Category.PHONE, Category.EMAIL, Category.ADDRESS, Category.ID, Category.GOV_ID, Category.BANK, Category.CREDIT_CARD})


class _Detector(Protocol):
    def detect(self, text: str) -> list[TextSpan]: ...


def _joined(text: str, *, solid: bool) -> tuple[str, list[int], list[int]]:
    """The text with wrapped lines joined, the original position of every character, and the joins."""
    out: list[str] = []
    origin: list[int] = []
    joins: list[int] = []
    at = 0
    lines = text.split("\n")
    lengths = [len(line.strip()) for line in lines]
    number = 0
    seen = 0
    for m in _BREAK.finditer(text):
        number += text.count("\n", seen, m.end())
        seen = m.end()
        line = number - 1
        before = lines[line].strip()
        after = text[m.end():m.end() + 60].split("\n")[0]
        width = max(lengths[max(0, line - 3):line + 3])
        if (" " not in before and not re.search(rf"[{_SOLID}]{{4}}", before) or lengths[line] < 0.7 * width
                or _ENDS_A_THOUGHT.search(before) and not _ABBREVIATED.search(before) or _STARTS_AN_ITEM.match(after)):
            continue
        first, second = before[-1], after[0]
        cut = m.start()
        if first == "-" and len(before) > 1 and before[-2].isalpha() and second.islower():
            cut -= 1
            glue = ""
        elif first in "-@_/" or second in "@_-" or solid and re.fullmatch(rf"[{_SOLID}]{{2}}|\d\d", first + second):
            glue = ""
        else:
            glue = " "
        out.append(text[at:cut])
        origin.extend(range(at, cut))
        joins.append(len(origin))
        if glue:
            out.append(glue)
            origin.append(cut)
        at = m.end()
    out.append(text[at:])
    origin.extend(range(at, len(text)))
    return "".join(out), origin, joins


def across_line_breaks(text: str, detectors: list[_Detector], spans: list[TextSpan]) -> list[TextSpan]:
    # A page ends like a line does.
    pages, text = text, text.replace("\n\f", " \n").replace("\f", "\n")
    if "\n" not in text:
        return []
    found: dict[tuple[int, int], TextSpan] = {}
    for solid in (True, False) if re.search(rf"[{_SOLID}]|\d[ \t\r]*\n[ \t]*\d", text) else (True,):
        flat, origin, joins = _joined(text, solid=solid)
        if not joins:
            continue
        for detector in detectors:
            if getattr(detector, "name", None) in _MODELS:
                continue
            # One that begins right after a join had its label on the line before ("口座 普通⏎1342486").
            for s in detector.detect(flat):
                if s.category not in _KINDS or not any(s.start <= j + 1 and j < s.end for j in joins):
                    continue
                if s.category is Category.PERSON and re.search("[가-힣]", s.text) and len(s.text) > 9:
                    continue
                start, end = origin[s.start], origin[s.end - 1] + 1
                touched = [o for o in spans if o.start < end and start < o.end]
                # A find that cuts through another, or swallows two, joined what belongs apart.
                if (len(touched) > 1 and (s.category is Category.PERSON or any(o.category in (Category.PERSON, Category.DATE) for o in touched))) or any(o.start < start or o.end > end for o in touched):
                    continue
                rest = re.fullmatch(r"\s*\n\s*(\S+(?:[ ]\S+)+)", text[touched[0].end:end]) if touched and s.category is Category.PERSON else None
                if rest and touched[0].start == start and " " in touched[0].text:
                    # Two people in full, one on each line.
                    start = end - len(rest.group(1))
                found[start, end] = TextSpan(start=start, end=end, text=text[start:end], category=s.category, confidence=min(s.confidence, 0.8), sources=[Source.STRUCTURE])
    for start, end, category in broken_tokens(text):
        found[start, end] = TextSpan(start=start, end=end, text=text[start:end], category=category, confidence=0.8, sources=[Source.STRUCTURE])
    kept: list[TextSpan] = []
    for s in sorted(found.values(), key=lambda s: (s.start - s.end, s.start)):
        if not any(k.start < s.end and s.start < k.end for k in kept):
            kept.append(s)
    # Each page is covered by itself.
    kept = [TextSpan(start=s.start + m.start(), end=s.start + m.end(), text=m.group(), category=s.category, confidence=s.confidence, sources=s.sources)
            for s in kept for m in re.finditer(r"[^\f\s](?:[^\f]*[^\f\s])?", pages[s.start:s.end])] if "\f" in pages else kept
    # The same name or number where it does fit on its line.
    for s in list(kept):
        whole = {re.sub(r"[ \t\r]*\n[ \t]*", glue, s.text) for glue in ("", " ")}
        for value in whole:
            if len(value) < 3 or s.category is Category.PERSON and re.fullmatch(rf"[{_SOLID}]+", value) is None and " " not in value:
                continue
            for m in re.finditer(rf"(?<![\w]){re.escape(value)}(?![A-Za-zА-Яа-яЁё0-9])", text):
                if not any(o.start < m.end() and m.start() < o.end for o in spans + kept):
                    kept.append(TextSpan(start=m.start(), end=m.end(), text=value, category=s.category, confidence=0.7, sources=[Source.PROPAGATION]))
    return kept
