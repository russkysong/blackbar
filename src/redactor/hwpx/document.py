"""HWPX canonical text, offset-exact censored replacement, and hardening.

HWPX (OWPML, KS X 6101) is a zip of XML parts, like DOCX. Body text lives in
``Contents/section*.xml`` as ``hp:p > hp:run > hp:t``. Table cells, headers,
footers, notes, memos and text boxes hold their own ``hp:p`` inside an
``hp:subList``, so walking every ``hp:p`` in document order covers them all.

A paragraph's own text is the ``hp:t`` content of its direct runs only;
nested paragraphs (cells inside a table anchored in the paragraph) are their
own entries. Inline controls inside ``hp:t`` map to one character each
(tab, line break, spaces, hyphen) so words never fuse for detection.

Leak carriers outside the body: ``Preview/PrvText.txt`` is a plain-text copy
of the document, ``Preview/PrvImage.png`` a picture of page one, and
``Contents/content.hpf`` holds title / author / dates. Hardening rewrites or
blanks all three. Field parameters (hyperlink targets and similar) are
reported as carrier text so the export gate catches accepted survivors.
"""

from __future__ import annotations

import io
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HC = "http://www.hancom.co.kr/hwpml/2011/core"
_P = f"{{{HP}}}p"
_RUN = f"{{{HP}}}run"
_T = f"{{{HP}}}t"

PREVIEW_TEXT = "Preview/PrvText.txt"
PREVIEW_IMAGE = "Preview/PrvImage.png"
CONTENT_HPF = "Contents/content.hpf"

# Inline controls inside hp:t that render as one visible character.
_INLINE_CHARS = {
    "tab": "\t",
    "lineBreak": "\n",
    "nbSpace": " ",
    "fwSpace": " ",
    "hyphen": "-",
}
_SECTION_RE = re.compile(r"Contents/section(\d+)\.xml")
_RASTER_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif")
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def section_parts(names) -> list[str]:
    """Body section parts in reading order (section0, section1, ...)."""
    found = [(int(m.group(1)), n) for n in names if (m := _SECTION_RE.fullmatch(n))]
    return [n for _, n in sorted(found)]


@dataclass
class _Seg:
    """One stretch of a paragraph's text.

    ``owner``/``attr`` name the editable string (``t.text`` or a child's
    ``tail``). Inline-control segments have ``owner=None`` and a fixed char.
    """

    owner: object | None
    attr: str
    text: str


@dataclass
class ParaRef:
    start: int
    end: int  # exclusive; excludes the joining "\n"
    element: object
    part: str
    segs: list[_Seg] = field(default_factory=list)


def paragraph_segments(p) -> list[_Seg]:
    segs: list[_Seg] = []
    for run in p:
        if run.tag != _RUN:
            continue
        for t in run:
            if t.tag != _T:
                continue
            segs.append(_Seg(t, "text", t.text or ""))
            for child in t:
                ch = _INLINE_CHARS.get(_local(child.tag))
                if ch:
                    segs.append(_Seg(None, "", ch))
                segs.append(_Seg(child, "tail", child.tail or ""))
    return segs


def paragraph_text(p) -> str:
    return "".join(s.text for s in paragraph_segments(p))


