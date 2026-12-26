"""Dedicated local Korean NER with grammar-aware precision gates."""

from __future__ import annotations

from redactor.detection.korean import (
    has_korean_person_context,
    is_korean_entity_candidate,
    trim_korean_entity,
)
from redactor.detection.ner import _spacy_chunks
from redactor.detection.precision import person_name_in_context
from redactor.models import Category, Source, TextSpan

_LABEL_MAP = {
    "PS": Category.PERSON,
    "PER": Category.PERSON,
    "PERSON": Category.PERSON,
    "OG": Category.ORG,
    "ORG": Category.ORG,
    # ko_core_news_sm often calls institutions ending in 센터/대학교 a
    # location.  The shared Korean organization gate keeps actual places out.
    "LC": Category.ORG,
}
_REJECT_POS = {"VERB", "ADJ", "AUX", "SCONJ"}
_REJECT_TAG_PREFIXES = ("VV", "VA", "VX", "XSV", "XSA", "EP", "EF", "EC", "ECS")


def _has_rejected_morphology(token) -> bool:
    if getattr(token, "pos_", "") in _REJECT_POS:
        return True
    tag_parts = str(getattr(token, "tag_", "")).upper().split("+")
    return any(part.startswith(_REJECT_TAG_PREFIXES) for part in tag_parts)


class KoreanNerDetector:
    name = "korean_ner"

    def __init__(self, model: str = "ko_core_news_sm"):
        # Defer spaCy load until Hangul text actually needs this layer.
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

            self.nlp = spacy.load(
                self.model, exclude=["parser", "lemmatizer", "senter"]
            )
        except Exception:
            self._load_failed = True
            return None
        return self.nlp

    def detect(self, text: str) -> list[TextSpan]:
        if not any("가" <= ch <= "힣" for ch in text):
            return []
        nlp = self._ensure_nlp()
        if nlp is None:
            return []
        out: list[TextSpan] = []
        seen: set[tuple[int, int, str]] = set()
        for offset, chunk in _spacy_chunks(text):
            for span in self._detect_chunk(nlp, chunk, offset, text):
                key = (span.start, span.end, span.category.value)
                if key in seen:
                    continue
                seen.add(key)
                out.append(span)
        return out

    def _detect_chunk(self, nlp, chunk: str, offset: int, source: str) -> list[TextSpan]:
        out: list[TextSpan] = []
        for ent in nlp(chunk).ents:
            category = _LABEL_MAP.get(ent.label_)
            if category is None:
                continue
            tokens = list(ent)
            if any(_has_rejected_morphology(token) for token in tokens):
                continue
            start, end = trim_korean_entity(chunk, ent.start_char, ent.end_char, category)
            if start >= end:
                continue
            start += offset
            end += offset
            surface = source[start:end]
            # This model is a Korean supplement. ASCII-only initials are too
            # ambiguous here ("GS" was called an organization while "BK" was
            # called a person); contextual English rules handle real acronyms.
            if not any("가" <= ch <= "힣" for ch in surface):
                continue
            # Table headers the model reads as entities ("참석여부", "지분율").
            from redactor.detection.korean import _KOREAN_PERSON_COMMON_WORDS

            if surface.strip() in _KOREAN_PERSON_COMMON_WORDS:
                continue
            if not is_korean_entity_candidate(surface, category, person_context=(
                category is Category.PERSON and (has_korean_person_context(source, start, end)
                                               or person_name_in_context(source, start, end))
            )):
                continue
            # A spaced "name" whose last word the model itself tags as a common
            # noun plus a particle is a noun phrase ("백업 서버나": backup server
            # or); name parts are tagged proper nouns ("존 스미스가": nq+jcs).
            if category is Category.PERSON and " " in surface.strip():
                last = [t for t in tokens if getattr(t, "idx", 0) < end - offset][-1:]
                tag = str(getattr(last[0], "tag_", "")).lower() if last else ""
                if tag.startswith("ncn+j"):
                    continue
            if category is Category.PERSON and " " not in surface:
                proper_noun = any(
                    getattr(token, "pos_", "") == "PROPN"
                    or str(getattr(token, "tag_", "")).lower().startswith(("nq", "nnp"))
                    for token in tokens
                )
                if not proper_noun and not has_korean_person_context(source, start, end):
                    continue
            out.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=surface,
                    category=category,
                    confidence=0.65,
                    sources=[Source.NER],
                )
            )
        return out
