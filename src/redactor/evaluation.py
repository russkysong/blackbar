"""Occurrence-level recall/precision evaluation against the labeled corpus.

Category-strict matching: a GT occurrence counts as caught only when a
detected span **of the same category** fully covers it. A detected span is a
TP only when it overlaps a GT occurrence **of the same category**. A span
that covers the right text but tags it with the wrong category is a category
confusion — it counts as a miss for the GT category AND a false positive for
the detected category, and is recorded in the confusion matrix. This is the
honest metric: the old offset-only match counted a wrong-category span as a
recall hit and not an FP, hiding PERSON↔ORG / DATE↔DATE_OPERATIVE /
JURISDICTION mislabels. The offset-only numbers are still reported
(`recall_offset_only`, `precision_offset_only`) so the gap is visible.

Recall: a GT occurrence counts as caught only when a single detected span of
the same category fully covers it (strict — partial coverage may still redact
fully after word-snapping, but we don't take credit for it).

Precision: TP = caught GT occurrences (same-category); FP = merged detected
spans that overlap no same-category GT occurrence. Negatives hit are reported
separately — they are the curated look-alikes, so they indicate which
patterns over-fire (category-agnostic: a negative must never be redacted
regardless of the tagged category).
"""

from __future__ import annotations

import json
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from redactor.models import TextSpan
from redactor.pdf.document import PdfDocument
from redactor.pdf.locate import find_all_occurrences


@dataclass
class DocResult:
    name: str
    total: int = 0
    caught: int = 0
    false_positives: int = 0
    negatives_hit: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    # GT occurrences covered by a detected span of a DIFFERENT category — the
    # category-confusion recall leaks. Reported so mislabels are visible.
    misclassed: list[str] = field(default_factory=list)
    # gt_category -> {detected_category: count} for covered-but-wrong spans.
    confusion: dict[str, dict[str, int]] = field(default_factory=dict)
    # Offset-only (category-agnostic) counts for comparison with the strict
    # numbers — the gap is the size of the category-confusion blind spot.
    offset_caught: int = 0
    offset_false_positives: int = 0
    # cat -> (caught, total, false_positives) — all category-strict now.
    # total/caught are recall inputs (GT occurrences of that category, and how
    # many were covered by a same-category span); fp is the detected spans of
    # that category that overlap no same-category GT occurrence, for
    # per-category precision = caught / (caught + fp).
    per_category: dict[str, tuple[int, int, int]] = field(default_factory=dict)


@dataclass
class EvalResult:
    docs: list[DocResult] = field(default_factory=list)

    @property
    def recall(self) -> float:
        total = sum(d.total for d in self.docs)
        return sum(d.caught for d in self.docs) / total if total else 0.0

    @property
    def precision(self) -> float:
        tp = sum(d.caught for d in self.docs)
        fp = sum(d.false_positives for d in self.docs)
        return tp / (tp + fp) if tp + fp else 0.0

    @property
    def recall_offset_only(self) -> float:
        total = sum(d.total for d in self.docs)
        return sum(d.offset_caught for d in self.docs) / total if total else 0.0

    @property
    def precision_offset_only(self) -> float:
        tp = sum(d.offset_caught for d in self.docs)
        fp = sum(d.offset_false_positives for d in self.docs)
        return tp / (tp + fp) if tp + fp else 0.0

    def category_table(self) -> dict[str, tuple[int, int, int]]:
        """cat -> (caught, total, false_positives) aggregated across docs."""
        agg: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        for d in self.docs:
            for cat, (caught, total, fp) in d.per_category.items():
                agg[cat][0] += caught
                agg[cat][1] += total
                agg[cat][2] += fp
        return {cat: (c, t, f) for cat, (c, t, f) in sorted(agg.items())}

    def category_precision(self) -> dict[str, float]:
        """Per-category precision = caught / (caught + fp); 1.0 when no
        detections of a category at all (nothing to be wrong about)."""
        out: dict[str, float] = {}
        for cat, (caught, _total, fp) in self.category_table().items():
            denom = caught + fp
            out[cat] = (caught / denom) if denom else 1.0
        return out

    def confusion_table(self) -> dict[str, dict[str, int]]:
        """gt_category -> {detected_category: count} aggregated across docs.
        Non-empty entries are category confusions (right text, wrong label)."""
        agg: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for d in self.docs:
            for gt_cat, row in d.confusion.items():
                for det_cat, n in row.items():
                    agg[gt_cat][det_cat] += n
        return {gt: dict(row) for gt, row in sorted(agg.items())}


