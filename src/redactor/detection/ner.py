"""Layer B: spaCy NER over the canonical document string.

Provides the recall floor for free-text person and organization names that
the regex layer's shape/cue heuristics miss. GPE/LOC entities are
deliberately ignored: street addresses are covered by the regex layer, and
bare city/state mentions ("Delaware corporation", "laws of Oregon") are
boilerplate that would crater precision.

Contract text is hostile NER territory — capitalized defined terms ("Tenant",
"Confidential Information", "the Settlement Amount") look exactly like names
to the model — so candidates pass through a stopword/shape filter before
becoming spans.
"""

from __future__ import annotations

import re
from functools import lru_cache

from redactor.detection.patterns import _NAME_STOPWORDS, _trim
from redactor.detection.precision import looks_distinctive
from redactor.models import Category, Source, TextSpan

_LABEL_MAP = {
    "PERSON": Category.PERSON,
    "ORG": Category.ORG,
}

# Capitalized words legal drafting puts in front of entities.
_LEADING_DETERMINERS = ("the", "this", "a", "an", "said", "such")
_INSTITUTION_SUFFIX_RE = re.compile(
    r"\b(?:Institute|University|College|School|Foundation|Association|Center|Centre|Academy)$",
    re.IGNORECASE,
)


def _normalize_token(token: str) -> str:
    return token.lower().strip(".,'\"()").removesuffix("'s").removesuffix("’s")


_NAME_CONNECTORS = frozenset(
    {"of", "de", "van", "der", "und", "da", "di", "la", "del", "los", "y", "and"}
)


def _person_span_is_noise(span_text: str) -> bool:
    """Drawing labels and broken OCR are not people.

    "WBS" has no vowel. "Tyr ly Ay" has a lowercase token that is not a
    name connector ("de", "van").
    """
    tokens = [
        token.strip(".,'")
        for token in span_text.replace("\n", " ").split()
        if token.strip(".,'")
    ]
    # "Tel +82-2-2145-2114": a name holds no digits; the number is a phone.
    if any(char.isdigit() for char in span_text):
        return True
    # "WACC", "EBITDA": a lone all-caps acronym is a term, not a person.
    if re.fullmatch(r"[A-Z]{2,6}", span_text.strip()):
        return True
    # "Gangnam-gu", "Seocho-dong": romanized Korean districts and roads.
    if re.search(r"-(?:gu|dong|ro|gil|si|do|gun|eup|myeon|ri)\b", span_text):
        return True
    for token in tokens:
        letters = [char for char in token if char.isalpha()]
        if len(letters) >= 3 and not any(char.lower() in "aeiouy" for char in letters):
            return True
        if token.islower() and token.lower() not in _NAME_CONNECTORS:
            return True
    return False


def _expand_allcaps_neighbors(text: str, start: int, end: int) -> tuple[int, int]:
    """Pull adjacent same-line ALL-CAPS tokens into a PERSON span.

    spaCy often drops a leading given name that is also an English adjective
    ("YOUNG MARGARET ELLISON" -> "MARGARET ELLISON"). Those tokens fail
    looks_distinctive, so the walk is line-bounded ALL-CAPS, not the
    dictionary test. Newlines stop the walk so a following heading is not
    swallowed.
    """
    i = start
    extra = 0
    while extra < 3:
        j = i
        while j > 0 and text[j - 1] in " \t":
            j -= 1
        if j == i:
            break
        k = j
        while k > 0 and text[k - 1].isascii() and text[k - 1].isalpha() and text[k - 1].isupper():
            k -= 1
        tok = text[k:j]
        if len(tok) >= 2 and tok.isupper():
            i = k
            extra += 1
            continue
        break
    start = i
    i = end
    n = len(text)
    extra = 0
    while extra < 3:
        j = i
        while j < n and text[j] in " \t":
            j += 1
        if j == i:
            break
        k = j
        while k < n and text[k].isascii() and text[k].isalpha() and text[k].isupper():
            k += 1
        tok = text[j:k]
        if len(tok) >= 2 and tok.isupper():
            i = k
            extra += 1
            continue
        break
    return start, i



# spaCy slows on multi-hundred-KB contracts; chunk with overlap like GLiNER.
_CHUNK_CHARS = 80_000
_CHUNK_OVERLAP = 200


