"""D9 defined-term suppression tests."""

from redactor.detection.engine import suppress_d9_defined_labels
from redactor.detection.structure import collect_defined_term_labels
from redactor.models import Category, Source, TextSpan


def test_collect_defined_term_labels_from_means_clause():
    text = '"Work Product" means all deliverables under this Agreement.'
    labels = collect_defined_term_labels(text)
    assert "Work Product" in labels


def test_collect_defined_term_labels_curly_quotes_and_jargon():
    """Credit-agreement definitions use curly quotes and coined jargon."""
    text = (
        "“Benchmark” means, initially, the Term SOFR Rate. "
        '"SOFR" means the secured overnight financing rate.'
    )
    labels = collect_defined_term_labels(text)
    assert "Benchmark" in labels
    assert "SOFR" in labels


def test_d9_suppresses_ner_hit_on_defined_label():
    text = '"Confidential Information" means any non-public data.'
    labels = collect_defined_term_labels(text)
    ner_hit = TextSpan(
        start=1,
        end=24,
        text="Confidential Information",
        category=Category.OTHER,
        confidence=0.9,
        sources=[Source.NER],
    )
    kept = suppress_d9_defined_labels([ner_hit], labels)
    assert kept == []


def test_d9_keeps_structure_party_alias():
    text = 'Acme Holdings LLC ("Acme") shall perform the Services.'
    labels = collect_defined_term_labels(text)
    party = TextSpan(
        start=0,
        end=18,
        text="Acme Holdings LLC",
        category=Category.ORG,
        confidence=0.9,
        sources=[Source.STRUCTURE],
    )
    kept = suppress_d9_defined_labels([party], labels)
    assert len(kept) == 1


def test_d9_suppresses_wrapped_label_and_plural():
    """HTML line-wraps inside a quoted term, and NER often emits the plural."""
    text = (
        '“Benchmark Replacement” means the successor rate. '
        '"Swingline Loan" means a loan made by the Swingline Lender.'
    )
    labels = collect_defined_term_labels(text)
    wrapped = TextSpan(
        start=0,
        end=22,
        text="Benchmark\nReplacement",
        category=Category.ORG,
        confidence=0.85,
        sources=[Source.NER],
    )
    plural = TextSpan(
        start=80,
        end=95,
        text="Swingline Loans",
        category=Category.ORG,
        confidence=0.85,
        sources=[Source.NER],
    )
    assert suppress_d9_defined_labels([wrapped, plural], labels) == []


def test_d9_keeps_named_org_and_manual_watchlist():
    """Defined-term status does not drop a legal-form org or a watchlist hit."""
    text = (
        '“Benchmark” means the Term SOFR Rate. '
        "ING BANK N.V. is a Lender. "
        "JPMorgan Chase Bank, N.A. is the Administrative Agent."
    )
    labels = collect_defined_term_labels(text)
    assert "Benchmark" in labels
    ing = TextSpan(
        start=text.index("ING BANK N.V."),
        end=text.index("ING BANK N.V.") + len("ING BANK N.V."),
        text="ING BANK N.V.",
        category=Category.ORG,
        confidence=0.85,
        sources=[Source.NER],
    )
    jpm = TextSpan(
        start=text.index("JPMorgan Chase Bank, N.A."),
        end=text.index("JPMorgan Chase Bank, N.A.") + len("JPMorgan Chase Bank, N.A."),
        text="JPMorgan Chase Bank, N.A.",
        category=Category.ORG,
        confidence=0.9,
        sources=[Source.REGEX],
    )
    bench = TextSpan(
        start=1,
        end=10,
        text="Benchmark",
        category=Category.ORG,
        confidence=0.85,
        sources=[Source.NER],
    )
    manual = TextSpan(
        start=1,
        end=10,
        text="Benchmark",
        category=Category.ORG,
        confidence=1.0,
        sources=[Source.WATCHLIST],
    )
    kept = suppress_d9_defined_labels([ing, jpm, bench, manual], labels)
    texts = [s.text for s in kept]
    assert "ING BANK N.V." in texts
    assert "JPMorgan Chase Bank, N.A." in texts
    assert "Benchmark" in texts  # watchlist only
    assert sum(1 for s in kept if s.text == "Benchmark") == 1
    kept_ing = next(s for s in kept if s.text == "ING BANK N.V.")
    assert kept_ing.start == ing.start and kept_ing.end == ing.end
    assert text[kept_ing.start : kept_ing.end] == kept_ing.text


def test_d9_does_not_suppress_given_name_person():
    text = '"Parent" means Gilead Sciences, Inc. Theodore Vance signed.'
    labels = collect_defined_term_labels(text)
    assert "Parent" in labels
    parent = TextSpan(
        start=1,
        end=7,
        text="Parent",
        category=Category.PERSON,
        confidence=0.8,
        sources=[Source.NER],
    )
    vance = TextSpan(
        start=text.index("Theodore Vance"),
        end=text.index("Theodore Vance") + len("Theodore Vance"),
        text="Theodore Vance",
        category=Category.PERSON,
        confidence=0.85,
        sources=[Source.NER],
    )
    kept = suppress_d9_defined_labels([parent, vance], labels)
    texts = [s.text for s in kept]
    assert "Theodore Vance" in texts
    assert "Parent" not in texts
    kept_vance = next(s for s in kept if s.text == "Theodore Vance")
    assert text[kept_vance.start : kept_vance.end] == "Theodore Vance"
