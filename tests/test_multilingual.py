"""B-010: non-English (non-Latin / accented-Latin) name & org detection.

Two pieces: (1) the precision filter must treat non-Latin script as distinctive
so foreign names survive (the English-dictionary subtokenizer sees nothing in
pure-CJK and would drop them); (2) a supplementary multilingual NER layer adds
the PERSON/ORG recall floor for foreign names, emitting only non-ASCII spans so
the English path is untouched.
"""

import spacy.util

from redactor.detection.precision import _has_non_latin_letter, looks_distinctive

_HAS_MODEL = "xx_ent_wiki_sm" in spacy.util.get_installed_models()
import pytest

model_required = pytest.mark.skipif(not _HAS_MODEL, reason="xx_ent_wiki_sm not installed")

ALBANIAN = "Kjo marrëveshje është midis Përparim Hoxha dhe Shoqëria Tregtare Bardhi."
KOREAN = "이 계약은 김철수와 주식회사 가나다 사이에 체결되었다."


# --- Stage 1: precision filter treats non-Latin as distinctive --------------


def test_non_latin_is_distinctive():
    assert looks_distinctive("김철수")  # Korean person
    assert looks_distinctive("株式会社山田商事")  # Japanese org
    assert looks_distinctive("Përparim")  # accented Latin
    assert looks_distinctive("Shoqëria Tregtare Bardhi")  # accented Latin org


def test_english_precision_filter_unchanged():
    # the non-Latin gate must not alter pure-ASCII judgments
    assert not looks_distinctive("Work Product")  # common-word defined term
    assert not looks_distinctive("DELIVERABLES")  # ALL-CAPS heading
    assert looks_distinctive("Vossberg")  # non-dictionary surname
    assert looks_distinctive("Initech Holdings")  # coined org


def test_has_non_latin_letter():
    assert _has_non_latin_letter("김철수")
    assert _has_non_latin_letter("café")  # accented
    assert not _has_non_latin_letter("Acme Corp")  # pure ASCII
    assert not _has_non_latin_letter("12.5%")  # no letters at all


# --- Stage 2: the multilingual NER layer ------------------------------------


@model_required
def test_multilingual_detects_latin_script_foreign_names():
    from redactor.detection.multilingual import MultilingualNerDetector

    det = MultilingualNerDetector()
    spans = det.detect(ALBANIAN)
    text_blob = " ".join(s.text for s in spans)
    # the model is reliable on Latin-script foreign text
    assert "Hoxha" in text_blob  # person
    assert "Bardhi" in text_blob  # org
    # every emitted span maps to a real offset in the source text
    for s in spans:
        assert ALBANIAN[s.start : s.end] == s.text


def test_multilingual_skips_ascii_without_loading_model():
    """ASCII-only EN must early-out before spaCy XX is loaded."""
    from redactor.detection.multilingual import MultilingualNerDetector

    det = MultilingualNerDetector.__new__(MultilingualNerDetector)
    det.model = "xx_ent_wiki_sm"
    det.nlp = None
    det._load_failed = False

    def boom():
        raise AssertionError("XX model must not load for ASCII-only text")

    det._ensure_nlp = boom  # type: ignore[method-assign]
    assert det.detect("This Agreement is between John Smith and Acme Corp.") == []
    assert det.nlp is None


def test_multilingual_ner_chunks_over_spacy_max():
    """A long document with one non-ASCII letter must not call nlp() on >1M chars."""
    from redactor.detection.multilingual import MultilingualNerDetector

    det = MultilingualNerDetector.__new__(MultilingualNerDetector)
    det.model = "fake"
    det._load_failed = False
    sizes: list[int] = []

    class Spy:
        def __call__(self, text):
            sizes.append(len(text))
            if len(text) > 1_000_000:
                raise RuntimeError(f"E088: {len(text)}")
            return type("Doc", (), {"ents": []})()

    det.nlp = Spy()
    det.detect("é" + ("nombre " * 200_000))
    assert sizes
    assert max(sizes) <= 1_000_000


@model_required
def test_multilingual_defers_pure_ascii_to_english_ner():
    from redactor.detection.multilingual import MultilingualNerDetector

    det = MultilingualNerDetector()
    spans = det.detect("This Agreement is between John Smith and Acme Corp.")
    assert spans == []  # pure-ASCII -> nothing (English NER's job)


@model_required
def test_multilingual_cjk_best_effort_and_non_ascii_only():
    from redactor.detection.multilingual import MultilingualNerDetector

    det = MultilingualNerDetector()
    spans = det.detect(KOREAN)  # best-effort; must not crash
    assert isinstance(spans, list)
    # whatever it returns, every span is non-ASCII (never an English false hit)
    from redactor.detection.multilingual import _has_non_ascii_letter

    assert all(_has_non_ascii_letter(s.text) for s in spans)


@model_required
def test_generic_multilingual_detector_never_owns_hangul():
    from redactor.detection.multilingual import MultilingualNerDetector

    spans = MultilingualNerDetector().detect(
        "역할을 수행했다. 김철수는 주식회사 가나다에서 근무한다."
    )
    assert not any(any("가" <= ch <= "힣" for ch in span.text) for span in spans)


# --- Stage 3: engine integration & graceful degradation ---------------------


@model_required
def test_engine_deterministic_includes_multilingual_layer():
    from redactor.detection.engine import build_engine

    engine = build_engine("deterministic")
    assert any(d.name == "multilingual_ner" for d in engine.detectors)
    spans = engine.detect(ALBANIAN)
    blob = " ".join(s.text for s in spans)
    assert "Hoxha" in blob


def test_multilingual_disabled_by_config():
    from redactor.config import get_settings
    from redactor.detection.engine import build_engine

    settings = get_settings().model_copy(update={"multilingual_ner": False})
    engine = build_engine("deterministic", settings=settings)
    assert not any(d.name == "multilingual_ner" for d in engine.detectors)


def test_regex_pii_is_language_agnostic():
    # the regex layer already catches contact PII in any language context
    from redactor.detection.patterns import PatternDetector

    spans = PatternDetector().detect("연락처: kim@example.com, 010-1234-5678")
    surfaces = " ".join(s.text for s in spans)
    assert "kim@example.com" in surfaces
