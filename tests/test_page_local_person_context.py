"""Page separators must bound both match geometry and person evidence."""
import pytest

from redactor.detection.watchlist import find_term_occurrences
from redactor.detection.unicode_fold import fold_for_detection, remap_spans
from redactor.models import Category, Source, TextSpan
from test_korean_name_table_context import detect


@pytest.mark.parametrize('prefix', ['', 'Ａ '])
def test_term_match_never_combines_words_from_different_pages(prefix):
    text = prefix + 'Helen\fCarter. Helen Carter.'
    start = text.rindex('Helen Carter')
    assert find_term_occurrences(text, 'Helen Carter') == [(start, start + 12)]


@pytest.mark.parametrize('prefix', ['', 'Ａ '])
def test_remapping_rejects_a_page_crossing_even_without_other_unicode_changes(prefix):
    text = prefix + 'Helen\fCarter'
    folded, offsets = fold_for_detection(text)
    start = folded.index('Helen')
    span = TextSpan(start=start, end=len(folded), text=folded[start:],
                    category=Category.PERSON, sources=[Source.NER])
    assert remap_spans([span], offsets, text) == []


@pytest.mark.parametrize('text', [
    '성명\n\f정확한\n설명을 제공한다.',
    '정확한\n\f 변호사라는 단어는 다음 쪽에 있다.',
    'Name:\n\f정확한\n설명을 제공한다.',
    '정확한\n\f signed is on another page.',
])
def test_previous_or_following_page_cannot_supply_person_evidence(text):
    assert detect(text, '정확한') == []
