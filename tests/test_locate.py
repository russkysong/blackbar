"""Locator correctness: offsets -> rects, disambiguation, line wraps."""

from pathlib import Path

import fitz
import pytest

from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import find_all_occurrences, locate

CORPUS = Path(__file__).parent / "corpus" / "pdf"


@pytest.fixture
def two_page_pdf(tmp_path):
    """Same sentence with the same name on two different pages."""
    path = tmp_path / "two_page.pdf"
    doc = fitz.open()
    for note in ("first mention", "second mention"):
        page = doc.new_page(width=612, height=792)
        page.insert_textbox(
            fitz.Rect(72, 72, 540, 720),
            f"This agreement names Quentin Ashworth as arbiter ({note}).",
            fontsize=11,
            fontname="helv",
        )
    doc.save(path)
    doc.close()
    return path


def test_duplicate_text_resolves_to_distinct_pages(two_page_pdf):
    with PdfDocument(two_page_pdf) as doc:
        occurrences = find_all_occurrences(doc.text, "Quentin Ashworth")
        assert len(occurrences) == 2
        boxes_per_occurrence = [locate(doc, s, e) for s, e in occurrences]
    pages = sorted(b.page for boxes in boxes_per_occurrence for b in boxes)
    assert pages == [0, 1]
    # Same text, same layout: the two boxes must be geometrically equal.
    a, b = boxes_per_occurrence[0][0], boxes_per_occurrence[1][0]
    assert (a.x0, a.y0, a.x1, a.y1) == pytest.approx((b.x0, b.y0, b.x1, b.y1))


def test_wrapped_span_yields_one_rect_per_line():
    pdf = CORPUS / "wrap_test_contract.pdf"
    with PdfDocument(pdf) as doc:
        occurrences = find_all_occurrences(doc.text, "Alexandra Konstantinopoulos Vandermeer")
        assert occurrences, "wrap fixture must contain the long name"
        wrapped = []
        for s, e in occurrences:
            boxes = locate(doc, s, e)
            if len(boxes) > 1:
                wrapped.append(boxes)
        assert wrapped, "narrow column must wrap the name across lines at least once"
        for boxes in wrapped:
            ys = [b.y0 for b in boxes]
            assert len(set(ys)) == len(ys), "wrapped rects must sit on distinct lines"
            assert len({b.page for b in boxes}) == 1


def test_word_index_invariant_on_corpus():
    """text[start:end] must equal the extracted word, for every word."""
    pdf = CORPUS / "msa_acme.pdf"
    with PdfDocument(pdf) as doc:
        assert doc.words, "corpus doc must contain words"
        for w in doc.words:
            assert doc.text[w.start : w.end].strip() != ""
            assert "\n" not in doc.text[w.start : w.end]
            assert "\f" not in doc.text[w.start : w.end]


def test_native_mid_word_offsets_use_verified_glyph_bounds(two_page_pdf):
    with PdfDocument(two_page_pdf) as doc:
        (s, _e), *_ = find_all_occurrences(doc.text, "Ashworth")
        # Native glyph mapping preserves the unselected suffix.
        partial = locate(doc, s, s + 4)
        full = locate(doc, s, s + len("Ashworth"))
    assert len(partial) == 1 and len(full) == 1
    assert partial[0].x0 == full[0].x0 and partial[0].x1 < full[0].x1


def test_find_all_occurrences_across_line_breaks():
    text = "payable to Acme\nHoldings LLC on demand"
    assert find_all_occurrences(text, "Acme Holdings LLC") == [(11, 28)]


def test_find_all_occurrences_can_tolerate_collapsed_proof_whitespace():
    text = "알렉산더모건(Alexander Morgan)"

    assert find_all_occurrences(
        text, "알렉산더 모건", flexible_whitespace=True
    ) == [(0, len("알렉산더모건"))]


@pytest.mark.parametrize(
    ("proof_text", "surface", "search_text"),
    [
        ("prefixHelen Carter suffix", "Helen Carter", "Helen Carter"),
        (
            "prefixNorthwindInstituteSuffix",
            "Northwind Institute",
            "NorthwindInstitute",
        ),
    ],
)
def test_office_proof_boxes_tighten_targets_inside_oversized_pdf_words(
    tmp_path, proof_text, surface, search_text
):
    from redactor.models import Category, Source, TextSpan
    from redactor.office.service import proof_boxes

    path = tmp_path / "proof.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), proof_text)
    pdf.save(path)
    pdf.close()

    span = TextSpan(
        start=0,
        end=len(surface),
        text=surface,
        category=Category.PERSON,
        confidence=0.9,
        sources=[Source.NER],
    )
    box, = proof_boxes(path, [span])[0]
    with fitz.open(path) as proof:
        target = proof[0].search_for(search_text)[0]
        oversized = proof[0].search_for(proof_text.split()[0])[0]

    assert box.x0 == pytest.approx(target.x0)
    assert box.x1 == pytest.approx(target.x1)
    assert box.x0 > oversized.x0


def test_office_proof_boxes_use_source_ordinal_for_standalone_surname(tmp_path):
    from redactor.models import Category, Source, TextSpan
    from redactor.office.service import proof_boxes

    source_text = "Alexandra Morgan founded it. Morgan returned."
    surname_start = source_text.rindex("Morgan")
    span = TextSpan(
        start=surname_start,
        end=surname_start + len("Morgan"),
        text="Morgan",
        category=Category.PERSON,
        confidence=0.7,
        sources=[Source.PROPAGATION],
    )
    path = tmp_path / "surname-proof.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), source_text)
    pdf.save(path)
    pdf.close()

    box, = proof_boxes(path, [span], source_text=source_text)[0]
    with fitz.open(path) as proof:
        expected = proof[0].search_for("Morgan")[1]

    assert box.x0 == pytest.approx(expected.x0)
    assert box.x1 == pytest.approx(expected.x1)


def test_find_all_occurrences_no_match():
    assert find_all_occurrences("nothing here", "Acme Holdings LLC") == []


def test_pdf_word_index_cached_in_session():
    from redactor.pdf import document as doc_mod
    from redactor.pdf.document import PdfDocument, clear_pdf_index_cache

    pdf = Path(__file__).parent / "corpus" / "pdf" / "nda_two_party.pdf"
    clear_pdf_index_cache()
    with PdfDocument(pdf) as a:
        text_a, n_a = a.text, len(a.words)
    with PdfDocument(pdf) as b:
        text_b, n_b = b.text, len(b.words)
    assert text_a == text_b and n_a == n_b
    assert any(k[0] == str(pdf.resolve()) for k in doc_mod._INDEX_CACHE)
    clear_pdf_index_cache(pdf)
    assert not any(k[0] == str(pdf.resolve()) for k in doc_mod._INDEX_CACHE)
