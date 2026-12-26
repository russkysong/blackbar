"""PPTX canonical text, offset-exact censored replacement, and hardening.

The PowerPoint analog of redactor.docx: one canonical string over every
text-bearing location — slide shape text frames, table cells, and **speaker
notes** — with an offset index back to python-pptx paragraphs. Detection
offsets become exact in-paragraph edits, occurrence-aware, no term re-matching.

Speaker notes are included deliberately: the prior-generation implementation
(local/task1 pptx_redaction.py) only walked shapes and tables, so sensitive
data in notes was never detected or redacted — a silent recall hole this port
fixes.
"""

from __future__ import annotations

import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from pptx import Presentation


def iter_all_paragraphs(prs: Presentation):
    """Every paragraph: shape text frames, table cells, speaker notes."""

    def from_shape(shape):
        if shape.has_text_frame:
            yield from shape.text_frame.paragraphs
        if shape.has_table:
            for row in shape.table.rows:
                for cell in row.cells:
                    yield from cell.text_frame.paragraphs

    for slide in prs.slides:
        for shape in slide.shapes:
            yield from from_shape(shape)
        if slide.has_notes_slide:
            for shape in slide.notes_slide.shapes:
                yield from from_shape(shape)


@dataclass(frozen=True)
class ParaRef:
    start: int
    end: int  # exclusive; excludes the joining "\n"
    paragraph: object  # pptx.text.text._Paragraph


class PptxDocument:
    """Canonical text with offsets mapping back to PPTX paragraphs."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.prs = Presentation(str(self.path))
        self.paras: list[ParaRef] = []
        parts: list[str] = []
        offset = 0
        for para in iter_all_paragraphs(self.prs):
            text = para.text
            self.paras.append(ParaRef(offset, offset + len(text), para))
            parts.append(text)
            offset += len(text) + 1  # "\n" join
        self.text = "\n".join(parts)

    def slices_for(self, start: int, end: int) -> list[tuple[ParaRef, int, int]]:
        out: list[tuple[ParaRef, int, int]] = []
        for ref in self.paras:
            s = max(start, ref.start)
            e = min(end, ref.end)
            if s < e:
                out.append((ref, s - ref.start, e - ref.start))
        return out


def apply_pptx_replacements(
    src: str | Path,
    edits: list[tuple[int, int, str]],
    out: str | Path,
) -> dict:
    """Apply (start, end, replacement) edits over PptxDocument(src).text.

    Returns {"applied": int, "flattened_paragraphs": int}; flattened counts
    paragraphs whose runs disagreed with paragraph.text and were rebuilt as a
    single run (correctness over formatting)."""
    pdoc = PptxDocument(src)
    for start, end, _ in edits:
        if not 0 <= start < end <= len(pdoc.text) + 1:
            raise ValueError(f"edit ({start}, {end}) outside canonical text")

    per_para: dict[int, list[tuple[int, int, str | None]]] = {}
    para_by_id: dict[int, ParaRef] = {}
    for start, end, replacement in sorted(edits):
        slices = pdoc.slices_for(start, end)
        for i, (ref, ls, le) in enumerate(slices):
            key = id(ref.paragraph)
            para_by_id[key] = ref
            per_para.setdefault(key, []).append(
                (ls, le, replacement if i == 0 else None)
            )

    flattened = 0
    for key, local_edits in per_para.items():
        flattened += _rewrite_paragraph(para_by_id[key].paragraph, local_edits)

    pdoc.prs.save(str(out))
    return {"applied": len(edits), "flattened_paragraphs": flattened}


def _rewrite_paragraph(paragraph, edits: list[tuple[int, int, str | None]]) -> int:
    """Local (start, end, replacement) edits on one paragraph's runs.
    Returns 1 if the paragraph was flattened, else 0."""
    target = paragraph.text
    covered: set[int] = set()
    emit_at: dict[int, str] = {}
    for ls, le, replacement in edits:
        covered.update(range(ls, le))
        if replacement is not None:
            emit_at[ls] = replacement

    runs = paragraph.runs
    stream = "".join(r.text for r in runs)
    if stream != target:
        # Runs don't carry all visible text (line breaks, fields). Rebuild as
        # one run; the first run keeps the paragraph's formatting anchor.
        rebuilt = []
        for i, ch in enumerate(target):
            if i in emit_at:
                rebuilt.append(emit_at[i])
            if i not in covered:
                rebuilt.append(ch)
        if len(target) in emit_at:
            rebuilt.append(emit_at[len(target)])
        new_text = "".join(rebuilt)
        if runs:
            for run in runs[1:]:
                run.text = ""
            runs[0].text = new_text
        else:
            paragraph.add_run().text = new_text
        return 1

    off = 0
    for run in runs:
        rt = run.text
        if not rt:
            continue
        buf = []
        for i, ch in enumerate(rt):
            g = off + i
            if g in emit_at:
                buf.append(emit_at[g])
            if g not in covered:
                buf.append(ch)
        run.text = "".join(buf)
        off += len(rt)
    return 0


# --- hardening -------------------------------------------------------------

_DROP_PARTS_RE = re.compile(
    r"ppt/(comments/|authors\.xml|commentAuthors\.xml)|docProps/custom\.xml"
)


def harden_pptx(path: str | Path) -> dict:
    """Strip core-property metadata and comment/author parts in place.
    Call on the censored output before proof generation."""
    path = Path(path)
    prs = Presentation(str(path))
    cp = prs.core_properties
    for attr in (
        "author", "last_modified_by", "comments", "category", "content_status",
        "identifier", "keywords", "language", "subject", "title", "version",
    ):
        try:
            setattr(cp, attr, "")
        except Exception:
            pass
    prs.save(str(path))
    return {"dropped_parts": _zip_strip_pptx(path)}


def _zip_strip_pptx(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as zin:
        names = list(zin.namelist())
    drop = [n for n in names if _DROP_PARTS_RE.fullmatch(n)]
    has_app = "docProps/app.xml" in names
    if not drop and not has_app:
        return []
    drop_set = set(drop)
    with tempfile.NamedTemporaryFile(suffix=path.suffix, dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                name = item.filename
                if name in drop_set:
                    continue
                data = zin.read(name)
                if name == "[Content_Types].xml":
                    text = data.decode("utf-8", "ignore")
                    for part in drop_set:
                        text = re.sub(
                            r'<Override PartName="/' + re.escape(part) + r'"[^>]*/>', "", text
                        )
                    data = text.encode("utf-8")
                elif name.endswith(".rels"):
                    text = data.decode("utf-8", "ignore")
                    for part in drop_set:
                        base = part.split("/")[-1]
                        text = re.sub(
                            r'<Relationship[^>]*Target="[^"]*' + re.escape(base) + r'"[^>]*/>',
                            "",
                            text,
                        )
                    data = text.encode("utf-8")
                elif name == "docProps/app.xml":
                    text = data.decode("utf-8", "ignore")
                    text = re.sub(r"<Company>.*?</Company>", "<Company></Company>", text, flags=re.DOTALL)
                    text = re.sub(r"<Manager>.*?</Manager>", "<Manager></Manager>", text, flags=re.DOTALL)
                    data = text.encode("utf-8")
                zout.writestr(item, data)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return sorted(drop_set)
