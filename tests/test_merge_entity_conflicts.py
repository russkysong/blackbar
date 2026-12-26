"""A conflicting type must not erase explicit evidence or borrow its confidence."""
from itertools import permutations
from types import SimpleNamespace

import pytest

from redactor.detection.engine import HybridDetector, calibrate_confidence, merge_spans
from redactor.detection.korean import KoreanDetector
from redactor.models import Category, Source, TextSpan


def span(text, category, source, confidence=.9, start=0):
    return TextSpan(start=start, end=start + len(text), text=text,
                    category=category, sources=[source], confidence=confidence)


@pytest.mark.parametrize('source', [Source.STRUCTURE, Source.WATCHLIST, Source.SEARCH])
def test_explicit_company_type_survives_model_person_conflict(source):
    company = span('새봄', Category.ORG, source, .96)
    person = span('새봄', Category.PERSON, Source.NER, .99)
    for inputs in permutations([company, person]):
        result = calibrate_confidence(merge_spans(list(inputs)))
        assert len(result) == 1
        assert result[0].category is Category.ORG
        assert result[0].confidence == .96
        assert result[0].sources == [source]


def test_conflicting_category_cannot_supply_confidence_or_corroboration():
    # Existing jurisdiction priority still wins, but ORG is not agreement.
    jurisdiction = span('Tokyo District Court', Category.JURISDICTION, Source.STRUCTURE, .75)
    company = span('Tokyo District Court', Category.ORG, Source.NER, .99)
    result = calibrate_confidence(merge_spans([jurisdiction, company]))
    assert len(result) == 1
    assert result[0].category is Category.JURISDICTION
    assert result[0].confidence == .75
    assert result[0].sources == [Source.STRUCTURE]


def test_same_type_still_combines_sources_and_confidence():
    company = span('Selvario', Category.ORG, Source.STRUCTURE, .75)
    model = span('Selvario', Category.ORG, Source.NER, .99)
    result = merge_spans([company, model])
    assert len(result) == 1
    assert result[0].confidence == .99
    assert set(result[0].sources) == {Source.STRUCTURE, Source.NER}


def test_checksum_identifier_priority_survives_explicit_phone_conflict():
    phone = span('021000021', Category.PHONE, Source.SEARCH, .99)
    bank = span('021000021', Category.BANK, Source.REGEX, .98)
    result = merge_spans([phone, bank])
    assert len(result) == 1
    assert result[0].category is Category.BANK
    assert result[0].sources == [Source.REGEX]
    assert result[0].confidence == .98


def test_contained_wrong_type_does_not_corroborate_the_container():
    company = span('Selvario Holdings', Category.ORG, Source.NER, .65)
    person = span('Selvario', Category.PERSON, Source.STRUCTURE, .99)
    result = calibrate_confidence(merge_spans([company, person]))
    assert len(result) == 1
    assert result[0].text == 'Selvario Holdings'
    assert result[0].category is Category.ORG
    assert result[0].confidence == .65
    assert result[0].sources == [Source.NER]


def test_defined_company_aliases_keep_their_type_at_repeated_model_hits():
    text = '주식회사 누리온(이하 “누리온”)은 공급한다. 누리온의 의무와 누리온의 권리.'
    start = text.index('누리온', text.index('”'))
    model = SimpleNamespace(name='gliner', profile='entities', detect=lambda _: [
        span('누리온', Category.PERSON, Source.NER, .99, start)])
    result = HybridDetector([KoreanDetector(), model]).detect(text)
    assert [s.text for s in result if s.category is Category.ORG].count('누리온') == 3
    assert not any(s.category is Category.PERSON for s in result)


def test_explicit_person_context_still_beats_model_company_type():
    text = 'Contact: Julian Banks. Deliver a copy to Julian Banks.'
    person = span('Julian Banks', Category.PERSON, Source.STRUCTURE, .9, 9)
    company = span('Julian Banks', Category.ORG, Source.NER, .99, 9)
    detector = SimpleNamespace(name='synthetic', detect=lambda _: [person, company])
    result = HybridDetector([detector]).detect(text)
    assert [(s.text, s.category) for s in result] == [
        ('Julian Banks', Category.PERSON), ('Julian Banks', Category.PERSON)]
    assert result[0].sources == [Source.STRUCTURE]


def test_neutral_watchlist_hit_still_supplies_user_match_evidence():
    from redactor.detection.sensitivity import assign_sensitivity
    from redactor.detection.watchlist import watchlist_spans
    from redactor.models import Sensitivity

    model = span('Selvario', Category.PERSON, Source.NER, .6)
    result = assign_sensitivity(merge_spans([model, *watchlist_spans('Selvario', ['Selvario'])]))
    assert len(result) == 1
    assert result[0].category is Category.PERSON
    assert Source.WATCHLIST in result[0].sources
    assert result[0].sensitivity is Sensitivity.MEDIUM
