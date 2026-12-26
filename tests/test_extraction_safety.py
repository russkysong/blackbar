"""The extraction-safety gate: 100% of corpus docs must redact clean.

For every labeled corpus PDF: take the ground-truth span texts (detection
quality is not under test here — Stage 3/4 own that), locate every
occurrence, burn the redactions, then verify with independent extractors
that nothing sensitive survives — while the non-sensitive negatives do.
"""

import json
from pathlib import Path

import fitz
import pytest

from redactor.models import RedactionBox
from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import find_all_occurrences, locate
from redactor.pdf.redact import _normalize, apply_redactions, verify_absent

CORPUS = Path(__file__).parent / "corpus" / "pdf"
GT_FILES = sorted(CORPUS.glob("*.gt.json"))

assert GT_FILES, "labeled corpus missing"


def _redact_everything(pdf_path: Path, gt: dict, out_path: Path) -> int:
    boxes = []
    with PdfDocument(pdf_path) as doc:
        for span in gt["spans"]:
            occurrences = find_all_occurrences(doc.text, span["text"])
            expected = sum(o["count"] for o in span["occurrences"])
            assert len(occurrences) == expected, (
                f"{pdf_path.name}: {span['text']!r} found {len(occurrences)}x, GT says {expected}x"
            )
            for s, e in occurrences:
                boxes.extend(locate(doc, s, e))
    apply_redactions(pdf_path, boxes, out_path)
    return len(boxes)


@pytest.mark.parametrize("gt_file", GT_FILES, ids=lambda p: p.stem.replace(".gt", ""))
def test_corpus_doc_redacts_extraction_safe(gt_file, tmp_path):
    pdf_path = gt_file.with_name(gt_file.name.replace(".gt.json", ".pdf"))
    gt = json.loads(gt_file.read_text())
    out_path = tmp_path / f"redacted_{pdf_path.name}"

    n_boxes = _redact_everything(pdf_path, gt, out_path)
    assert n_boxes > 0

    sensitive = [s["text"] for s in gt["spans"]]
    result = verify_absent(out_path, sensitive)
    assert result.safe, f"LEAKS in {pdf_path.name}: {result.leaks}"

    # Negatives must survive: redaction must not carpet-bomb the document.
    out_doc = fitz.open(out_path)
    try:
        remaining = _normalize("\n".join(p.get_text() for p in out_doc))
    finally:
        out_doc.close()
    for neg in gt["negatives"]:
        assert _normalize(neg) in remaining, (
            f"{pdf_path.name}: negative {neg!r} was wrongly redacted"
        )


@pytest.mark.parametrize("gt_file", GT_FILES[:1], ids=lambda p: p.stem.replace(".gt", ""))
def test_redacted_output_has_no_metadata_or_annotations(gt_file, tmp_path):
    pdf_path = gt_file.with_name(gt_file.name.replace(".gt.json", ".pdf"))
    gt = json.loads(gt_file.read_text())
    out_path = tmp_path / "redacted.pdf"
    _redact_everything(pdf_path, gt, out_path)

    doc = fitz.open(out_path)
    try:
        meaningful = {
            k: v
            for k, v in doc.metadata.items()
            if v and k not in ("format", "encryption")
        }
        assert not meaningful, f"metadata not scrubbed: {meaningful}"
        for page in doc:
            assert not list(page.annots() or [])
    finally:
        doc.close()


def test_replace_mode_removes_originals_and_inserts_replacements(tmp_path):
    """Replace mode: originals must be gone per all extractors; replacements
    must be present as REAL extractable text (the point of the feature)."""
    from redactor.pdf.redact import apply_replacements

    pdf_path = CORPUS / "nda_two_party.pdf"
    gt = json.loads((CORPUS / "nda_two_party.gt.json").read_text())
    out_path = tmp_path / "replaced.pdf"

    items = []
    fakes = {}
    with PdfDocument(pdf_path) as doc:
        for i, span in enumerate(gt["spans"]):
            fake = f"Substitute{i}"
            fakes[span["text"]] = fake
            for s, e in find_all_occurrences(doc.text, span["text"]):
                items.append((locate(doc, s, e), fake))
    inserted = apply_replacements(pdf_path, items, out_path)
    assert len(inserted) == len(items)

    result = verify_absent(out_path, list(fakes.keys()))
    assert result.safe, f"LEAKS: {result.leaks}"

    out_doc = fitz.open(out_path)
    try:
        text = _normalize("\n".join(p.get_text() for p in out_doc))
    finally:
        out_doc.close()
    for actual in inserted:
        assert _normalize(actual) in text, f"replacement {actual!r} not extractable"
    for neg in gt["negatives"]:
        assert _normalize(neg) in text, f"negative {neg!r} was wrongly removed"


