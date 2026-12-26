"""Explicit company definitions are names; legal and product definitions are not."""
import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.patterns import PatternDetector
from redactor.detection.structure import StructureDetector
from redactor.models import Category, Source


@pytest.mark.parametrize('verb', ['means', 'shall mean', 'MEANS'])
@pytest.mark.parametrize('quotes', [('"', '"'), ('“', '”')])
@pytest.mark.parametrize('company', ['Velnora Inc.', 'Velnora, Inc.', 'Velnora Holdings LLC'])
def test_defined_company_name_survives_d9_and_propagates(verb, quotes, company):
    left, right = quotes
    text = f'{left}Velnora{right} {verb} {company}, Velnora Europe Limited and/or its affiliates. Velnora pays. VELNORA confirms.'
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    aliases = [s for s in spans if s.text.casefold() == 'velnora']
    assert len(aliases) == 3
    assert all(s.category is Category.ORG and text[s.start:s.end] == s.text for s in aliases)
    assert Source.STRUCTURE in aliases[0].sources


def test_multiword_company_definition_retains_exact_alias_bounds():
    text = '“Velnora Audio” means Velnora Audio Inc. Velnora Audio shall deliver.'
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    assert [(s.text, s.category) for s in spans] == [
        ('Velnora Audio', Category.ORG), ('Velnora Audio Inc.', Category.ORG),
        ('Velnora Audio', Category.ORG)]


@pytest.mark.parametrize('text', [
    '“Benchmark” means initially the Term SOFR Rate. Benchmark shall apply.',
    '“Work Product” means all deliverables. Work Product remains public.',
    '“Parent” means Velnora Inc. Parent shall perform.',
    '“Velnora Platform” means Velnora Inc. software. Velnora Platform is available.',
    '“Velnora Store” means Velnora Music Store. Velnora Store is available.',
    '“Acquired Company” means Acquired Company LLC. Acquired Company shall perform.',
    '“Velnora” means initially a service supplied by Velnora Inc. Velnora is a service.',
])
def test_legal_role_and_product_definitions_do_not_become_company_names(text):
    assert not [s for s in HybridDetector([StructureDetector()]).detect(text)
                if s.category in {Category.PERSON, Category.ORG}]
