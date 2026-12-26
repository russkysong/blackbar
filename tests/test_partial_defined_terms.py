"""A partial NER hit inside a defined product must not swallow its brand's context."""
from types import SimpleNamespace

import pytest

from redactor.detection.engine import HybridDetector, suppress_d9_defined_labels
from redactor.detection.patterns import PatternDetector
from redactor.detection.structure import StructureDetector, collect_defined_term_labels
from redactor.models import Category, Source, TextSpan


@pytest.mark.parametrize('surface', ['Velnora Music', 'Music Store', 'Velnora Music Store'])
@pytest.mark.parametrize('plural', [False, True])
def test_defined_product_partial_hits_are_replaced_by_precise_company_proposals(surface, plural):
    text = ('“Velnora” means Velnora Inc. '
            '“Velnora Music Store” means a digital storefront. '
            f'Velnora Music Store{"s" if plural else ""} stream recordings.')
    start = text.rindex(surface)
    model_span = TextSpan(start=start, end=start + len(surface), text=surface,
                         category=Category.ORG, sources=[Source.NER], confidence=.9)
    model = SimpleNamespace(name='ner', detect=lambda _: [model_span])
    spans = HybridDetector([PatternDetector(), StructureDetector(), model]).detect(text)
    assert not any(s.text == surface for s in spans)
    assert [s.text for s in spans if s.text == 'Velnora'] == ['Velnora'] * 3
    assert all(s.category is Category.ORG and text[s.start:s.end] == s.text for s in spans)


def test_partial_label_suppression_is_scoped_to_the_actual_source_occurrence():
    text = ('“Velnora Music Store” means a storefront. '
            'Velnora Music is separately named here. Velnora Music Store is public.')
    a = text.index('Velnora Music is')
    b = text.rindex('Velnora Music Store')
    spans = [TextSpan(start=start, end=start + len('Velnora Music'), text='Velnora Music',
                      category=Category.ORG, sources=[Source.NER]) for start in [a, b]]
    kept = suppress_d9_defined_labels(spans, collect_defined_term_labels(text), text=text)
    assert [(s.start, s.end) for s in kept] == [(a, a + len('Velnora Music'))]


@pytest.mark.parametrize('source', [Source.STRUCTURE, Source.WATCHLIST, Source.SEARCH])
def test_deliberate_partial_label_selection_remains_reviewable(source):
    text = '“Velnora Music Store” means a storefront.'
    span = TextSpan(start=1, end=14, text='Velnora Music', category=Category.ORG, sources=[source])
    assert suppress_d9_defined_labels([span], collect_defined_term_labels(text), text=text) == [span]


def test_contact_identifiers_inside_defined_labels_are_still_proposed():
    text = '“Contact record person@example.com” means a private contact. Email: person@example.com.'
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    assert [(s.text, s.category) for s in spans if s.category is Category.EMAIL] == [
        ('person@example.com', Category.EMAIL), ('person@example.com', Category.EMAIL)]
