"""OCR engine: word boxes, confidence, coordinate scaling."""

from pathlib import Path

import re
import fitz
import pytest

from redactor.ocr import engine as ocr_engine
from redactor.ocr.engine import (
    OcrError,
    OcrWord,
    _contrast_stretch_gray,
    ocr_page,
    ocr_text,
    tesseract_available,
)

pytestmark = pytest.mark.skipif(
    not tesseract_available(), reason="tesseract not available"
)

CORPUS = Path(__file__).parent / "corpus" / "pdf"


def _word(confidence: float) -> OcrWord:
    return OcrWord("text", 0, 0, 10, 10, confidence)


def test_auto_ocr_maps_korean_script_to_installed_korean_model():
    assert ocr_engine.script_to_ocr_lang("Korean", {"eng", "kor", "osd"}) == "kor"


def test_korean_ocr_uses_uniform_text_block_segmentation():
    assert ocr_engine.ocr_psm_for_lang("kor") == "6"
    assert ocr_engine.ocr_psm_for_lang("eng") == "3"


def test_auto_ocr_refuses_korean_without_korean_language_data():
    with pytest.raises(OcrError, match="Korean.*kor"):
        ocr_engine.script_to_ocr_lang("Korean", {"eng", "osd"})


def test_ocr_quality_rejects_low_confidence_words():
    assert not ocr_engine.ocr_quality_ok(
        [_word(0.12), _word(0.28), _word(0.34)], minimum=0.50
    )
    assert ocr_engine.ocr_quality_ok(
        [_word(0.72), _word(0.91), _word(0.96)], minimum=0.50
    )


def test_default_ocr_language_is_auto():
    from redactor.config import Settings

    assert Settings().ocr_lang == "auto"


def test_scanned_document_reuses_first_page_language(monkeypatch, tmp_path):
    """A low-confidence OSD guess on page 2 must not change document language."""
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"cache-key-only")
    pages = [type("Page", (), {"number": number})() for number in (0, 1)]
    shared: list[int] = []
    used: list[str | None] = []

    ocr_engine._PAGE_CACHE.clear()
    ocr_engine._DOCUMENT_LANG_CACHE.clear()
    monkeypatch.setattr(
        ocr_engine,
        "_ocr_page_auto_shared",
        lambda page: (shared.append(page.number) or "kor", []),
    )
    monkeypatch.setattr(
        ocr_engine,
        "ocr_page",
        lambda _page, lang=None: used.append(lang) or [],
    )

    ocr_engine.ocr_page_cached(pdf, pages[0])
    ocr_engine.ocr_page_cached(pdf, pages[1])

    assert shared == [0]  # OSD+OCR shared pixmap only on first auto page
    assert used == ["kor"]  # later pages reuse cached lang via ocr_page


def test_adjacent_korean_ocr_glyphs_join_without_inventing_word_spaces():
    from redactor.pdf.document import _join_adjacent_ocr_hangul

    assert _join_adjacent_ocr_hangul("송", "영", 4.1, 0.9, 0.9)
    assert not _join_adjacent_ocr_hangul("과", "송", 6.7, 0.9, 0.9)
    assert not _join_adjacent_ocr_hangul("A", "B", 2.0, 0.9, 0.9)
    assert not _join_adjacent_ocr_hangul("송", "영", 4.1, 1.0, 1.0)


def _rasterize_page(src: Path, page_no: int, out: Path, dpi: int = 200) -> None:
    """Make an image-only PDF from one page of a text PDF (a 'scan')."""
    src_doc = fitz.open(src)
    pix = src_doc[page_no].get_pixmap(dpi=dpi)
    rect = src_doc[page_no].rect
    src_doc.close()
    out_doc = fitz.open()
    page = out_doc.new_page(width=rect.width, height=rect.height)
    page.insert_image(rect, pixmap=pix)
    out_doc.save(out)
    out_doc.close()


@pytest.fixture(scope="module")
def scanned_pdf(tmp_path_factory):
    out = tmp_path_factory.mktemp("scan") / "scanned.pdf"
    _rasterize_page(CORPUS / "nda_two_party.pdf", 0, out)
    return out


def test_scanned_fixture_has_no_text_layer(scanned_pdf):
    doc = fitz.open(scanned_pdf)
    assert doc[0].get_text().strip() == ""
    doc.close()