def _spacy_chunks(text: str) -> list[tuple[int, str]]:
    if len(text) <= _CHUNK_CHARS:
        return [(0, text)]
    out: list[tuple[int, str]] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(n, start + _CHUNK_CHARS)
        if end < n:
            break_at = text.rfind(" ", start + _CHUNK_CHARS // 2, end)
            if break_at > start:
                end = break_at + 1
        out.append((start, text[start:end]))
        if end >= n:
            break
        # The whitespace cut can shorten a chunk substantially. Advance from
        # its actual end so no source text falls between consecutive chunks.
        start = max(start + 1, end - _CHUNK_OVERLAP)
    return out


@lru_cache(maxsize=2)
def _load_ner_pipeline(model: str):
    import spacy

    # Both modes use identical weights; service serializes pipeline inference.
    return spacy.load(model, exclude=["lemmatizer", "tagger", "parser", "attribute_ruler"])


class NerDetector:
    name = "ner"

    def __init__(self, model: str = "en_core_web_md"):
        self.nlp = _load_ner_pipeline(model)

    def detect(self, text: str) -> list[TextSpan]:
        # Single-threaded: callers hold service._detection_lock. Chunking is for
        # long-doc latency, not parallelism (spaCy pipelines are not thread-safe).
        if len(text) <= _CHUNK_CHARS:
            return self._detect_chunk(text, 0)
        out: list[TextSpan] = []
        seen: set[tuple[int, int, str]] = set()
        for offset, chunk in _spacy_chunks(text):
            for span in self._detect_chunk(chunk, offset):
                key = (span.start, span.end, span.category.value)
                if key in seen:
                    continue
                seen.add(key)
                out.append(span)
        return out

    def _detect_chunk(self, text: str, offset: int) -> list[TextSpan]:
        out: list[TextSpan] = []
        doc = self.nlp(text)
        for ent in doc.ents:
            category = _LABEL_MAP.get(ent.label_)
            if category is None:
                continue
            start, end = _trim(text, ent.start_char, ent.end_char)
            from redactor.detection.korean import trim_korean_entity

            start, end = trim_korean_entity(text, start, end, category)
            if start >= end:
                continue
            local_start, local_end = start, end  # still chunk-local from _trim
            span_text = text[local_start:local_end]
            salute = re.search(r"\n[ \t]*Ladies and Gentlemen\b", span_text, re.IGNORECASE)
            if salute:
                local_end = local_start + salute.start()
                span_text = text[local_start:local_end]
                if not span_text.strip():
                    continue
            institutional = bool(
                _INSTITUTION_SUFFIX_RE.search(span_text) and len(span_text.split()) >= 2
            )
            if category is Category.PERSON and institutional:
                category = Category.ORG
            if "\f" in span_text or len(span_text.strip()) < 3:
                continue
            # The English model cannot read Cyrillic: it tags Russian clause
            # fragments ("СОК в самые кратчайшие") as companies. Cyrillic names
            # belong to the multilingual layer and its Russian gate.
            from redactor.detection.russian import has_cyrillic

            if has_cyrillic(span_text):
                continue
            # Shave leading determiners ("the Settlement Amount" -> "Settlement Amount").
            tokens = span_text.split()
            while tokens and tokens[0].lower() in _LEADING_DETERMINERS:
                local_start += len(tokens[0])
                while local_start < local_end and text[local_start] in " \n\t":
                    local_start += 1
                tokens = tokens[1:]
            if not tokens:
                continue
            span_text = text[local_start:local_end]
            if category is Category.PERSON and span_text.isupper():
                local_start, local_end = _expand_allcaps_neighbors(
                    text, local_start, local_end
                )
                span_text = text[local_start:local_end]
                tokens = span_text.split()
            start = offset + local_start
            end = offset + local_end
            # Any stopword token marks boilerplate, not a name (both categories —
            # defined terms get tagged ORG and PERSON alike).
            if any(_normalize_token(t) in _NAME_STOPWORDS for t in tokens):
                continue
            # A real name/org candidate starts capitalized.
            if not span_text[0].isupper():
                continue
            # Precision filter (task 13): drop common-word defined terms /
            # ALL-CAPS headings that NER mistakes for names ("Work Product",
            # "Affiliate", "DELIVERABLES", lone "Robot"/"Team"). Real names/orgs
            # keep a distinctive token (given name, corporate suffix, or a
            # non-common surname/coined word).
            if not looks_distinctive(span_text) and not institutional:
                continue
            if category is Category.PERSON and _person_span_is_noise(span_text):
                continue
            # A list of "Surname, Given" lines: "Hyun, Nayoung⏎Lee, Myeonghyeon"
            # reads to the model as "Nayoung Lee". A newline followed by
            # "Surname," starts the next entry, so the span ends at the newline.
            if category is Category.PERSON and "\n" in span_text and text[local_end:local_end + 1] == ",":
                local_end = local_start + span_text.index("\n")
                span_text = text[local_start:local_end].rstrip()
                local_end = local_start + len(span_text)
                end = offset + local_end
                if len(span_text) < 3:
                    continue
            # "OMB Circular A-110" is a citation. A digit in an unsuffixed org
            # is that shape, not a company.
            if category is Category.ORG and not institutional and any(ch.isdigit() for ch in span_text):
                continue
            out.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=span_text,
                    category=category,
                    confidence=0.85,
                    sources=[Source.NER],
                )
            )
        return out