def _fold_diacritics(s: str) -> str:
    """Strip combining marks after NFKD (Tomás → Tomas).

    OCR routinely drops Latin diacritics. Length is preserved for common
    single-base Latin letters so source offsets remain valid when both the
    needle and haystack are folded the same way.
    """
    out: list[str] = []
    for ch in s:
        base = "".join(
            c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c)
        )
        out.append(base if base else ch)
    return "".join(out)


def _find_gt_occurrences(text: str, needle: str) -> list[tuple[int, int]]:
    """Locate a GT needle in document text, tolerant of OCR diacritic loss.

    Exact match first; if that fails and folding changes either side, retry on
    diacritic-folded strings. Only accept folded hits when folding preserved
    1:1 length on both sides (so offsets still refer to ``text``).
    """
    hits = find_all_occurrences(text, needle)
    if hits or not needle:
        return hits
    folded_text = _fold_diacritics(text)
    folded_needle = _fold_diacritics(needle)
    if folded_needle == needle and folded_text == text:
        return []
    if len(folded_text) != len(text) or len(folded_needle) != len(needle):
        return []
    return find_all_occurrences(folded_text, folded_needle)


def evaluate_doc(pdf_path: Path, gt: dict, detected: list[TextSpan], text: str) -> DocResult:
    result = DocResult(name=pdf_path.stem)
    gt_occurrences: list[tuple[int, int, str, str]] = []  # start, end, text, category
    for span in gt["spans"]:
        for start, end in _find_gt_occurrences(text, span["text"]):
            gt_occurrences.append((start, end, span["text"], span["category"]))

    per_cat: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for start, end, span_text, category in gt_occurrences:
        result.total += 1
        per_cat[category][1] += 1
        coverers = [d for d in detected if d.start <= start and d.end >= end]
        if any(d.category.value == category for d in coverers):
            result.caught += 1
            per_cat[category][0] += 1
        else:
            result.missed.append(span_text)
            # Covered by a span of a different category = a confusion leak.
            wrong = {d.category.value for d in coverers if d.category.value != category}
            if wrong:
                result.misclassed.append(span_text)
                for det_cat in wrong:
                    confusion[category][det_cat] += 1
    for d in detected:
        same_cat_overlap = any(
            d.start < e and d.end > s and gc == d.category.value
            for s, e, _, gc in gt_occurrences
        )
        if not same_cat_overlap:
            result.false_positives += 1
            per_cat[d.category.value][2] += 1
    result.per_category = {c: (v[0], v[1], v[2]) for c, v in per_cat.items()}
    result.confusion = {gt: dict(row) for gt, row in confusion.items()}

    # Offset-only (category-agnostic) counts — the old metric, for comparison.
    result.offset_caught = sum(
        1 for s, e, _, _ in gt_occurrences
        if any(d.start <= s and d.end >= e for d in detected)
    )
    result.offset_false_positives = sum(
        1 for d in detected
        if not any(d.start < e and d.end > s for s, e, _, _ in gt_occurrences)
    )

    for neg in gt.get("negatives", []):
        for start, end in _find_gt_occurrences(text, neg):
            if any(d.start < end and d.end > start for d in detected):
                result.negatives_hit.append(neg)
                break

    return result


# Document extensions a .gt.json may pair with, by detection family.
_DOC_EXTS = (
    "pdf", "docx", "pptx", "xlsx", "html", "htm", "md", "markdown",
    "png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp",
)


def _find_doc(gt_file: Path) -> Path | None:
    """The document a `{stem}.gt.json` labels — same stem, any known extension."""
    stem = gt_file.name[: -len(".gt.json")]
    for ext in _DOC_EXTS:
        cand = gt_file.with_name(f"{stem}.{ext}")
        if cand.is_file():
            return cand
    return None


