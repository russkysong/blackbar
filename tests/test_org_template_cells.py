"""Organization proposals must stop before an adjacent empty template cell."""
from types import SimpleNamespace

import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.patterns import PatternDetector, _shrink_org
from redactor.models import Category, Source, TextSpan


@pytest.mark.parametrize("cell", ["[*]", "[ ]", "[XXX]"])
def test_oversized_model_org_cannot_swallow_the_next_template_cell(cell):
    text = f"Velnora Inc.\t{cell} Corporation"
    exact = TextSpan(start=0, end=12, text="Velnora Inc.",
                     category=Category.ORG, sources=[Source.NER], confidence=.9)
    oversized = TextSpan(start=0, end=len(text), text=text,
                         category=Category.ORG, sources=[Source.NER], confidence=.9)
    model = SimpleNamespace(name="synthetic", detect=lambda _: [exact, oversized])
    spans = HybridDetector([PatternDetector(), model]).detect(text)
    assert [(s.start, s.end, s.text, s.category) for s in spans] == [
        (0, 12, "Velnora Inc.", Category.ORG)]


@pytest.mark.parametrize("text", [
    "Velnora\tTrading LLC",
    "Velnora Trading\nLLC",
    "Velnora Inc. Holdings LLC",
    "Velnora (Research) LLC",
    "Velnora Inc.\t[Research] Holdings LLC",
    "Velnora\t[*] Trading LLC",
])
def test_company_name_layout_without_a_template_cell_stays_intact(text):
    assert _shrink_org(text, 0, len(text)) == (0, len(text))


@pytest.mark.parametrize("qualifier", [
    "[X Research]", "[XX Research]", "[* Research]",
    "[X\nResearch]", "[*\r\nResearch]", "[X Research",
])
def test_marker_prefix_in_a_substantive_company_qualifier_stays_intact(qualifier):
    text = f"Velnora Inc.\t{qualifier} Holdings LLC"
    seed = TextSpan(start=0, end=len(text), text=text,
                    category=Category.ORG, sources=[Source.NER], confidence=.9)
    model = SimpleNamespace(name="synthetic", detect=lambda _: [seed])
    spans = HybridDetector([PatternDetector(), model]).detect(text)
    assert [(s.start, s.end, s.text) for s in spans] == [(0, len(text), text)]


def test_unclosed_template_cell_does_not_swallow_a_second_actual_company():
    text = "Velnora Inc.\t[*\nCorvenna Trading LLC"
    oversized = TextSpan(start=0, end=len(text), text=text,
                         category=Category.ORG, sources=[Source.NER], confidence=.9)
    model = SimpleNamespace(name="synthetic", detect=lambda _: [oversized])
    spans = HybridDetector([PatternDetector(), model]).detect(text)
    assert [(s.text, s.category) for s in spans] == [
        ("Velnora Inc.", Category.ORG), ("Corvenna Trading LLC", Category.ORG)]
    assert all(text[s.start:s.end] == s.text for s in spans)


@pytest.mark.parametrize("source", [Source.WATCHLIST, Source.SEARCH, Source.MANUAL])
def test_explicit_org_selection_keeps_the_entire_template_cell_range(source):
    text = "Velnora Inc.\t[*] Corporation"
    selected = TextSpan(start=0, end=len(text), text=text,
                        category=Category.ORG, sources=[source], confidence=1)
    detector = SimpleNamespace(name="explicit", detect=lambda _: [selected])
    spans = HybridDetector([PatternDetector(), detector]).detect(text)
    assert [(s.start, s.end, s.text) for s in spans] == [(0, len(text), text)]