def test_ocr_finds_words_with_boxes_and_confidence(scanned_pdf):
    doc = fitz.open(scanned_pdf)
    words = ocr_page(doc[0])
    page_rect = doc[0].rect
    doc.close()
    assert len(words) > 50
    texts = [w.text for w in words]
    assert "Caldera" in texts and "Robotics" in texts
    for w in words:
        assert 0 <= w.x0 < w.x1 <= page_rect.width + 1
        assert 0 <= w.y0 < w.y1 <= page_rect.height + 1
        assert 0.0 <= w.confidence <= 1.0


def test_ocr_boxes_align_with_source_layout(scanned_pdf):
    """The OCR box for a known word must sit where the text PDF drew it."""
    src = fitz.open(CORPUS / "nda_two_party.pdf")
    src_hits = src[0].search_for("Caldera")
    src.close()
    assert src_hits

    doc = fitz.open(scanned_pdf)
    words = ocr_page(doc[0])
    doc.close()
    ocr_hit = next(w for w in words if w.text.startswith("Caldera"))
    # centers within ~5pt — rasterize→OCR roundtrip tolerance
    src_cx = (src_hits[0].x0 + src_hits[0].x1) / 2
    src_cy = (src_hits[0].y0 + src_hits[0].y1) / 2
    ocr_cx = (ocr_hit.x0 + ocr_hit.x1) / 2
    ocr_cy = (ocr_hit.y0 + ocr_hit.y1) / 2
    assert abs(ocr_cx - src_cx) < 5 and abs(ocr_cy - src_cy) < 5


def test_ocr_text_roundtrip(scanned_pdf):
    doc = fitz.open(scanned_pdf)
    text = ocr_text(doc[0])
    doc.close()
    assert "MUTUAL" in text and "Nimbus" in text


def test_contrast_stretch_expands_faded_gray_range():
    stretched = _contrast_stretch_gray(bytes([100, 125, 150]))
    assert stretched == bytes([0, 127, 255])
    assert _contrast_stretch_gray(bytes([120, 121])) == bytes([120, 121])
    # LUT path must match the prior per-pixel formula on larger buffers.
    samples = bytes(range(40, 220)) * 50
    lo, hi = min(samples), max(samples)
    naive = bytes((b - lo) * 255 // (hi - lo) for b in samples)
    assert _contrast_stretch_gray(samples) == naive


# --- full scanned-document flow (Stage 2-3) ---------------------------------


def _rasterize_all(src: Path, out: Path, dpi: int = 200) -> None:
    src_doc = fitz.open(src)
    out_doc = fitz.open()
    for page in src_doc:
        pix = page.get_pixmap(dpi=dpi)
        new = out_doc.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(page.rect, pixmap=pix)
    src_doc.close()
    out_doc.save(out)
    out_doc.close()


@pytest.fixture(scope="module")
def scanned_nda(tmp_path_factory):
    out = tmp_path_factory.mktemp("scanall") / "nda_scanned.pdf"
    _rasterize_all(CORPUS / "nda_two_party.pdf", out)
    return out


@pytest.fixture()
def store_with_scan(tmp_path, scanned_nda):
    from redactor.session.store import SessionStore

    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document("nda_scanned.pdf", scanned_nda.read_bytes())
    return store, doc_id


def _accept_all(store, doc_id):
    from redactor.models import ProposalStatus

    with store.lock(doc_id):
        state = store.load(doc_id)
        state.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED})
            for p in state.proposals
        ]
        store.save(doc_id, state)
        return state


def test_scanned_detection_via_ocr(store_with_scan):
    import redactor.service as service
    from redactor.models import Source

    store, doc_id = store_with_scan
    state = store.load(doc_id)
    assert len(state.meta.scanned_pages) == 3  # all pages image-only

    service.run_detection(store, doc_id, mode="deterministic")
    state = store.load(doc_id)
    assert state.detection.error is None
    surfaces = {p.span.text for p in state.proposals if p.span}
    assert "Caldera Robotics Corp." in surfaces
    assert "Nimbus Ventures LP" in surfaces
    assert any("Raghunathan" in s for s in surfaces)
    # OCR provenance: source tag + scaled confidence + boxes present
    ocr_spans = [
        p for p in state.proposals if p.span and Source.OCR in p.span.sources
    ]
    assert ocr_spans and all(p.span.confidence < 1.0 for p in ocr_spans)
    assert all(p.boxes for p in state.proposals)
    assert all(sp.ocr_used for sp in store.load(doc_id).meta.scanned_pages)


