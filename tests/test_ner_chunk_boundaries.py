"""Source coverage and entity offsets at local NER chunk boundaries."""

import re
from types import SimpleNamespace

import pytest

from redactor.detection.korean_ner import KoreanNerDetector
from redactor.detection.gliner import GlinerDetector, _chunks
from redactor.detection.multilingual import MultilingualNerDetector
from redactor.detection.ner import NerDetector, _spacy_chunks
from redactor.models import Category


@pytest.mark.parametrize(
    "chunker,limit", [(_spacy_chunks, 80_000), (_chunks, 1_200)],
    ids=["spacy", "gliner"],
)
@pytest.mark.parametrize(
    "layout",
    ["empty", "short", "limit", "no-spaces", "sparse-space", "repeated-cuts", "page-sep", "combining"],
)
def test_ner_chunks_cover_every_source_character(chunker, limit, layout):
    text = {
        "empty": "",
        "short": "short text",
        "limit": "x" * limit,
        "no-spaces": "x" * (limit * 2 + 1),
        "sparse-space": "x" * (limit // 2) + " " + "가" * (limit * 2),
        "repeated-cuts": ("x" * (limit // 2 + 100) + " ") * 4,
        "page-sep": ("x" * (limit // 2)) + "\f" + ("y" * (limit + 10)),
        "combining": ("x" * (limit - 4)) + "e\u0301" + ("z" * (limit + 50)),
    }[layout]
    covered_end = 0
    previous_start = -1
    for start, chunk in chunker(text):
        assert previous_start < start <= covered_end
        assert len(chunk) <= limit
        assert chunk == text[start : start + len(chunk)]
        covered_end = start + len(chunk)
        previous_start = start
    assert covered_end == len(text)


@pytest.mark.parametrize(
    "detector_type,entity",
    [
        (NerDetector, "Zyphertest"),
        (MultilingualNerDetector, "Zéphyrtest"),
        (KoreanNerDetector, "가상검증센터"),
        (GlinerDetector, "Zyphertest"),
    ],
    ids=["english", "multilingual", "korean", "gliner"],
)
@pytest.mark.parametrize("position", ["after-shortened-chunk", "crossing-cut", "overlap"])
def test_ner_chunk_entity_is_found_once_with_source_offsets(detector_type, entity, position):
    limit = 1_200 if detector_type is GlinerDetector else 80_000
    if position == "after-shortened-chunk":
        prefix = "x" * (limit // 2) + " " + "x" * (limit // 4) + "\n"
    elif position == "crossing-cut":
        prefix = "x" * (limit - 2)
    else:
        prefix = "x" * (limit - 100)
    text = prefix + entity + "\n" + "x" * (limit * 2)

    class Entity:
        label_ = "ORG"

        def __init__(self, match):
            self.start_char, self.end_char = match.span()

        def __iter__(self):
            return iter([SimpleNamespace(pos_="PROPN", tag_="NNP")])

    class Nlp:
        def __call__(self, chunk):
            # Control model recognition; exercise real chunking and span mapping.
            return SimpleNamespace(
                ents=[Entity(m) for m in re.finditer(re.escape(entity), chunk)]
            )

        def predict_entities(self, chunk, labels, threshold):
            return [
                {"start": m.start(), "end": m.end(), "label": "organization", "score": 0.99}
                for m in re.finditer(re.escape(entity), chunk)
            ]

    detector = detector_type.__new__(detector_type)
    if detector_type is GlinerDetector:
        detector.model = Nlp()
        detector.threshold = 0.6
    else:
        detector.nlp = Nlp()
    spans = detector.detect(text)

    assert len(spans) == 1
    span = spans[0]
    assert span.category is Category.ORG
    assert (span.start, span.end) == (len(prefix), len(prefix) + len(entity))
    assert span.text == text[span.start : span.end] == entity


def _wire_fake(detector_type, nlp):
    detector = detector_type.__new__(detector_type)
    if detector_type is GlinerDetector:
        detector.model = nlp
        detector.threshold = 0.6
    else:
        detector.nlp = nlp
    return detector


def _org_nlp(entity, label="ORG"):
    class Entity:
        label_ = label

        def __init__(self, match):
            self.start_char, self.end_char = match.span()

        def __iter__(self):
            return iter([SimpleNamespace(pos_="PROPN", tag_="NNP")])

    class Nlp:
        def __call__(self, chunk):
            return SimpleNamespace(
                ents=[Entity(m) for m in re.finditer(re.escape(entity), chunk)]
            )

        def predict_entities(self, chunk, labels, threshold):
            return [
                {
                    "start": m.start(),
                    "end": m.end(),
                    "label": "organization",
                    "score": 0.99,
                }
                for m in re.finditer(re.escape(entity), chunk)
            ]

    return Nlp()


@pytest.mark.parametrize(
    "detector_type,entity",
    [
        (NerDetector, "Zyphertest"),
        (MultilingualNerDetector, "Zéphyrtest"),
        (KoreanNerDetector, "가상검증센터"),
        (GlinerDetector, "Zyphertest"),
    ],
    ids=["english", "multilingual", "korean", "gliner"],
)
def test_repeated_entities_remain_distinct_and_source_exact(detector_type, entity):
    limit = 1_200 if detector_type is GlinerDetector else 80_000
    first = "x" * (limit // 2) + " "
    second = "x" * (limit // 3) + " "
    text = first + entity + " " + second + entity + "\n"
    spans = _wire_fake(detector_type, _org_nlp(entity)).detect(text)
    starts = sorted(span.start for span in spans)
    assert starts == [len(first), len(first) + len(entity) + 1 + len(second)]
    for span in spans:
        assert text[span.start : span.end] == span.text == entity


@pytest.mark.parametrize(
    "detector_type,entity",
    [
        (NerDetector, "Zyphertest"),
        (MultilingualNerDetector, "Zéphyrtest"),
        (KoreanNerDetector, "가상검증센터"),
        (GlinerDetector, "Zyphertest"),
    ],
    ids=["english", "multilingual", "korean", "gliner"],
)
def test_overlap_dedup_does_not_merge_a_later_occurrence(detector_type, entity):
    limit = 1_200 if detector_type is GlinerDetector else 80_000
    # First copy sits in the overlap of the initial cut; the second is later.
    prefix = "x" * (limit - 80)
    gap = "x" * (limit + 40)
    text = prefix + entity + " " + gap + entity
    spans = _wire_fake(detector_type, _org_nlp(entity)).detect(text)
    starts = sorted(span.start for span in spans)
    assert starts == [len(prefix), len(prefix) + len(entity) + 1 + len(gap)]
    for span in spans:
        assert text[span.start : span.end] == span.text == entity


def test_korean_particle_is_trimmed_near_a_chunk_cut():
    entity = "가상검증센터"
    surface = entity + "는"
    limit = 80_000
    prefix = "x" * (limit - 4)
    text = prefix + surface + " 계약\n" + "x" * (limit * 2)
    spans = _wire_fake(KoreanNerDetector, _org_nlp(surface)).detect(text)
    assert len(spans) == 1
    span = spans[0]
    assert text[span.start : span.end] == span.text == entity


def test_korean_person_near_cut_keeps_source_exact_offsets():
    entity = "김민준"
    surface = entity + "이"
    limit = 80_000
    prefix = "x" * (limit - 8)
    text = prefix + "변호사 " + surface + " 서명\n" + "x" * limit
    nlp = _org_nlp(surface, label="PS")
    spans = _wire_fake(KoreanNerDetector, nlp).detect(text)
    assert len(spans) == 1
    span = spans[0]
    assert text[span.start : span.end] == span.text == entity


def test_combining_character_entity_is_source_exact():
    entity = "Zypher\u0301test"
    prefix = "x" * 1_100
    text = prefix + entity + "\n" + "x" * 2_000
    spans = _wire_fake(GlinerDetector, _org_nlp(entity)).detect(text)
    assert len(spans) == 1
    span = spans[0]
    assert text[span.start : span.end] == span.text == entity


def test_form_feed_inside_a_fake_span_is_dropped_and_later_entity_kept():
    entity = "Zyphertest"
    text = "Intro\f" + entity
    # A span that includes the page separator must not be emitted.
    class Mixed:
        def __call__(self, chunk):
            class Bad:
                label_ = "ORG"
                start_char = text.index("\f")
                end_char = text.index(entity) + 1

                def __iter__(self):
                    return iter([SimpleNamespace(pos_="PROPN", tag_="NNP")])

            class Good:
                label_ = "ORG"
                start_char, end_char = text.index(entity), text.index(entity) + len(entity)

                def __iter__(self):
                    return iter([SimpleNamespace(pos_="PROPN", tag_="NNP")])

            return SimpleNamespace(ents=[Bad(), Good()])

        def predict_entities(self, chunk, labels, threshold):
            return [
                {"start": chunk.index("\f"), "end": chunk.index(entity) + 1, "label": "organization", "score": 0.99},
                {
                    "start": chunk.index(entity),
                    "end": chunk.index(entity) + len(entity),
                    "label": "organization",
                    "score": 0.99,
                },
            ]

    for detector_type in (NerDetector, GlinerDetector):
        spans = _wire_fake(detector_type, Mixed()).detect(text)
        assert [span.text for span in spans] == [entity]
        assert all(text[span.start : span.end] == span.text for span in spans)


@pytest.mark.parametrize("model", ["en_core_web_md", "xx_ent_wiki_sm", "ko_core_news_sm"])
def test_installed_spacy_model_absence_is_reported_separately_from_fake_chunk_tests(model):
    """Fake-model tests control offsets. Missing weights are a skip, not recall."""
    try:
        import spacy

        spacy.load(model)
    except Exception as exc:
        pytest.skip(f"installed-model check: {model} unavailable ({exc})")


def test_installed_gliner_package_absence_is_reported_separately_from_fake_chunk_tests():
    try:
        import gliner  # noqa: F401
    except Exception as exc:
        pytest.skip(f"installed-model check: gliner package unavailable ({exc})")