def _normalize_gt(gt: dict) -> dict:
    """Unify the corpus GT schema variants into {"spans": [{text, category}],
    "negatives": [...]}. PDF uses "spans"; PPTX/XLSX use "expected"; DOCX uses
    "sensitive_spans". evaluate_doc re-finds occurrences from the text, so the
    per-span occurrence lists are not needed here.

    Pre-existing drift: some DOCX GT uses "matter_id", which is not a Category
    enum member (detection emits "id"). Normalize it so per-category ID metrics
    merge instead of splitting into a phantom category."""
    _CATEGORY_DRIFT = {"matter_id": "id"}
    spans = gt.get("spans") or gt.get("expected") or gt.get("sensitive_spans") or []
    spans = [
        {"text": s["text"], "category": _CATEGORY_DRIFT.get(s["category"], s["category"])}
        for s in spans
    ]
    return {"spans": spans, "negatives": gt.get("negatives", [])}


def read_canonical_text(path: Path) -> str:
    """Canonical detection text for any supported format, from a bare path
    (no SessionStore). Mirrors the upload pipeline: PDFs (and images, wrapped
    to a 1-page PDF) go through OCR-capable extraction; office/web formats use
    their per-format readers."""
    from redactor.office.registry import OFFICE_KINDS, get_format
    from redactor.session.store import IMAGE_EXTS, _image_to_pdf_bytes

    ext = path.suffix.lower().lstrip(".")
    ext = {"htm": "html", "markdown": "md"}.get(ext, ext)
    if ext == "pdf":
        with PdfDocument(path, ocr=True) as doc:
            return doc.text
    if ext in IMAGE_EXTS:
        import tempfile

        pdf_bytes = _image_to_pdf_bytes(path.read_bytes(), ext)
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
            tmp.write(pdf_bytes)
            tmp.flush()
            with PdfDocument(tmp.name, ocr=True) as doc:
                return doc.text
    if ext in OFFICE_KINDS:
        return get_format(ext).read_text(path)
    raise ValueError(f"unsupported document for eval: {path.name}")


def evaluate_corpus(corpus_dir: Path, engine, recursive: bool = False) -> EvalResult:
    """Run detection over every labeled document under corpus_dir and score it.

    Format-agnostic: each `.gt.json` is paired with its sibling document of any
    supported format and read through read_canonical_text. recursive=True walks
    the whole corpus tree."""
    result = EvalResult()
    globber = corpus_dir.rglob if recursive else corpus_dir.glob
    for gt_file in sorted(globber("*.gt.json")):
        doc_path = _find_doc(gt_file)
        if doc_path is None:
            continue
        gt = _normalize_gt(json.loads(gt_file.read_text()))
        text = read_canonical_text(doc_path)
        detected = engine.detect(text)
        result.docs.append(evaluate_doc(doc_path, gt, detected, text))
    return result


def format_report(result: EvalResult, mode: str) -> str:
    lines = [f"=== Detection eval (mode: {mode}) ==="]
    for d in result.docs:
        lines.append(
            f"{d.name:24s} recall {d.caught}/{d.total}"
            f"  fp {d.false_positives}"
            + (f"  negatives hit: {sorted(set(d.negatives_hit))}" if d.negatives_hit else "")
        )
        for miss in d.missed:
            tag = " (misclassed)" if miss in d.misclassed else ""
            lines.append(f"{'':24s} MISSED{tag}: {miss!r}")
    lines.append("--- per category (recall caught/total, precision) ---")
    precision = result.category_precision()
    for cat, (caught, total, fp) in result.category_table().items():
        lines.append(f"{cat:12s} {caught}/{total}  fp {fp}  prec {precision[cat]:.2f}")
    confusion = result.confusion_table()
    if confusion:
        lines.append("--- category confusion (gt_category -> detected_category: count) ---")
        for gt_cat, row in confusion.items():
            parts = ", ".join(f"{det_cat}: {n}" for det_cat, n in sorted(row.items()))
            lines.append(f"{gt_cat:12s} -> {parts}")
    lines.append(
        f"OVERALL recall {result.recall:.3f}  precision {result.precision:.3f}"
    )
    lines.append(
        f"  (offset-only recall {result.recall_offset_only:.3f}  "
        f"precision {result.precision_offset_only:.3f} — the gap is category confusion)"
    )
    return "\n".join(lines)