def test_scanned_export_blocked_until_detection_ocrs(store_with_scan):
    import redactor.service as service

    store, doc_id = store_with_scan
    with pytest.raises(service.ExportRefused) as exc:
        service.export_document(store, doc_id)
    assert exc.value.code == "scanned_pages"


def test_scanned_export_box_mode_re_ocr_clean(store_with_scan):
    """Detection must propose Nimbus Ventures LP before accept-all/export.

    A missing target is a failed detection check, not a clean export.
    """
    import redactor.service as service
    from redactor.pdf.redact import verify_ocr_pages

    store, doc_id = store_with_scan
    service.run_detection(store, doc_id, mode="deterministic")
    state = store.load(doc_id)
    surfaces = {p.span.text for p in state.proposals if p.span}
    assert "Nimbus Ventures LP" in surfaces
    _accept_all(store, doc_id)
    out, manifest_path, result = service.export_document(store, doc_id, mode="box")
    assert result.safe  # includes the internal re-OCR check

    # independent re-check + negatives survive
    check = verify_ocr_pages(
        out, [0, 1, 2], ["Caldera Robotics Corp.", "Nimbus Ventures LP"]
    )
    assert check.safe, check.leaks
    doc = fitz.open(out)
    page0 = ocr_text(doc[0])
    doc.close()
    assert "NON-DISCLOSURE" in page0  # boilerplate not carpet-bombed


def test_scanned_nimbus_removed_when_boxes_cover_glyphs(scanned_nda, tmp_path):
    """Independently supplied boxes remove Nimbus; public boilerplate remains.

    This does not substitute for detection finding the span.
    """
    from redactor.pdf.document import PdfDocument, clear_pdf_index_cache
    from redactor.pdf.locate import find_all_occurrences, locate
    from redactor.pdf.redact import apply_redactions, verify_ocr_pages

    clear_pdf_index_cache()
    with PdfDocument(scanned_nda, ocr=True) as doc:
        hits = find_all_occurrences(doc.text, "Nimbus Ventures LP")
        assert hits, doc.text
        boxes = [box for hit in hits for box in locate(doc, *hit)]
    out = tmp_path / "nimbus-covered.pdf"
    apply_redactions(scanned_nda, boxes, out)
    check = verify_ocr_pages(out, [0, 1, 2], ["Nimbus Ventures LP"])
    assert check.safe, check.leaks
    exported = fitz.open(out)
    try:
        assert "NON-DISCLOSURE" in ocr_text(exported[0])
    finally:
        exported.close()
    clear_pdf_index_cache()


def test_scanned_export_misplaced_nimbus_box_destroys_artifact(store_with_scan):
    """Incorrect boxes refuse export, delete the artifact, and block download."""
    import redactor.service as service
    from redactor.pdf.document import PdfDocument
    from redactor.models import (
        Category,
        Proposal,
        ProposalStatus,
        RedactionBox,
        Source,
        TextSpan,
    )

    store, doc_id = store_with_scan
    service.run_detection(store, doc_id, mode="deterministic")
    with PdfDocument(store.original_pdf(doc_id), ocr=True) as pdoc:
        starts = [m.start() for m in re.finditer("Nimbus Ventures LP", pdoc.text)]
    assert starts
    with store.lock(doc_id):
        state = store.load(doc_id)
        state.proposals = [
            Proposal(
                id=f"nimbus-miss-{start}",
                span=TextSpan(
                    start=start,
                    end=start + 18,
                    text="Nimbus Ventures LP",
                    category=Category.ORG,
                    confidence=0.9,
                    sources=[Source.OCR],
                ),
                boxes=[RedactionBox(page=0, x0=0, y0=0, x1=1, y1=1)],
                status=ProposalStatus.ACCEPTED,
            )
            for start in starts
        ]
        store.save(doc_id, state)
    out_path = store.redacted_pdf(doc_id)
    with pytest.raises(service.ExportRefused) as exc:
        service.export_document(store, doc_id, mode="box")
    assert exc.value.code == "unreviewed_text"
    assert any("Nimbus" in leak for leak in exc.value.leaks), exc.value.leaks
    assert not out_path.exists()


SCANNED_CORPUS = Path(__file__).parent / "corpus" / "scanned"


