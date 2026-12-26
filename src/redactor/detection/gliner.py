"""Optional GLiNER detector for Thorough / Deep Scan detection.

GLiNER is not a Blackbar hard dependency. When installed, Thorough mode adds
zero-shot semantic entity detection. Long documents are chunked so entities
past the model's ~384-token window are not silently dropped.

Label strings include the ``urchade/gliner_multi_pii-v1`` set mapped onto Blackbar categories. Older
small GLiNER checkpoints simply ignore unknown labels.
"""

from __future__ import annotations

import math
import re

from redactor.detection.dates import classify_date
from redactor.detection.patterns import _trim, _shrink_person, _shrink_org
from redactor.detection.precision import looks_distinctive, person_name_in_context, model_person_name
from redactor.models import Category, Source, TextSpan

# Map GLiNER label → Category. Keys are lowercased at lookup time.
_LABELS: dict[str, Category] = {
    # Core / gliner_small-v2.1 style
    "person": Category.PERSON,
    "name": Category.PERSON,
    "organization": Category.ORG,
    "company": Category.ORG,
    "insurance company": Category.ORG,
    "address": Category.ADDRESS,
    "phone number": Category.PHONE,
    "mobile phone number": Category.PHONE,
    "landline phone number": Category.PHONE,
    "email": Category.EMAIL,
    "email address": Category.EMAIL,
    "money amount": Category.AMOUNT,
    "date": Category.DATE,
    "date of birth": Category.DATE,
    "identification number": Category.ID,
    "social security number": Category.SSN,
    "social_security_number": Category.SSN,
    "credit card number": Category.CREDIT_CARD,
    "bank account": Category.BANK,
    "bank account number": Category.BANK,
    "iban": Category.BANK,
    "government id": Category.GOV_ID,
    "passport number": Category.GOV_ID,
    "passport_number": Category.GOV_ID,
    "driver's license number": Category.GOV_ID,
    "identity card number": Category.GOV_ID,
    "national id number": Category.GOV_ID,
    "identity document number": Category.GOV_ID,
    "tax identification number": Category.GOV_ID,
    "ip address": Category.IP,
    "url": Category.URL,
    "cryptocurrency wallet": Category.CRYPTO,
    # Extra gliner_multi_pii-v1 labels we can place safely
    "postal code": Category.ADDRESS,
    "fax number": Category.PHONE,
    "health insurance id number": Category.ID,
    "health insurance number": Category.ID,
    "medical condition": Category.OTHER,
    "medication": Category.OTHER,
    "license plate number": Category.ID,
    "vehicle registration number": Category.ID,
    "student id number": Category.ID,
    "registration number": Category.ID,
    "username": Category.ID,
    "social media handle": Category.ID,
}

# Check both characters and GLiNER's word limit; punctuation counts as words.
_CHUNK_CHARS = 1200
_CHUNK_OVERLAP = 150
_WORD_RE = re.compile(r"\w+(?:[-_]\w+)*|\S")

# Categories where free-form NER is noisy without distinctive tokens.
_NAMEISH = frozenset({Category.PERSON, Category.ORG})
_ADDRESS_LABEL_WORDS = frozenset({"address", "postal"})

# Person/org: accept slightly weaker scores than ID/contact labels.
_NAMEISH_SCORE_FLOOR = 0.50


