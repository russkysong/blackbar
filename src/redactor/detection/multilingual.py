"""Layer B': multilingual spaCy NER for non-English person/organization names.

The English NER layer (`ner.py`, `en_core_web_md`) and the capitalized-Latin
structure/regex heuristics miss names written in non-English scripts entirely:
Korean (김철수), Japanese (株式会社山田商事), Cyrillic, accented Latin
(Përparim Hoxha). The language-agnostic regex layer already catches contact /
numeric PII (emails, phones, amounts, IBAN) in any language; this layer adds
the PERSON/ORG recall floor for foreign names (B-010).

It uses spaCy's small multilingual model `xx_ent_wiki_sm` (PER/LOC/ORG/MISC).
PER->PERSON, ORG->ORG; LOC/MISC are ignored, matching the English layer's
GPE/LOC stance. The model is OPTIONAL: absent it, behavior is English-only.

Crucially, this layer emits only spans that contain a **non-ASCII letter**. A
pure-ASCII Latin span is the English NER's authority, so deferring to it keeps
the English-document precision gate untouched (this layer contributes nothing
on English text) while still catching accented and non-Latin foreign names.

Quality note: `xx_ent_wiki_sm` is broad but mediocre on CJK — its simple
tokenizer (no MeCab/SudachiPy) misses some names and over-segments others, and
it can mislabel (org as PER). It is a best-effort recall aid; the machine-wide
watchlist remains the guaranteed exact-match path for must-redact foreign terms.
"""

from __future__ import annotations

from redactor.detection.ner import _spacy_chunks
from redactor.detection.patterns import _trim
from redactor.detection.precision import looks_distinctive
from redactor.detection.russian import cyrillic_category, has_cyrillic, keep_cyrillic_entity
from redactor.models import Category, Source, TextSpan

_LABEL_MAP = {
    "PER": Category.PERSON,
    "ORG": Category.ORG,
}


def _has_non_ascii_letter(text: str) -> bool:
    return any(ch.isalpha() and ord(ch) > 127 for ch in text)


def _has_hangul(text: str) -> bool:
    return any("가" <= ch <= "힣" for ch in text)


class MultilingualNerDetector:
    name = "multilingual_ner"

    def __init__(self, model: str = "xx_ent_wiki_sm"):
        # Defer spaCy load; ASCII-only English never needs this layer.
        self.model = model
        self.nlp = None
        self._load_failed = False

    def _ensure_nlp(self):
        if getattr(self, "nlp", None) is not None:
            return self.nlp
        if getattr(self, "_load_failed", False):
            return None
        try:
            import spacy

            self.nlp = spacy.load(self.model)
        except Exception:
            self._load_failed = True
            return None
        return self.nlp

    def detect(self, text: str) -> list[TextSpan]:
        # Neither ASCII nor Hangul spans can survive this layer's output filter.
        if not any(ch.isalpha() and not ch.isascii() and not ("가" <= ch <= "힣") for ch in text):
            return []
        nlp = self._ensure_nlp()
        if nlp is None:
            return []
        out: list[TextSpan] = []
        seen: set[tuple[int, int, str]] = set()
        for offset, chunk in _spacy_chunks(text):
            for span in self._detect_chunk(nlp, chunk, offset):
                key = (span.start, span.end, span.category.value)
                if key in seen:
                    continue
                seen.add(key)
                out.append(span)
        return out

    def _detect_chunk(self, nlp, text: str, offset: int) -> list[TextSpan]:
        out: list[TextSpan] = []
        for ent in nlp(text).ents:
            category = _LABEL_MAP.get(ent.label_)
            if category is None:
                continue
            start, end = _trim(text, ent.start_char, ent.end_char)
            if start >= end:
                continue
            span_text = text[start:end]
            # Korean has a dedicated syntax-aware detector.  The generic
            # multilingual model is too noisy on Hangul and must not compete
            # with it (it previously tagged verb phrases as people).
            if _has_hangul(span_text):
                continue
            if "\f" in span_text or len(span_text.strip()) < 2:
                continue
            # Defer pure-ASCII spans to the English NER (no English regression).
            if not _has_non_ascii_letter(span_text):
                continue
            # looks_distinctive keeps non-Latin spans (Stage 1) and still drops a
            # common-word accented-Latin defined term.
            if not looks_distinctive(span_text):
                continue
            if has_cyrillic(span_text):
                if not keep_cyrillic_entity(span_text, category):
                    continue
                category = cyrillic_category(span_text, category)
            out.append(
                TextSpan(
                    start=offset + start,
                    end=offset + end,
                    text=span_text,
                    category=category,
                    confidence=0.6,
                    sources=[Source.NER],
                )
            )
        return out
