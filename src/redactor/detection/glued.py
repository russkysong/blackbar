"""Latin and numeric values with a Korean or Japanese particle written onto them.

"X40718265를", "Marguerite Ashdown이고" and "4444로" have no word boundary after
the value, so the English layers pass over them. They read the text once more with
the touching syllable shown as punctuation; only values that touch one are kept.
"""

from __future__ import annotations

import re

from redactor.models import Category, TextSpan

_CJK = "\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3"
_TOUCHING = re.compile(rf"(?<=[A-Za-z0-9])[{_CJK}]|[{_CJK}](?=[A-Za-z0-9])")


class GluedValueDetector:
    name = "glued"

    def __init__(self, detectors):
        self.detectors = detectors

    def detect(self, text: str) -> list[TextSpan]:
        touching = {m.start() for m in _TOUCHING.finditer(text)}
        if not touching:
            return []
        parted = _TOUCHING.sub(";", text)
        out = []
        for detector in self.detectors:
            for s in detector.detect(parted):
                if not (s.start - 1 in touching or s.end in touching):
                    continue
                if any(i in touching for i in range(s.start, s.end)):
                    continue
                # A lone capitalised word before a particle is usually a defined term.
                if s.category in (Category.PERSON, Category.ORG) and len(s.text.split()) < 2:
                    continue
                out.append(s)
        return out
