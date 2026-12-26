"""A person named in full is the same person by first name alone: "Siobhan rang", "세아가 서명했다"."""

from __future__ import annotations

import re

from redactor.detection.korean_names import _COMPOUND_SURNAMES
from redactor.detection.korean_vocab import is_word
from redactor.detection.precision import looks_distinctive
from redactor.models import Category, Source, TextSpan

_FULL = re.compile(r"(?:(?:Mr|Mrs|Ms|Miss|Dr|Prof)\.?[ ])?([A-ZÀ-Þ][a-zß-ÿ]{2,}(?:-[A-ZÀ-Þa-z][a-zß-ÿ]+)?)(?:[ ](?:[A-ZÀ-Þ]\.?|[A-ZÀ-Þ][a-zß-ÿ]+))?[ ](?:(?:van|von|der|den|de|la|del|da|di)[ ])*[A-ZÀ-Þ][A-Za-zÀ-ÿ'’-]+")
_FULL_KO = re.compile(r"[가-힣]{3,4}")
_AFTER_KO = r"(?=이[ ]|(?:이)?(?:가|는|를|의|와|도|야|랑|에게|한테|하고|에게서|한테서|네)(?![가-힣])|은(?![가-힣])|[ ]?(?:씨|님|군|양)(?![가-힣])|아(?=,|[ ]))"
# Also places, months, firms or everyday words.
_ALSO_SOMETHING_ELSE = frozenset(
    "jordan georgia florence victoria austin sydney chelsea charlotte india kenya paris london dallas houston madison savannah brooklyn chester lincoln carolina virginia vienna adelaide alexandria "
    "israel chad china asia america holland francis lourdes santiago diego jackson washington orlando denver phoenix aurora trinity dakota montana cheyenne sierra april june may august summer autumn winter "
    "christian grant mark bill will hope faith grace joy rose lily daisy iris ivy violet ruby amber crystal pearl jasmine ginger rich frank earnest guy miles art drew chase chance hunter mason carter cooper "
    "taylor parker tyler dean dale glen heath cliff brook reed forest stone sterling page harry major justice royal prince king duke noble mercedes lexus porsche tesla ford lloyd barclay wells marks price "
    "hyun min jun sun young kim lee park choi jung kang cho yoon jang lim han shin seo kwon hwang ahn song hong the this that north south east west new old san santa saint general central national united".split())


def first_names(text: str, spans: list[TextSpan]) -> list[TextSpan]:
    taken = [(s.start, s.end) for s in spans]
    latin, korean = set(), set()
    for s in spans:
        if s.category is not Category.PERSON:
            continue
        surface = s.text.strip()
        full = _FULL.fullmatch(surface)
        if full and full.group(1).lower() not in _ALSO_SOMETHING_ELSE and looks_distinctive(full.group(1)):
            latin.add(full.group(1))
        elif _FULL_KO.fullmatch(surface) and (len(surface) == 4) == (surface[:2] in _COMPOUND_SURNAMES):
            given = surface[-2:]
            if not is_word(given):
                korean.add(given)
    out: list[TextSpan] = []
    # Beside another capitalized word it belongs to a different name ("Morgan Stanley").
    rules = [rf"(?<![\w'’@./-])(?:{'|'.join(re.escape(f) for f in {n, n.upper(), n.lower() if len(n) > 4 else n})})(?![\w@/-]|\.\w|[ ][A-ZÀ-Þ][a-zß-ÿ]|[ ]&)" for n in latin]
    rules += [rf"(?<![가-힣]){n}{_AFTER_KO}" for n in korean]
    for rule in rules:
        for m in re.finditer(rule, text):
            if not any(a < m.end() and m.start() < b for a, b in taken):
                out.append(TextSpan(start=m.start(), end=m.end(), text=m.group(), category=Category.PERSON, confidence=0.7, sources=[Source.PROPAGATION]))
    return out
