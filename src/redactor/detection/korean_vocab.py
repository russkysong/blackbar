"""Is this a Korean word at all? "만족도" is; "산창환" is not, so after "담당자" it is a person.

The word list is the one inside the installed Korean spaCy model. Without the model nothing
counts as unfamiliar, and only names with known surnames are found.
"""

from __future__ import annotations

import importlib.util
import json
import re
from functools import lru_cache
from pathlib import Path

# One syllable that turns a noun into another noun or joins it to the sentence.
_SUFFIXES = frozenset(
    "건분측용별형시후전중등내외상하화성적자인원사료비금액률율권증서표장실팀부과처소일안물체품점님씨란칸함수도법망선량제지구값기록문학론력감심행업계층급직군청국관본판집책방편"
    "은는이가을를의에와만로고며면서게히할한될된")
_PREFIXES = frozenset("각본해당양쌍전총부주재신피미비무불대소타현매")
_VERB_END = re.compile(r".*(?:고요|네요|군요|어요|아요|에요|예요|죠|지만|는데|려고|거나|든지|니까|다고|라고|냐고|세요|습니|합니|됩니)$")


@lru_cache(maxsize=1)
def _words() -> frozenset[str]:
    try:
        from redactor.config import get_settings

        found = importlib.util.find_spec(get_settings().korean_spacy_model)
        path = next(Path(found.origin).parent.rglob("strings.json"))
        strings = json.loads(path.read_text(encoding="utf-8"))
    except (AttributeError, ImportError, OSError, StopIteration, ValueError):
        return frozenset()
    out = set()
    for entry in strings:
        if 2 <= len(entry) <= 9 and re.fullmatch(r"[가-힣+]+", entry):
            out.update((entry.replace("+", ""), entry.split("+")[0]))
    return frozenset(out)


def is_word(text: str) -> bool:
    """Without the word list everything counts as a word, so nothing is taken for a name by mistake."""
    return not _words() or text in _words()


@lru_cache(maxsize=4096)
def unfamiliar(name: str) -> bool:
    """True when `name` is neither a word, a word with an ending, nor two words joined."""
    words = _words()
    if not words or not re.fullmatch(r"[가-힣]{2,4}", name) or name in words or _VERB_END.fullmatch(name):
        return False
    # Names close on ㄱㄴㄹㅁㅂㅅㅇ or, in native ones, ㅊㅌㅍㅎ; "지냈고" and "않은" are verbs.
    if any((ord(c) - 0xAC00) % 28 not in (0, 1, 4, 8, 16, 17, 19, 21, 23, 25, 26, 27) for c in name):
        return False
    if any(name + particle in words for particle in "은는이가을를의"):
        return False
    if len(name) == 2:
        return True
    head, tail = name[:2], name[2:]
    if head in words and (tail in _SUFFIXES or len(tail) == 2 and tail in words):
        return False
    if name[:3] in words and name[3:] in _SUFFIXES:
        return False
    return not (name[0] in _PREFIXES and name[1:] in words)