def test_replace_mode_refuses_rather_than_truncating_or_overflowing(tmp_path):
    """An unfittable fake must never be silently shortened or reported inserted."""
    from redactor.pdf.redact import apply_replacements
    from redactor.models import RedactionBox

    pdf_path = CORPUS / "nda_two_party.pdf"
    tiny = RedactionBox(page=0, x0=72, y0=100, x1=92, y1=108)  # 20x8 pt
    long_text = "An Extremely Long Replacement Company Name International Holdings"
    with pytest.raises(ValueError, match="fit"):
        apply_replacements(pdf_path, [([tiny], long_text)], tmp_path / "tiny.pdf")
    assert not (tmp_path / "tiny.pdf").exists()


def test_verifier_actually_catches_leaks(tmp_path):
    """The gate is only trustworthy if it fails on an unredacted file."""
    pdf_path = CORPUS / "nda_two_party.pdf"
    gt = json.loads((CORPUS / "nda_two_party.gt.json").read_text())
    result = verify_absent(pdf_path, [gt["spans"][0]["text"]])
    assert not result.safe
    assert result.leaks


def test_replace_mode_handles_all_letters_search_redaction(tmp_path, monkeypatch):
    """Search-redacting a plain all-letters term tags every occurrence
    Category.OTHER, so a replace-mode export asks the vault to fake an
    all-letters OTHER surface. The vault's salt loop used to raise
    RuntimeError there — _substitute_classes only mutates digit-bearing
    tokens, so an all-letters surface echoed the original on every salt. The
    generic-fake fallback fixes it: the export must succeed and the original
    must be physically gone."""
    import redactor.service as service
    from redactor.models import Category
    from redactor.pseudonyms import PseudonymVault
    from redactor.session.store import SessionStore

    # Isolated vault so the test never touches the real ~/.config/blackbar one.
    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)

    pdf_path = CORPUS / "lease_agreement.pdf"
    store = SessionStore(tmp_path / "s")
    doc_id = store.create_document("lease_agreement.pdf", pdf_path.read_bytes())

    term = "Security Deposit"  # all-letters, no digits -> Category.OTHER
    created = service.redact_text_everywhere(store, doc_id, term)
    assert created, "search-redact found no occurrences to redact"
    assert all(p.span is not None and p.span.category is Category.OTHER for p in created)

    # Used to raise RuntimeError("could not generate unique pseudonym ...").
    out, _, result = service.export_document(store, doc_id, mode="replace")
    assert result.safe, f"LEAKS: {result.leaks}"  # originals gone, fakes present

    out_doc = fitz.open(out)
    try:
        text = _normalize("\n".join(p.get_text() for p in out_doc))
    finally:
        out_doc.close()
    assert _normalize(term) not in text  # original physically removed


def test_occurrence_count_verifier_handles_partial_rejection(tmp_path):
    """Redact some occurrences of a repeated name; the verifier must pass for
    exactly that count and fail when one redacted occurrence survives."""
    from redactor.pdf.redact import TextRequirement, verify_redaction

    pdf_path = CORPUS / "msa_acme.pdf"
    name = "Acme Holdings LLC"
    with PdfDocument(pdf_path) as doc:
        occurrences = find_all_occurrences(doc.text, name)
        assert len(occurrences) >= 3
        # Redact all but the last occurrence (user rejected that one).
        boxes = []
        for s, e in occurrences[:-1]:
            boxes.extend(locate(doc, s, e))
    out = tmp_path / "partial.pdf"
    apply_redactions(pdf_path, boxes, out)

    accepted = len(occurrences) - 1
    ok = verify_redaction(pdf_path, out, [TextRequirement(name, accepted)])
    assert ok.safe, ok.leaks

    # Claiming one more accepted occurrence than was actually redacted must fail.
    overclaim = verify_redaction(pdf_path, out, [TextRequirement(name, accepted + 1)])
    assert not overclaim.safe


