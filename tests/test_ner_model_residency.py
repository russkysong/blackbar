"""Standard and enhanced reuse equal NER weights; irrelevant text stays lazy."""
from types import SimpleNamespace

import pytest
import spacy

from redactor.detection import ner
from redactor.detection.multilingual import MultilingualNerDetector
from redactor.models import Category


@pytest.fixture
def loaded_pipelines(monkeypatch):
    loaded = []
    def load(model, **_kwargs):
        loaded.append(model)
        pipeline = spacy.blank('en')
        ruler = pipeline.add_pipe('entity_ruler')
        ruler.add_patterns([{'label': 'ORG' if model.endswith('-org') else 'PERSON',
                             'pattern': 'Helena Vossberg'}])
        return pipeline
    monkeypatch.setattr(spacy, 'load', load)
    yield loaded
    if hasattr(ner, '_load_ner_pipeline'):
        ner._load_ner_pipeline.cache_clear()


def test_equal_english_models_are_loaded_once_and_both_detectors_work(loaded_pipelines):
    standard = ner.NerDetector('residency-person')
    enhanced = ner.NerDetector('residency-person')
    assert [(s.text, s.category) for s in standard.detect('Helena Vossberg')] == [
        ('Helena Vossberg', Category.PERSON)]
    assert [(s.text, s.category) for s in enhanced.detect('Helena Vossberg')] == [
        ('Helena Vossberg', Category.PERSON)]
    assert loaded_pipelines == ['residency-person']


def test_different_model_configurations_keep_their_own_predictions(loaded_pipelines):
    person = ner.NerDetector('residency-person')
    org = ner.NerDetector('residency-org')
    assert [s.category for s in person.detect('Helena Vossberg')] == [Category.PERSON]
    assert [s.category for s in org.detect('Helena Vossberg')] == [Category.ORG]


@pytest.mark.parametrize('text', [
    '김민준은 서명한다.',
    'Contact: Helena Vossberg. 담당자 김민준.',
    '계약서 — public clauses; €50; 2026.',
])
def test_korean_and_ascii_only_text_does_not_load_the_unused_multilingual_model(text):
    detector = MultilingualNerDetector()
    def unused():
        raise AssertionError('No possible multilingual span; model must stay unloaded')
    detector._ensure_nlp = unused
    assert detector.detect(text) == []
    assert detector.nlp is None


@pytest.mark.parametrize('surface', ['Élodie Moreau', '王明', '김'])
def test_other_existing_script_paths_are_still_considered(surface):
    text = '김민준 / ' + surface
    a = text.index(surface)
    detector = MultilingualNerDetector()
    detector.nlp = lambda _text: SimpleNamespace(ents=[SimpleNamespace(
        start_char=a, end_char=len(text), label_='PER')])
    assert [(s.text, s.category) for s in detector.detect(text)] == [(surface, Category.PERSON)]