class HwpxDocument:
    """Canonical text with offsets mapping back to HWPX paragraphs."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        with zipfile.ZipFile(self.path) as z:
            self.sections = section_parts(z.namelist())
            if not self.sections:
                raise ValueError("not an HWPX document: no Contents/section*.xml")
            self.roots = {
                name: etree.fromstring(z.read(name), _PARSER) for name in self.sections
            }
        self.paras: list[ParaRef] = []
        parts: list[str] = []
        offset = 0
        for name in self.sections:
            for p in self.roots[name].iter(_P):
                segs = paragraph_segments(p)
                text = "".join(s.text for s in segs)
                self.paras.append(ParaRef(offset, offset + len(text), p, name, segs))
                parts.append(text)
                offset += len(text) + 1
        self.text = "\n".join(parts)

    def slices_for(self, start: int, end: int) -> list[tuple[ParaRef, int, int]]:
        out = []
        for ref in self.paras:
            s = max(start, ref.start)
            e = min(end, ref.end)
            if s < e:
                out.append((ref, s - ref.start, e - ref.start))
        return out

    def section_bytes(self) -> dict[str, bytes]:
        return {
            name: etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            for name, root in self.roots.items()
        }


def _private_use(ch: str) -> bool:
    cp = ord(ch)
    return 0xE000 <= cp <= 0xF8FF or cp >= 0xF0000


def proof_safe_text(text: str) -> str:
    """Show Hangul's private-use symbols (checkboxes, custom bullets) as
    visible codes; no PDF font draws them, so they would vanish silently."""
    if not any(_private_use(ch) for ch in text):
        return text
    return "".join(f"[U+{ord(ch):04X}]" if _private_use(ch) else ch for ch in text)


def read_hwpx_text(path: str | Path) -> str:
    return HwpxDocument(path).text


def _rewrite_paragraph(segs: list[_Seg], edits: list[tuple[int, int, str | None]]) -> None:
    covered: set[int] = set()
    emit_at: dict[int, str] = {}
    for ls, le, replacement in edits:
        covered.update(range(ls, le))
        if replacement is not None:
            emit_at[ls] = emit_at.get(ls, "") + replacement

    pending = ""
    last_editable: _Seg | None = None
    off = 0
    for seg in segs:
        buf = []
        for i, ch in enumerate(seg.text):
            g = off + i
            if g in emit_at:
                pending += emit_at.pop(g)
            if seg.owner is None:
                continue  # inline controls stay; their char is not editable
            if pending:
                buf.append(pending)
                pending = ""
            if g not in covered:
                buf.append(ch)
        off += len(seg.text)
        if seg.owner is None:
            continue
        if pending:
            buf.append(pending)
            pending = ""
        seg.text = "".join(buf)
        setattr(seg.owner, seg.attr, seg.text or None)
        last_editable = seg
    pending += "".join(emit_at.values())
    if pending and last_editable is not None:
        last_editable.text += pending
        setattr(last_editable.owner, last_editable.attr, last_editable.text)


def _rewrite_zip(src: Path, out: Path, replace: dict[str, bytes | None]) -> None:
    """Copy src to out, swapping or dropping (None) named parts.

    Each entry keeps its ZipInfo, so ``mimetype`` stays first and stored.
    """
    with tempfile.NamedTemporaryFile(suffix=out.suffix, dir=out.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename in replace:
                    data = replace[item.filename]
                    if data is None:
                        continue
                else:
                    data = zin.read(item.filename)
                zout.writestr(item, data)
        tmp.replace(out)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def apply_hwpx_replacements(
    src: str | Path,
    edits: list[tuple[int, int, str]],
    out: str | Path,
) -> dict:
    """Apply (start, end, replacement) edits over HwpxDocument(src).text."""
    doc = HwpxDocument(src)
    for start, end, _ in edits:
        if not 0 <= start < end <= len(doc.text) + 1:
            raise ValueError(f"edit ({start}, {end}) outside canonical text")
    per_para: dict[int, list[tuple[int, int, str | None]]] = {}
    refs: dict[int, ParaRef] = {}
    for start, end, replacement in sorted(edits):
        for i, (ref, ls, le) in enumerate(doc.slices_for(start, end)):
            refs[id(ref)] = ref
            per_para.setdefault(id(ref), []).append((ls, le, replacement if i == 0 else None))
    for key, local in per_para.items():
        _rewrite_paragraph(refs[key].segs, local)
    originals = {doc.text[start:end] for start, end, _ in edits}
    scrubbed = sum(_scrub_carriers(root, originals) for root in doc.roots.values())
    _rewrite_zip(Path(src), Path(out), dict(doc.section_bytes()))
    return {"applied": len(edits), "flattened_paragraphs": 0, "scrubbed_carriers": scrubbed}


def _scrub_carriers(root, originals: set[str]) -> int:
    """Remove redacted literals from field parameters (hyperlink paths and
    commands) that the canonical text does not cover. Case-insensitive, and
    scoped strictly to the redacted originals."""
    literals = sorted({o for o in originals if o.strip()}, key=len, reverse=True)
    if not literals:
        return 0
    pattern = re.compile("|".join(re.escape(lit) for lit in literals), re.IGNORECASE)
    count = 0
    for el in root.iter():
        local = _local(el.tag)
        if local in ("stringParam", "integerParam") and el.text and pattern.search(el.text):
            el.text = pattern.sub("[REDACTED]", el.text)
            count += 1
        if local == "fieldBegin":
            for key, value in list(el.attrib.items()):
                if _local(key) in ("command", "name") and pattern.search(value):
                    el.set(key, pattern.sub("[REDACTED]", value))
                    count += 1
    return count


# --- carriers and hardening ------------------------------------------------


def carrier_text(path: str | Path) -> str:
    """Non-body text that can still hold an accepted original.

    Field parameters (hyperlink paths, commands), the plain-text preview, and
    package metadata. Hardening clears the last two; the gate re-checks.
    """
    out: list[str] = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        for name in section_parts(names):
            root = etree.fromstring(z.read(name), _PARSER)
            for el in root.iter():
                local = _local(el.tag)
                if local in ("stringParam", "integerParam") and el.text:
                    out.append(el.text)
                if local == "fieldBegin":
                    out.extend(v for k, v in el.attrib.items() if _local(k) in ("command", "name"))
        if PREVIEW_TEXT in names:
            out.append(z.read(PREVIEW_TEXT).decode("utf-8", "ignore"))
        if CONTENT_HPF in names:
            root = etree.fromstring(z.read(CONTENT_HPF), _PARSER)
            for el in root.iter():
                if _local(el.tag) in ("title", "meta", "creator", "subject", "description"):
                    if el.text:
                        out.append(el.text)
                    if el.get("content"):
                        out.append(el.get("content"))
    return "\n".join(out)


def _blank_png(data: bytes) -> bytes:
    from PIL import Image

    try:
        size = Image.open(io.BytesIO(data)).size
    except Exception:
        size = (1, 1)
    buf = io.BytesIO()
    Image.new("RGB", size, (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def harden_hwpx(path: str | Path) -> dict:
    """Clear metadata, rewrite the text preview, blank the preview image.

    Runs in place on the censored output, before the proof is built.
    """
    path = Path(path)
    replace: dict[str, bytes | None] = {}
    cleared: list[str] = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if PREVIEW_TEXT in names:
            replace[PREVIEW_TEXT] = read_hwpx_text(path).encode("utf-8")
            cleared.append(PREVIEW_TEXT)
        if PREVIEW_IMAGE in names:
            replace[PREVIEW_IMAGE] = _blank_png(z.read(PREVIEW_IMAGE))
            cleared.append(PREVIEW_IMAGE)
        if CONTENT_HPF in names:
            root = etree.fromstring(z.read(CONTENT_HPF), _PARSER)
            for el in root.iter():
                local = _local(el.tag)
                if local in ("title", "creator", "subject", "description", "keyword"):
                    el.text = None
                if local == "meta" and el.get("content"):
                    el.set("content", "")
            replace[CONTENT_HPF] = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8", standalone=True
            )
            cleared.append(CONTENT_HPF)
    if replace:
        _rewrite_zip(path, path, replace)
    return {"dropped_parts": [], "cleared_parts": cleared}


# --- embedded images -------------------------------------------------------


def manifest_items(z: zipfile.ZipFile) -> dict[str, tuple[str, str]]:
    """content.hpf manifest: item id -> (href, media-type)."""
    if CONTENT_HPF not in z.namelist():
        return {}
    root = etree.fromstring(z.read(CONTENT_HPF), _PARSER)
    return {
        el.get("id"): (el.get("href") or "", el.get("media-type") or "")
        for el in root.iter()
        if _local(el.tag) == "item" and el.get("id")
    }


def list_visuals(path: str | Path) -> list[str]:
    """Embedded image parts (BinData) the document references."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        items = manifest_items(z)
        found = {
            href
            for href, media in items.values()
            if href in names and (media.startswith("image/") or href.lower().endswith(_RASTER_EXT))
        }
        if not found:
            found = {n for n in names if n.startswith("BinData/") and n.lower().endswith(_RASTER_EXT)}
    return sorted(found)


def is_hwpx(path: str | Path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if "mimetype" in names and z.read("mimetype").strip() == b"application/hwp+zip":
                return True
            return bool(section_parts(names))
    except (OSError, zipfile.BadZipFile):
        return False