@pytest.mark.skipif(
    not (SCANNED_CORPUS / "nda_two_party_scanned.gt.json").exists(),
    reason="scanned corpus missing",
)
def test_scanned_corpus_recall_gate():
    """OCR + deterministic detection on the rasterized corpus: recall >= 0.85,
    precision >= 0.70 (measured 1.000 / 0.792 at gate-setting time)."""
    from redactor.detection.engine import build_engine
    from redactor.evaluation import evaluate_corpus

    engine = build_engine("deterministic")
    result = evaluate_corpus(SCANNED_CORPUS, engine)
    assert result.recall >= 0.85, f"scanned recall {result.recall:.3f} < 0.85"
    assert result.precision >= 0.70, f"scanned precision {result.precision:.3f} < 0.70"


def test_re_ocr_verifier_catches_unredacted_leak(scanned_nda):
    from redactor.pdf.redact import verify_ocr_pages

    check = verify_ocr_pages(scanned_nda, [0], ["Caldera Robotics Corp."])
    assert not check.safe
    assert check.leaks


def test_eval_matches_gt_when_ocr_strips_diacritics():
    """OCR often drops accents (Tomás → Tomas); gold still uses the true form.

    Category-strict eval must credit the ASCII OCR surface against an accented
    GT needle — otherwise a correct person hit is scored as a false positive
    and the GT occurrence vanishes from recall entirely.
    """
    from redactor.evaluation import evaluate_doc
    from redactor.models import Category, Source, TextSpan

    text = "Yours sincerely,\nTomas Herrera-Quinn\nChief People Officer\n"
    start = text.index("Tomas Herrera-Quinn")
    end = start + len("Tomas Herrera-Quinn")
    detected = [
        TextSpan(
            start=start,
            end=end,
            text="Tomas Herrera-Quinn",
            category=Category.PERSON,
            confidence=0.9,
            sources=[Source.NER],
        )
    ]
    gt = {
        "spans": [{"text": "Tomás Herrera-Quinn", "category": "person"}],
        "negatives": ["Chief People Officer"],
    }
    result = evaluate_doc(Path("synthetic_ocr.pdf"), gt, detected, text)
    assert result.total == 1
    assert result.caught == 1
    assert result.false_positives == 0
    assert result.negatives_hit == []


def test_parallel_ocr_collects_pages(monkeypatch, tmp_path):
    """Multi-page OCR uses the worker pool path without breaking page order."""
    import fitz
    from redactor.config import Settings, get_settings
    from redactor.ocr.engine import OcrWord
    from redactor.pdf import document as doc_mod
    from redactor.pdf.document import PdfDocument, clear_pdf_index_cache

    pdf = tmp_path / "scan.pdf"
    doc = fitz.open()
    for _ in range(3):
        doc.new_page()
    doc.save(pdf)
    doc.close()

    calls: list[int] = []

    def fake_ocr_page_number(pdf_path, page_no):
        calls.append(page_no)
        return page_no, [OcrWord(f"W{page_no}", 10, 10, 40, 20, 0.9, block=0, line=0)], None

    monkeypatch.setattr(doc_mod, "_ocr_page_number", fake_ocr_page_number)
    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=3, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    with PdfDocument(pdf, ocr=True) as pdoc:
        assert pdoc.ocr_pages == {0, 1, 2}
        assert "W0" in pdoc.text and "W2" in pdoc.text
    assert sorted(calls) == [0, 1, 2]
    get_settings.cache_clear()


def test_low_quality_ocr_page_does_not_abort_document(monkeypatch, tmp_path):
    """A single unreadable scan must not raise out of PdfDocument."""
    import fitz
    from redactor.config import Settings, get_settings
    from redactor.ocr.engine import OcrError, OcrWord
    from redactor.pdf.document import PdfDocument, clear_pdf_index_cache

    pdf = tmp_path / "scan.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.new_page()
    doc.save(pdf)
    doc.close()

    def fake_ocr(_path, page):
        if page.number == 1:
            raise OcrError(
                "OCR quality is too low to detect safely (language jpn, "
                "median confidence 32%)."
            )
        return [OcrWord("Hello", 72, 72, 140, 88, 0.9)]

    monkeypatch.setattr("redactor.ocr.engine.tesseract_available", lambda: True)
    monkeypatch.setattr("redactor.ocr.engine.ocr_page_cached", fake_ocr)
    get_settings.cache_clear()
    monkeypatch.setattr(
        "redactor.config.get_settings",
        lambda: Settings(ocr_enabled=True, ocr_max_workers=2, scanned_page_min_chars=24),
    )
    clear_pdf_index_cache()
    with PdfDocument(pdf, ocr=True) as pdoc:
        assert "Hello" in pdoc.text
        assert 1 not in pdoc.ocr_pages
    get_settings.cache_clear()
