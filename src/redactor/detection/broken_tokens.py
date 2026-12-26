"""An e-mail, link, wallet or key too long for its line: "penhaligon.r@north⏎field.example".

The pieces are put together first, and count only if the whole is valid."""

from __future__ import annotations

import re

from redactor.models import Category

_TLD = r"(?:com|org|net|edu|gov|info|biz|io|me|app|dev|example|test|(?:co|ac|or|go|ne|gov|org|nhs)\.(?:uk|kr|jp)|uk|kr|jp|ru|de|fr|es|it|nl|eu|us|ca|au|cn|vn|рф)"
_EMAIL = re.compile(rf"[A-Za-z0-9][\w.+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.{_TLD}")
_LINK = re.compile(rf"https?://[\w.-]+\.{_TLD}(?:[/?][\w./?=&%#~+-]*)?|www\.[\w.-]+\.{_TLD}/[\w./?=&%#~+-]+")
_WALLET = re.compile(r"bc1[a-z0-9]{39}|bc1[a-z0-9]{59}|0x[0-9a-fA-F]{40}|[13][1-9A-HJ-NP-Za-km-z]{32,33}")
_KEY = re.compile(r"(?:github_pat_|glpat-|sk-|sk_live_|sk_test_|xox[abprs]-|hf_|npm_)[A-Za-z0-9_-]{16,200}|gh[pousr]_[A-Za-z0-9]{36}|(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35}")
_PASSPORT = re.compile(r"[A-Z0-9<]{9}\d[A-Z<]{3}\d{7}[MFX<]\d{7}[A-Z0-9<]{2,16}")
_DASHED = re.compile(r"\d{1,4}(?:-\d{2,4}){2,4}")
_PIECES = 6
_WORDS_BEFORE = frozenset("address addresses to at contact email e-mail mail is or and from via me us on for the sent write reply cc bcc by with".split())
_OUTSIDE = "(<[\"'“‘「『（"
_AFTER = ".,;:!?)>]\"'”’」』）、。"


def _iban(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", value)) and int("".join(str(int(c, 36)) for c in value[4:] + value[:4])) % 97 == 1


def _device(value: str) -> bool:
    if not re.fullmatch(r"\d{15}", value):
        return False
    return sum(sum(divmod(int(c) * (1 + i % 2), 10)) for i, c in enumerate(reversed(value))) % 10 == 0


def _kind(value: str) -> Category | None:
    if _EMAIL.fullmatch(value):
        return Category.EMAIL
    if _LINK.fullmatch(value):
        return Category.URL
    if _WALLET.fullmatch(value):
        return Category.CRYPTO
    if _KEY.fullmatch(value) or _device(value):
        return Category.ID
    if _PASSPORT.fullmatch(value):
        return Category.GOV_ID
    if _iban(value):
        return Category.BANK
    return None


def broken_tokens(text: str) -> list[tuple[int, int, Category]]:
    lines = [(m.start(), m.group()) for m in re.finditer(r"(?m)^[^\n]*", text)]
    found: list[tuple[int, int, Category]] = []
    for i, (offset, line) in enumerate(lines[:-1]):
        head = re.search(r"\S+$", line.rstrip())
        if not head or offset + head.end() < (found[-1][1] if found else 0):
            continue
        lead = re.match(rf"(?:[{re.escape(_OUTSIDE)}]|(?!https?:)[A-Za-z가-힣一-龯]{{1,12}}[:：=])*", head.group())
        glued, start = head.group()[lead.end():], offset + head.start() + lead.end()
        if not glued or not glued.isascii():
            continue
        whole_alone = _kind(glued.rstrip(_AFTER)) is not None
        full = len(line.rstrip()) >= max(len(near.rstrip()) for _, near in lines[max(0, i - 2):i + 3])
        best = None
        for at, following in lines[i + 1:i + 1 + _PIECES]:
            piece = re.match(r"[ \t]*([!-~]+)", following)
            if not piece:
                break
            before, bare = glued, piece.group(1).rstrip(_AFTER)
            glued += piece.group(1)
            value = before + bare
            category = _kind(value)
            if category is Category.URL and not re.search(r"[\d/=_%.-]", bare) and (before[-1] not in "/-_=." or not full):
                category = None
            if category is None and before.endswith("-") and _DASHED.fullmatch(value) and 9 <= sum(c.isdigit() for c in value) <= 12:
                category = Category.PHONE
            if category is Category.ID and len(value) > 40 and not re.search(r"\d|[a-z][A-Z]", bare):
                category = None
            # "write to⏎kearney@example.com": the last piece is an e-mail by itself.
            if category is Category.EMAIL and (head.group().lower() in _WORDS_BEFORE or _EMAIL.fullmatch(bare) and not re.search(r"[\d._-]", before)
                                               and not full):
                category = None
            if category is not None and not (whole_alone and category is not Category.URL):
                best = (start, at + piece.start(1) + len(bare), category)
            if piece.end() < len(following.rstrip()):
                break
        if best:
            found.append(best)
    return found
