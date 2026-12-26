import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.patterns import PatternDetector
from redactor.detection.structure import StructureDetector
from redactor.models import Category


@pytest.mark.parametrize('company', ['Velnora Limited', 'Velnora LLC', 'Velnora Inc.', 'Velnora GmbH'])
def test_company_after_jurisdiction_of_keeps_its_company_type(company):
    text = f'The filing requirements apply in each jurisdiction of {company}, and each subsidiary.'
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    assert any(s.text == company and s.category is Category.ORG for s in spans)
    assert not any(s.category is Category.JURISDICTION for s in spans)


@pytest.mark.parametrize('venue', ['New York', 'Red Bank', 'Tokyo District Court', 'Seoul Central District Court'])
def test_actual_named_venues_are_still_jurisdictions(venue):
    text = f'The exclusive jurisdiction of the {venue} shall apply.'
    spans = StructureDetector().detect(text)
    assert [(s.text, s.category) for s in spans] == [(venue, Category.JURISDICTION)]
