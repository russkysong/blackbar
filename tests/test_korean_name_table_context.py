"""An explicitly labeled name column supplies person context without changing offsets."""
from types import SimpleNamespace

import pytest

from redactor.detection.engine import HybridDetector
from redactor.detection.gliner import GlinerDetector
from redactor.models import Category


def detect(text, name):
    start = text.index(name)
    detector = GlinerDetector.__new__(GlinerDetector)
    detector.profile, detector.threshold = 'entities', .5
    detector.model = SimpleNamespace(predict_entities=lambda *a, **kw: [
        dict(start=start, end=start + len(name), label='person', score=.9)])
    return HybridDetector([detector]).detect(text)


@pytest.mark.parametrize('name', ['김도한', '정세한', '김도 한', '김 도한'])
@pytest.mark.parametrize('heading', ['성명', '의원명', '위원명'])
def test_numbered_name_column_keeps_complete_korean_names(heading, name):
    text = f'명단\n연번\n{heading}\n소속\n1\n{name}\n감사팀'
    spans = detect(text, name)
    assert [(s.text, s.category) for s in spans] == [(name, Category.PERSON)]
    assert text[spans[0].start:spans[0].end] == name


@pytest.mark.parametrize('name', ['김도 한', '김 도한'])
def test_explicit_name_field_keeps_internal_whitespace(name):
    text = f'성명: {name}'
    assert [s.text for s in detect(text, name)] == [name]


def test_crlf_name_table_keeps_the_same_person_evidence():
    text = '명단\r\n연번\r\n성명\r\n소속\r\n1\r\n김도한\r\n감사팀'
    assert [s.text for s in detect(text, '김도한')] == ['김도한']


@pytest.mark.parametrize('text', [
    '1\n정확한\n설명을 제공한다.',
    '명단\n연번\n항목명\n소속\n1\n정확한\n설명을 제공한다.',
    '명단\n연번\n성명\n소속\f1\n정확한\n설명을 제공한다.',
    '명단\n연번\n성명\n소속\n\n1\n정확한\n설명을 제공한다.',
    '명단\n연번\n성명\n소속\n \n1\n정확한\n설명을 제공한다.',
    '명단\r\n연번\r\n성명\r\n소속\r\n \r\n1\r\n정확한\r\n설명을 제공한다.',
    '명단\n성명\n소속\n\f1\n정확한\n설명을 제공한다.',
])
def test_numbered_prose_or_previous_table_does_not_supply_name_context(text):
    assert detect(text, '정확한') == []


def test_name_column_does_not_join_separate_lines_into_a_person():
    text = '명단\n성명\n소속\n1\n김\n도한\n감사팀'
    assert detect(text, '김\n도한') == []


def test_explicit_name_field_does_not_enable_the_new_compaction_across_lines():
    text = '성명: 김\n도한'
    assert detect(text, '김\n도한') == []


def test_unicode_folding_keeps_real_page_boundaries_and_source_offsets():
    from redactor.detection.unicode_fold import fold_for_detection

    folded, offsets = fold_for_detection('Ａ\fＢ')
    assert folded == 'A\fB'
    assert offsets == [0, 1, 2]