def _chunks(text: str, max_words: int = 384, word_splitter=None) -> list[tuple[int, str]]:
    """(global_offset, chunk_text) covering the full document with overlap."""
    if max_words < 1:
        raise ValueError("GLiNER word limit must be positive")
    if not text:
        return [(0, text)]
    out: list[tuple[int, str]] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(n, start + _CHUNK_CHARS)
        # Prefer breaking on whitespace so we don't split tokens mid-word.
        if end < n:
            break_at = text.rfind(" ", start + _CHUNK_CHARS // 2, end)
            if break_at > start:
                end = break_at + 1
        chunk = text[start:end]
        word_ends = ([stop for _, _, stop in word_splitter(chunk)] if word_splitter
                     else [m.end() for m in _WORD_RE.finditer(chunk)])
        if len(word_ends) > max_words:
            end = start + word_ends[max_words - 1]
        out.append((start, text[start:end]))
        if end >= n:
            break
        # Keep overlap relative to the actual whitespace cut, not the original
        # window size, or a shortened chunk can leave source text unanalyzed.
        start = max(start + 1, end - _CHUNK_OVERLAP)
    return out


_DEFINED_TERM_RE = re.compile(r"[“\"]([A-Z][A-Za-z]*(?:[ \t]+[A-Z][A-Za-z]*){0,4})[”\"]")
_CONNECTORS = frozenset("and or of the a an its any other each such".split())


def _defined_term_words(text: str) -> frozenset[str]:
    """Words of the document's own quoted defined terms (the "Company", the
    "Consultant", a "Group Company")."""
    return frozenset(w.lower() for m in _DEFINED_TERM_RE.finditer(text) for w in m.group(1).split())


def _defined_term_noise(surface: str, defined: frozenset[str]) -> bool:
    """A model proposal that only restates the contract's roles or placeholders."""
    if re.fullmatch(r"[ㄱ-ㅎㅏ-ㅣ\s]+", surface):
        return True  # "ㅇㅇㅇ" placeholder
    tokens = surface.split()
    if _has_hangul(surface):
        # "디자인 수요자": the last word is a role noun (…자 / …인), not a given name.
        return len(tokens) >= 2 and len(tokens[-1]) >= 3 and tokens[-1][-1] in "자인"
    words = [t.strip(".,;:()“”\"'’").lower() for t in tokens]
    words = [w for w in words if w]
    if not words or not any(t[:1].isupper() for t in tokens):
        return bool(words)  # "corporation or other entity"
    content = [w for w in words if w not in _CONNECTORS]
    return bool(content) and all(w in defined or w.rstrip("s") in defined or w[:-3] + "y" in defined
                                 for w in content)


_OFFICE_OF_RE = re.compile(
    r"(?i)(?:the\s+)?(?:chair(?:man|woman|person)?|president|vice[\s-]+president|director|secretary|"
    r"treasurer|registrar|head|member|officer|governor|minister|commissioner|chief)\s+of\b"
)


def _has_hangul(surface: str) -> bool:
    return any("가" <= ch <= "힣" for ch in surface)


# Process-level residency: load once per model id, reuse across Thorough runs.
# Gated by REDACTOR_GLINER_ENABLED in build_engine — never imported when off.
_MODEL_CACHE: dict[str, object] = {}


def _get_gliner_model(model: str):
    """Return a resident GLiNER model; load on first use for this model id."""
    cached = _MODEL_CACHE.get(model)
    if cached is not None:
        return cached
    from gliner import GLiNER

    loaded = GLiNER.from_pretrained(model, local_files_only=True, low_cpu_mem_usage=True)
    _MODEL_CACHE[model] = loaded
    return loaded


def iter_model_entities(model, text: str, labels: list[str], threshold: float):
    """Validate chunk-local model output before either scoring or filtering it."""
    word_limit = getattr(getattr(model, "config", None), "max_len", 384)
    splitter = getattr(getattr(model, "data_processor", None), "words_splitter", None)
    for offset, chunk in _chunks(text, word_limit, splitter):
        for ent in model.predict_entities(chunk, labels, threshold=threshold):
            score = float(ent["score"])
            start, end = ent["start"], ent["end"]
            if (not isinstance(ent.get("label"), str)
                    or type(start) is not int or type(end) is not int
                    or not 0 <= start < end <= len(chunk)
                    or not math.isfinite(score) or not 0 <= score <= 1
                    or ("text" in ent and ent["text"] != chunk[start:end])):
                raise ValueError("GLiNER returned invalid entity geometry or confidence")
            if ent["label"].lower() not in labels:
                raise ValueError("GLiNER returned an unrequested label")
            yield offset, chunk, dict(ent, score=score)


def _person_list_entities(chunk: str, entity: dict) -> list[dict]:
    """Split a typed list only when every delimited member is a complete name."""
    if entity["label"].lower() != "person":
        return [entity]
    from redactor.detection.korean import is_korean_entity_candidate

    start, end = entity["start"], entity["end"]
    separators = list(re.finditer(r"\s*[,/;|+]\s*|\s+and\s+", chunk[start:end], re.IGNORECASE))
    if not separators:
        return [entity]
    bounds = [start] + [start + m.end() for m in separators]
    stops = [start + m.start() for m in separators] + [end]
    parts = []
    for left, right in zip(bounds, stops):
        left, right = _shrink_person(chunk, *_trim(chunk, left, right))
        surface = chunk[left:right]
        if not (model_person_name(surface) or (_has_hangul(surface)
                and is_korean_entity_candidate(surface, Category.PERSON))):
            return [entity]
        parts.append(dict(entity, start=left, end=right, text=surface))
    return parts


class GlinerDetector:
    name = "gliner"
    profile = "general"

    def __init__(self, model: str, threshold: float = 0.60, *, profile: str = "general"):
        if profile not in {"general", "entities"} or not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("Invalid GLiNER profile or threshold")
        # Confirm the optional package is importable, but defer the expensive
        # from_pretrained until first detect (residency shared across detectors).
        import gliner as _gliner  # noqa: F401

        self.model_name = model
        self.model = None
        self.threshold = threshold
        self.profile = profile

    @property
    def labels(self) -> list[str]:
        return ["person", "organization", "address"] if self.profile == "entities" else list(_LABELS)

    def threshold_for(self, label: str) -> float:
        return (_NAMEISH_SCORE_FLOOR if self.profile == "general" and _LABELS[label] in _NAMEISH
                else self.threshold)

    def profile_info(self) -> dict:
        return {"model": self.model_name, "profile": self.profile, "labels": self.labels,
                "person_filter": "typed_shape_or_context" if self.profile == "entities" else "distinctive_or_context",
                "thresholds": {label: self.threshold_for(label) for label in self.labels}}

    def _ensure_model(self):
        if self.model is None:
            self.model = _get_gliner_model(self.model_name)
        return self.model

    def detect(self, text: str) -> list[TextSpan]:
        from redactor.detection.korean import (
            is_korean_entity_candidate,
            trim_korean_entity,
        )

        model = self._ensure_model()
        defined = _defined_term_words(text)
        out: list[TextSpan] = []
        seen: set[tuple[int, int, str]] = set()
        labels = self.labels
        # Predict a bit below the configured floor so person/org can use a
        # softer cutoff; other categories still require self.threshold.
        predict_floor = min(self.threshold_for(label) for label in labels)
        validated = iter_model_entities(model, text, labels, predict_floor)
        entities = ((offset, chunk, part) for offset, chunk, ent in validated
                    for part in (_person_list_entities(chunk, ent) if self.profile == "entities" else [ent]))
        for offset, chunk, ent in entities:
            category = _LABELS.get(str(ent.get("label", "")).lower())
            if category is None:
                continue
            score = ent["score"]
            local_start, local_end = ent["start"], ent["end"]
            min_score = self.threshold_for(ent["label"].lower())
            if score < min_score:
                continue
            local_start, local_end = _trim(
                chunk, local_start, local_end
            )
            if local_start >= local_end or "\f" in chunk[local_start:local_end]:
                continue
            start = offset + local_start
            end = offset + local_end
            if category is Category.PERSON:
                start, end = _shrink_person(text, start, end)
            elif category is Category.ORG:
                start, end = _shrink_org(text, start, end)
            if _has_hangul(text[start:end]):
                start, end = trim_korean_entity(text, start, end, category)
                if start >= end:
                    continue
            if category is Category.PERSON and text.startswith("/s/", start):
                start += 3
                while start < end and text[start] in " \t":
                    start += 1
            surface = text[start:end]
            if category in _NAMEISH and _defined_term_noise(surface, defined):
                continue
            if category is Category.PERSON and _OFFICE_OF_RE.match(surface):
                continue  # "Chairman of the SIAC" names an office, not its holder
            if category is Category.ADDRESS:
                words = re.findall(r"\w+", surface.casefold())
                if (not words or all(word in _ADDRESS_LABEL_WORDS for word in words)
                        or re.fullmatch(r"e[-\s]?mail\s+address(?:es)?", surface.strip("[]"), re.IGNORECASE)):
                    continue
                # "(주)가온들물류 본점" names a company's office, not where it is.
                if (not any(ch.isdigit() for ch in surface)
                        and re.search(r"\(주\)|㈜|주식회사|유한회사", surface)):
                    continue
            if category in _NAMEISH:
                if _has_hangul(surface):
                    if not is_korean_entity_candidate(surface, category, person_context=(
                        category is Category.PERSON and person_name_in_context(text, start, end)
                    )):
                        continue
                elif not (looks_distinctive(surface) or (
                    category is Category.PERSON and person_name_in_context(text, start, end)
                ) or (
                    category is Category.PERSON and self.profile == "entities" and model_person_name(surface)
                )):
                    continue
            if category is Category.DATE:
                category = classify_date(text, start, end)
            key = (start, end, category.value)
            if key in seen:
                continue
            seen.add(key)
            out.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=surface,
                    category=category,
                    confidence=score,
                    sources=[Source.NER],
                )
            )
        return out
