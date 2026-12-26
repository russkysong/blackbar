"""The optional detector must not silently lose tails or use malformed geometry."""
import re
import sys
from types import SimpleNamespace

import pytest

from redactor.detection.gliner import GlinerDetector, _chunks, _get_gliner_model


def test_dense_punctuation_chunks_respect_actual_word_limit_and_cover_tail():
    text = "x, " * 350 + "Theodore Vossberg"
    chunks = _chunks(text)
    ends = []
    for start, chunk in chunks:
        assert len(list(re.finditer(r"\w+(?:[-_]\w+)*|\S", chunk))) <= 384
        assert chunk == text[start:start + len(chunk)]
        ends.append(start + len(chunk))
    assert ends[-1] == len(text)
    assert any("Theodore Vossberg" in chunk for _, chunk in chunks)


@pytest.mark.parametrize("update", [
    {"start": -1}, {"end": 100}, {"start": 1.5}, {"start": True},
    {"score": float("nan")}, {"score": float("inf")}, {"score": 1.5},
    {"text": "someone else"},
])
def test_invalid_model_output_cannot_create_a_span(update):
    text = "Theodore Vossberg"
    entity = dict(start=0, end=len(text), text=text, score=.9, label="person")
    entity.update(update)
    detector = GlinerDetector.__new__(GlinerDetector)
    detector.threshold = .6
    detector.model = SimpleNamespace(predict_entities=lambda *args, **kwargs: [entity])
    with pytest.raises(ValueError):
        detector.detect(text)


def test_model_loader_is_local_only(monkeypatch):
    import redactor.detection.gliner as module
    received = {}

    class Model:
        @classmethod
        def from_pretrained(cls, name, **kwargs):
            received.update(kwargs)
            return cls()

    monkeypatch.setitem(sys.modules, "gliner", SimpleNamespace(GLiNER=Model))
    monkeypatch.setattr(module, "_MODEL_CACHE", {})
    _get_gliner_model("synthetic-test-checkpoint")
    assert received["local_files_only"] is True
    assert received["low_cpu_mem_usage"] is True


def test_failed_later_chunk_does_not_return_partial_success():
    detector = GlinerDetector.__new__(GlinerDetector)
    detector.threshold = .6
    calls = []

    def predict(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("synthetic inference failure")
        return []

    detector.model = SimpleNamespace(predict_entities=predict)
    with pytest.raises(RuntimeError):
        detector.detect("word " * 500)
