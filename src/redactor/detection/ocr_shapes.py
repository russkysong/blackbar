"""Labelled numbers and amounts that a scan reader got slightly wrong.

"카드 자동이체는 5555-5655-5565-4444" fails its checksum because one digit was
misread, and "₩" comes out as a backslash. On typed text such things are mistakes
or something else; on a scan the label beside them says what they are. Used for
text read from scans and pictures only.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from redactor.models import Category, Source, TextSpan

_RULES: list[tuple[re.Pattern[str], Category]] = [
    (re.compile(r"(?<![\w\\])(\\\s?\d{1,6}(?:[,.]\d{3})+)(?![\d,])"), Category.AMOUNT),
    (re.compile(r"(?<![\d,.])(\d{1,6}(?:[,.]\d{3})+[ \t]?[원円])"), Category.AMOUNT),
    (re.compile(r"(?:카드|(?i:card))[^\n\d]{0,16}(\d{4,5}(?:[ -]\d{3,5}){3})(?!\d)"), Category.CREDIT_CARD),
    (re.compile(r"(?:주민등록|외국인등록|사업자등록|법인등록|여권|운전면허)[ \t]?번호[ \t]?[는은:：]?[ \t]*"
                r"([^\s가-힣,()]*\d[^\s가-힣,()]{4,}\d)"), Category.GOV_ID),
    (re.compile(r"(?i:passport)[ \t]+(?i:no\.?|number)[ \t]*:?[ \t]*([A-Z]?\d{6,10})(?!\d)"), Category.GOV_ID),
    (re.compile(r"\bIBAN[ \t:]+([A-Z0-9]{4}(?:[ \n][A-Z0-9]{4}){3,7}(?:[ \n]\d{1,3})?)(?![A-Z0-9])"), Category.BANK),
    (re.compile(r"(?<![\d-])(0\d{1,2}-\d{3,6}-\d{4})(?![\d-])"), Category.PHONE),
    (re.compile(r"(?<!\d)(\+[ \t]?82[ \t-]?\d{1,2}-\d{3,4}-\d{4})(?!\d)"), Category.PHONE),
    (re.compile(r"(?<![A-Za-z-])([A-Z]{2,5}-[ \t]?\d{4}-\d{4,8})(?![\d-])"), Category.ID),
    (re.compile(r"ナン[ \t]?[バパハ][ \t]?[ーー-][ \t]?(\d{12})(?!\d)"), Category.GOV_ID),
    # A particle read as "7}" or "2]" straight after a firm's legal form.
    (re.compile(r"(?<![A-Za-z])((?:[A-Z][A-Za-z'-]+[ \t]+(?:&[ \t]+)?){1,4}(?:LLP|LLC|Inc|Ltd|GmbH))\d?[}\]|=]"), Category.ORG),
]


def recover_scan_shapes(text: str, in_scope: Callable[[int, int], bool]) -> list[TextSpan]:
    out = []
    for pattern, category in _RULES:
        for m in pattern.finditer(text):
            start, end = m.span(1)
            if in_scope(start, end):
                out.append(TextSpan(start=start, end=end, text=text[start:end], category=category,
                                    confidence=0.7, sources=[Source.REGEX]))
    return out
