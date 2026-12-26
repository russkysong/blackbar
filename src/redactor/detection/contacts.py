"""Phones, e-mails and profile links as people really write them: "0044 20 7946 0958", "kearney @ example.com", "hong123골뱅이naver.com"."""

from __future__ import annotations

import re

from redactor.models import Category, Source, TextSpan

_TOP = r"(?:com|org|net|edu|gov|info|io|co|me|uk|kr|jp|ru|de|fr|es|it|nl|eu|us|ca|au|in|biz|рф|ру|ком)"
_HOST = r"[A-Za-z0-9-]{2,30}"
_CALL = r"(?i:call|ring|phone|tel|telephone|mobile|cell|fax|direct|text|dial|reach|office|home|work|contact|whatsapp)"
_RULES: tuple[tuple[re.Pattern[str], Category], ...] = (
    (re.compile(r"(?<![\d.,/-])(00(?:1|7|2[07]|3\d|4\d|5[1-8]|6[0-6]|8[1246]|9[0-58])[ .-]?\(?\d{1,4}\)?(?:[ .-]?\d{2,4}){2,4})(?![\d-]|\.\d)"), Category.PHONE),
    (re.compile(r"(?<![\d.,/-])(82[ .-]?\(?0?\)?10[ .-]?\d{4}[ .-]?\d{4})(?![\d-])"), Category.PHONE),
    (re.compile(r"(?<![\d.,/-])(8[ -]?\(9\d\d\)[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}|8[ -]9\d\d[ -]\d{3}[ -]\d{2}[ -]?\d{2})(?![\d-])"), Category.PHONE),
    (re.compile(r"(?<![\w.,/-])([oO]7\d{3}[ ]?\d{3}[ ]?\d{3}|07[1-9]\d{8}|0(?:70|80|90)\d{8})(?![\w-]|\.\d)"), Category.PHONE),
    (re.compile(r"((?:공일공|영일영)[ -]?\d{3,4}[ -]?\d{4})(?!\d)"), Category.PHONE),
    (re.compile(rf"(?<![A-Za-z]){_CALL}(?:[ ](?:me|us|him|her|them|on|at|line|number|no\.?|is))*[ ]?[:.]?[ ]?(\d{{3}}-\d{{4}})(?![\d-])"), Category.PHONE),
    # An extension belongs to the number before it.
    (re.compile(r"(?<=[ .-]\d{4})[ ,;]{1,2}((?:(?i:ext|extension|x|доб)\.?|내선|内線)[ :]?\d{2,5})(?!\d)"), Category.PHONE),
    (re.compile(rf"(?<![\w.@-])([A-Za-z0-9][\w.+-]{{1,40}}[ ]@[ ]?{_HOST}(?:\.{_HOST}){{0,2}}\.{_TOP}|[A-Za-z0-9][\w.+-]{{1,40}}@[ ]{_HOST}(?:\.{_HOST}){{0,2}}\.{_TOP})(?![\w-])"), Category.EMAIL),
    (re.compile(rf"(?<![\w.@-])([A-Za-z0-9][\w.+-]{{1,40}}[ ]?(?:골뱅이|собака|アットマーク|アット|\(собака\)|\(골뱅이\))[ ]?{_HOST}(?:[ ]?(?:\.|dot|점|точка|ドット)[ ]?{_HOST}){{0,2}}[ ]?(?:\.|dot|점|точка|ドット)[ ]?{_TOP})(?![\w-])"), Category.EMAIL),
    (re.compile(rf"(?<![\w.@-])(?!(?i:look|see|visit|find|available|read|us|me|it|is|are|was|online|more|page|site|live|here|hosted|blog|start|and|or)[ ])([A-Za-z0-9][\w.+-]{{1,40}}(?:[ ](?i:dot)[ ][A-Za-z0-9]{{1,30}}){{0,3}}[ ](?i:at)[ ]{_HOST}(?:[ ](?i:dot)[ ]{_HOST}){{0,2}}[ ](?i:dot)[ ]{_TOP})(?![\w-])"), Category.EMAIL),
    (re.compile(r"(?i:linkedin\.com/in/|(?<![a-z])t\.me/|telegram\.me/|open\.kakao\.com/[os]/|pf\.kakao\.com/|wa\.me/|line\.me/ti/p/|venmo\.com/(?:u/)?|cash\.app/|onlyfans\.com/|reddit\.com/u(?:ser)?/|ok\.ru/profile/|(?<![a-z.])(?:m\.)?vk\.com/(?!wall|club|public|app|video|music|feed|share|dev|topic|album|photo|event|market|about|login)|"
                r"snapchat\.com/add/)([~@$]?[A-Za-z0-9_](?:[A-Za-z0-9_.%-]{1,60}[A-Za-z0-9_])?)"), Category.ID),
)
_CYRILLIC = re.compile(r"[а-яё]{3}")
_RUSSIAN_SOLID = re.compile(r"(?<![\d.,-])(89\d{9})(?![\d-])")


class ContactDetector:
    name = "contacts"

    def detect(self, text: str) -> list[TextSpan]:
        found = [(*m.span(1), category) for rule, category in _RULES for m in rule.finditer(text)]
        if _CYRILLIC.search(text):
            found += [(*m.span(1), Category.PHONE) for m in _RUSSIAN_SOLID.finditer(text)]
        return [TextSpan(start=a, end=b, text=text[a:b], category=c, confidence=0.88, sources=[Source.STRUCTURE]) for a, b, c in sorted(set(found), key=lambda f: f[:2])]
