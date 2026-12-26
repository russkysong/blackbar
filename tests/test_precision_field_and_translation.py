import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector
from redactor.detection.patterns import PatternDetector
from redactor.models import Category


@pytest.mark.parametrize('gap', ['\n', '\t\t'])
def test_blank_name_field_does_not_capture_the_following_account_number_label(gap):
    text = f'Dealer Name:{gap}Account Number: 123456789'
    spans = HybridDetector([PatternDetector()]).detect(text)
    assert not [s for s in spans if s.category is Category.PERSON]
    assert any(s.text == '123456789' and s.category is Category.ID for s in spans)


def test_account_number_field_does_not_consume_the_preceding_actual_name():
    text = 'Contact: Theodore Vance\tAccount Number: 123456789'
    spans = HybridDetector([PatternDetector()]).detect(text)
    assert [(s.text, s.category) for s in spans if s.category is Category.PERSON] == [
        ('Theodore Vance', Category.PERSON)]


@pytest.mark.parametrize('apostrophe', ["'", '’'])
@pytest.mark.parametrize('reverse', [False, True])
def test_possessive_annual_report_translation_is_not_a_bilingual_person(apostrophe, reverse):
    latin = f'Company{apostrophe}s Annual Report'
    gloss = f'{latin} (회사의 연말 보고서)' if reverse else f'회사의 연말 보고서 ({latin})'
    text = f'다음 {gloss}를 검토한다. 회사의 연말 보고서를 제출한다.'
    assert not [s for s in HybridDetector([KoreanDetector()]).detect(text)
                if s.category is Category.PERSON]


def test_explicit_person_field_keeps_its_bilingual_evidence():
    text = '성명: 회사 (Company’s Annual Report)'
    spans = HybridDetector([KoreanDetector()]).detect(text)
    assert {'회사', 'Company’s Annual Report'} <= {
        s.text for s in spans if s.category is Category.PERSON}


@pytest.mark.parametrize('apostrophe', ["'", '’'])
@pytest.mark.parametrize('reverse', [False, True])
def test_personal_apostrophe_preserves_both_bilingual_name_surfaces(apostrophe, reverse):
    latin = f'Liam O{apostrophe}Connor'
    text = f'{latin} (김민준)' if reverse else f'김민준 ({latin})'
    spans = HybridDetector([KoreanDetector()]).detect(text)
    assert {'김민준', latin} <= {s.text for s in spans if s.category is Category.PERSON}
    assert all(text[s.start:s.end] == s.text for s in spans)
