"""Writing the detectors do not search, so that an empty result is not taken for a clean one."""

from __future__ import annotations

import re

# Letters of modern Chinese that Japanese text and Korean hanja do not use.
_CHINESE_ONLY = frozenset(
    "您你们們这這吗嗎呢吧说为应东车证码话联业则须对从动务产发时书让过还没沒給给谁誰哪请签约见长门问间关开电传员议资责赔偿条项规则计账户银钱费买卖卖张刘陈杨赵黄吴郑"
    "办样么麼单报执护观视觉认识该详细经济结终统续继维织级纪练组线纸红药医疗场块坚坏报护担择损换据挂执两严临举义习乡乱争亏产亲亿仅仓仪们价众优会伟传伤伦伪体佣侠侣侦侧侨")
_HAN = re.compile(r"[\u4e00-\u9fff]")
_KANA_OR_HANGUL = re.compile(r"[\u3040-\u30ff\uac00-\ud7a3]")
_SCRIPTS = (
    ("Arabic", r"[\u0620-\u064a\u066e-\u06d3]"), ("Hebrew", r"[\u05d0-\u05ea]"), ("Thai", r"[\u0e01-\u0e2e]"),
    ("Greek", r"[\u0386-\u03ce]"), ("Hindi", r"[\u0904-\u0939]"), ("Bengali", r"[\u0985-\u09b9]"), ("Tamil", r"[\u0b85-\u0bb9]"),
    ("Georgian", r"[\u10d0-\u10fa]"), ("Armenian", r"[\u0531-\u0587]"), ("Khmer", r"[\u1780-\u17a2]"), ("Burmese", r"[\u1000-\u1021]"), ("Lao", r"[\u0e81-\u0eae]"),
)
_SCRIPT_RES = tuple((name, re.compile(letters)) for name, letters in _SCRIPTS)
# A stray symbol or a single quoted word is not a text in that language.
_ENOUGH = 15


def unsearched_languages(text: str) -> list[str]:
    found = [name for name, letters in _SCRIPT_RES if len(letters.findall(text)) >= _ENOUGH]
    chinese = [line for line in text.splitlines() if _HAN.search(line) and not _KANA_OR_HANGUL.search(line)]
    if sum(len(_HAN.findall(line)) for line in chinese) >= _ENOUGH:
        if len({c for line in chinese for c in line} & _CHINESE_ONLY) >= 3:
            found.insert(0, "Chinese")
    return found


def unsearched_note(text: str) -> str | None:
    languages = unsearched_languages(text)
    if not languages:
        return None
    names = languages[0] if len(languages) == 1 else ", ".join(languages[:-1]) + " and " + languages[-1]
    return (f"This file has {names} text, which is not searched. Names, addresses and phone numbers in it stay visible "
            "unless you mark them yourself.")
