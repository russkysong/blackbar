from types import SimpleNamespace

import pytest

from redactor.detection.gliner import GlinerDetector


def detect(surface, label='address', profile='entities'):
    text = 'Notices: ' + surface
    detector = GlinerDetector.__new__(GlinerDetector)
    detector.profile, detector.threshold = profile, .5
    detector.model = SimpleNamespace(predict_entities=lambda *a, **k: [
        dict(start=9, end=len(text), label=label, score=.99)])
    return detector.detect(text)


@pytest.mark.parametrize('surface', ['address', 'postal address', '[Address]', '[Address]\t[Address', '[]'])
def test_address_field_labels_and_blank_placeholders_are_not_private_values(surface):
    assert detect(surface) == []


@pytest.mark.parametrize('surface', [
    'email address', 'email addresses', 'E-MAIL ADDRESS',
    'e mail addresses', '[Email Address]',
])
def test_electronic_address_labels_are_not_postal_address_values(surface):
    assert detect(surface) == []


@pytest.mark.parametrize('surface', [
    '18 Maple Lane, Bristol', 'PO Box 37', 'Address Street 4', 'Maple Avenue',
    '서울특별시 강남구 학동로 421', '42 Email Street', 'Mail Road',
    'Email Address Street', 'Email address: 18 Maple Lane, Bristol',
    'email@address', 'email.address',
])
def test_substantive_address_values_are_not_dropped_by_the_label_guard(surface):
    assert [s.text for s in detect(surface)] == [surface]


def test_actual_email_values_keep_their_email_category():
    from redactor.models import Category

    spans = detect('helena.vossberg@example.org', label='email address', profile='general')
    assert [(s.text, s.category) for s in spans] == [
        ('helena.vossberg@example.org', Category.EMAIL)]


def test_explicit_electronic_address_label_selection_remains_reviewable():
    from redactor.detection.engine import HybridDetector
    from redactor.detection.watchlist import watchlist_spans
    from redactor.models import Source

    watchlist = SimpleNamespace(name='watchlist', detect=lambda text: watchlist_spans(text, ['email addresses']))
    spans = HybridDetector([watchlist]).detect(
        'The phrase email addresses is selected explicitly.')
    assert len(spans) == 1
    assert spans[0].text == 'email addresses'
    assert Source.WATCHLIST in spans[0].sources