def test_staged_verify_skips_pdfminer_when_fitz_already_leaks(monkeypatch):
    """pdfminer is confirmatory: when fitz already fails, do not pay pdfminer."""
    from redactor.pdf import redact as redact_mod

    calls = {"pdfminer": 0}
    real_pdfminer = redact_mod._pdfminer_text

    def counting_pdfminer(path):
        calls["pdfminer"] += 1
        return real_pdfminer(path)

    monkeypatch.setattr(redact_mod, "_pdfminer_text", counting_pdfminer)
    pdf_path = CORPUS / "nda_two_party.pdf"
    gt = json.loads((CORPUS / "nda_two_party.gt.json").read_text())
    result = verify_absent(pdf_path, [gt["spans"][0]["text"]])
    assert not result.safe
    assert any(leak.startswith("fitz") for leak in result.leaks)
    assert calls["pdfminer"] == 0


def test_staged_verify_runs_pdfminer_when_fitz_clean(tmp_path, monkeypatch):
    """A clean fitz stage must still run pdfminer before declaring safe."""
    from redactor.pdf import redact as redact_mod

    calls = {"pdfminer": 0}
    real_pdfminer = redact_mod._pdfminer_text

    def counting_pdfminer(path):
        calls["pdfminer"] += 1
        return real_pdfminer(path)

    monkeypatch.setattr(redact_mod, "_pdfminer_text", counting_pdfminer)
    pdf_path = CORPUS / "nda_two_party.pdf"
    gt = json.loads((CORPUS / "nda_two_party.gt.json").read_text())
    out_path = tmp_path / "redacted.pdf"
    _redact_everything(pdf_path, gt, out_path)
    result = verify_absent(out_path, [s["text"] for s in gt["spans"]])
    assert result.safe, result.leaks
    assert calls["pdfminer"] >= 1


def test_merge_collinear_boxes_preserves_public_gaps_and_full_accepted_bounds():
    """A positive gap is public; slightly different heights must not be intersected."""
    from redactor.models import RedactionBox
    from redactor.pdf.redact import merge_collinear_boxes

    left = RedactionBox(page=0, x0=72.0, y0=100.0, x1=120.0, y1=112.0)
    right = RedactionBox(page=0, x0=123.0, y0=100.5, x1=180.0, y1=112.0)
    merged = merge_collinear_boxes([(left, None), (right, None)])
    assert merged == [(left, None), (right, None)]


def test_merge_collinear_boxes_keeps_distant_and_other_line():
    from redactor.models import RedactionBox
    from redactor.pdf.redact import merge_collinear_boxes

    a = RedactionBox(page=0, x0=72.0, y0=100.0, x1=120.0, y1=112.0)
    far = RedactionBox(page=0, x0=200.0, y0=100.0, x1=240.0, y1=112.0)
    next_line = RedactionBox(page=0, x0=72.0, y0=130.0, x1=140.0, y1=142.0)
    other_page = RedactionBox(page=1, x0=123.0, y0=100.0, x1=180.0, y1=112.0)
    merged = merge_collinear_boxes([(a, None), (far, None), (next_line, None), (other_page, None)])
    assert len(merged) == 4


def test_verify_absent_ignores_pymupdf_format_field(tmp_path):
    """PyMuPDF keeps a structural 'format' value like 'PDF 1.7' after
    set_metadata({}). That is not user content and must not fail export."""
    from redactor.pdf.redact import apply_redactions, verify_absent

    src = tmp_path / "plain.pdf"
    out = tmp_path / "out.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hello world")
    doc.save(src)
    doc.close()
    apply_redactions(src, [], out)
    result = verify_absent(out, ["PDF"])
    assert result.safe, result.leaks


def test_rotated_page_redaction_blackens_the_upright_box(tmp_path):
    """A /Rotate page stores the scan in unrotated content space.

    The upright box is what OCR and the review UI use. The wipe has to
    derotate it, or the black rectangle misses the glyphs.
    """
    src = tmp_path / "rotated.pdf"
    out = tmp_path / "rotated-redacted.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    content = fitz.Rect(100, 200, 220, 248)
    page.draw_rect(content, color=(0.45, 0.45, 0.45), fill=(0.45, 0.45, 0.45))
    page.set_rotation(270)
    visual = content * page.rotation_matrix
    doc.save(src)
    doc.close()

    apply_redactions(
        src,
        [RedactionBox(page=0, x0=visual.x0, y0=visual.y0, x1=visual.x1, y1=visual.y1)],
        out,
    )
    exported = fitz.open(out)
    try:
        pix = exported[0].get_pixmap(dpi=72, clip=visual, colorspace=fitz.csGRAY)
        assert pix.samples
        mean = sum(pix.samples) / len(pix.samples)
        assert mean < 40, mean
    finally:
        exported.close()
