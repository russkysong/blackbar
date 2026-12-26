"""HTML canonical text + an offset index over the underlying text nodes.

The analog of docx/document.py for HTML: one canonical visible-text string with
a per-character map back to the lxml text nodes (`element.text` / `element.tail`)
so detection results (character offsets) become exact in-place edits. A span may
cross several nodes (a name split across `<b>`/inline tags); the replacement is
emitted at the start node and matched characters are removed from every node it
touches — the same cross-node algorithm proven on DOCX.

Only VISIBLE text enters canonical text: `<script>`/`<style>` bodies and HTML
comments are excluded (they are not shown and are removed entirely by hardening).
Sensitive data hiding in attribute values (a `title`, an `href`) is not visible
text, so it is handled by a carrier scrub on edit and surfaced to the export
gate via `html_carrier_text` — never silently shipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from lxml import etree
from lxml import html as lxml_html

# Block-level tags introduce a newline boundary so adjacent blocks' text does
# not run together for detection ("Acme</p><p>Corp" -> "Acme\nCorp").
_BLOCK_TAGS = frozenset(
    "p div br hr li ul ol tr td th table thead tbody caption "
    "h1 h2 h3 h4 h5 h6 section article aside header footer nav main "
    "blockquote pre figure figcaption dl dt dd form fieldset address title".split()
)
# Tags whose text content is not visible document text.
_SKIP_CONTENT = frozenset({"script", "style", "head", "meta", "link"})
_RESOURCE_ATTRS = frozenset(
    {
        "action",
        "archive",
        "background",
        "base",
        "cite",
        "classid",
        "codebase",
        "data",
        "dynsrc",
        "formaction",
        "href",
        "longdesc",
        "lowsrc",
        "manifest",
        "movie",
        "ping",
        "pluginspage",
        "poster",
        "profile",
        "src",
        "srcdoc",
        "srcset",
        "style",
    }
)


def _maybe_unwrap_edgar(data: bytes) -> bytes:
    """SEC EDGAR exhibit files wrap HTML in <DOCUMENT><TEXT>…</TEXT>."""
    head = data.lstrip()[:64].upper()
    if not head.startswith(b"<DOCUMENT"):
        return data
    match = re.search(br"<TEXT>(.*)</TEXT>", data, flags=re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else data


def _html_has_c1_controls(text: str) -> bool:
    """C1 controls in decoded "UTF-8" mean a mislabelled Windows-1252 page.

    Not when the page holds real CJK text: a valid UTF-8 Korean page (DART
    XHTML) with a few stray C1 characters is still UTF-8, and re-decoding it
    as cp1252 turned every Hangul syllable into mojibake.
    """
    if re.search(r"[\uac00-\ud7a3\u3040-\u30ff\u4e00-\u9fff]", text):
        return False
    return any("\x80" <= char <= "\x9f" for char in text)


def _charset_from_html(data: bytes) -> str | None:
    match = re.search(
        br"charset\s*=\s*[\"']?([a-zA-Z0-9_:-]+)", data[:4096], flags=re.IGNORECASE
    )
    if not match:
        return None
    charset = match.group(1).decode("ascii", "ignore").lower()
    return {
        "iso-8859-1": "cp1252",
        "latin1": "cp1252",
        "latin-1": "cp1252",
        "windows-1252": "cp1252",
    }.get(charset, charset)


def _decode_html_bytes(data: bytes) -> str:
    """Decode unlabeled HTML the way browsers do: Windows-1252, not UTF-8 C1."""
    data = _maybe_unwrap_edgar(data)
    charset = _charset_from_html(data)
    if charset:
        text = data.decode(charset, errors="replace")
        if charset.replace("-", "") in {"utf8", "utf-8"} and _html_has_c1_controls(text):
            return data.decode("cp1252", errors="replace")
        return text
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")
    if _html_has_c1_controls(text):
        return data.decode("cp1252", errors="replace")
    return text


def _parse(path_or_bytes) -> object:
    data = (
        Path(path_or_bytes).read_bytes()
        if isinstance(path_or_bytes, (str, Path))
        else path_or_bytes
    )
    # An XHTML page starts "<?xml version=… encoding=…?>". lxml refuses an
    # already-decoded string that still declares an encoding (DART share-issue
    # reports do this), so the declaration goes once the bytes are decoded.
    text = re.sub(r"\A\s*<\?xml[^>]*\?>", "", _decode_html_bytes(data))
    return lxml_html.fromstring(text)


def _serialize(tree) -> bytes:
    """UTF-8 bytes whose charset declarations say UTF-8.

    A page declared euc-kr (every DART filing, many Korean sites) is decoded
    from that charset, then written back as UTF-8. Leaving the old <meta>
    in place made the next read decode UTF-8 bytes as EUC-KR: mojibake, and
    the proof check refused the upload.
    """
    root = tree.getroottree().getroot() if hasattr(tree, "getroottree") else tree
    for meta in root.iter("meta"):
        if meta.get("charset") is not None:
            meta.set("charset", "utf-8")
        content = meta.get("content")
        if content and re.search(r"charset\s*=", content, flags=re.IGNORECASE):
            meta.set("content", re.sub(r"(?i)charset\s*=\s*[\w:-]+", "charset=utf-8", content))
    return lxml_html.tostring(tree, encoding="utf-8")


def _attr_name(name: str) -> str:
    return name.rsplit("}", 1)[-1].lower()


def _local_attr(name: str) -> str:
    return _attr_name(name).rsplit(":", 1)[-1]


def _css_unescape(value: str) -> str:
    return re.sub(
        r"\\([0-9a-fA-F]{1,6})\s?",
        lambda match: chr(int(match.group(1), 16)),
        value,
    )


def _css_url_value(value: str) -> bool:
    return "url(" in _css_unescape(value).lower()


def _looks_like_url(value: str) -> bool:
    s = value.strip().lower()
    return s.startswith(("http://", "https://", "file://", "mailto:", "//")) or "url=" in s


@dataclass(frozen=True)
class TextNode:
    """A span of canonical text and the lxml node attribute carrying it
    (`text` = text before first child; `tail` = text after this element)."""

    start: int
    end: int  # exclusive
    elem: object
    attr: str  # "text" | "tail"

    def read(self) -> str:
        return getattr(self.elem, self.attr) or ""

    def write(self, value: str) -> None:
        setattr(self.elem, self.attr, value)


class HtmlDocument:
    def __init__(self, path):
        self.path = path
        self.tree = _parse(path)
        self.nodes: list[TextNode] = []
        self._parts: list[str] = []
        self._offset = 0
        self.text = self._build()

    def _emit(self, elem, attr: str, s: str) -> None:
        if not s:
            return
        self.nodes.append(TextNode(self._offset, self._offset + len(s), elem, attr))
        self._parts.append(s)
        self._offset += len(s)

    def _sep(self) -> None:
        # a block boundary owned by no node (edits never target it)
        self._parts.append("\n")
        self._offset += 1

    def _walk(self, elem) -> None:
        tag = elem.tag
        if not isinstance(tag, str) or tag in _SKIP_CONTENT:
            return  # comment / PI / script / style / head metadata
        block = tag in _BLOCK_TAGS
        if block:
            self._sep()
        self._emit(elem, "text", elem.text or "")
        for child in elem:
            self._walk(child)
            # a child's tail is visible parent-flow text (even if the child was
            # a skipped <script>): emit it against the child node.
            self._emit(child, "tail", child.tail or "")
        if block:
            self._sep()

    def _build(self) -> str:
        self._walk(self.tree)
        return "".join(self._parts)


def read_html_text(path) -> str:
    return HtmlDocument(path).text


def html_carrier_text(path) -> str:
    """Non-visible carriers an accepted original could hide in: every attribute
    value plus HTML comment text. The export gate scans this so a sensitive
    literal in a `title`/`href`/comment becomes a loud failure, not a silent
    survivor in the censored file."""
    tree = _parse(path)
    chunks: list[str] = []
    for el in tree.iter():
        if not isinstance(el.tag, str):  # comment / PI
            if el.text:
                chunks.append(el.text)
            continue
        chunks.extend(el.attrib.values())
    return "\n".join(chunks)


def apply_html_replacements(src, edits: list[tuple[int, int, str]], out) -> dict:
    """Apply (start, end, replacement) edits — offsets index read_html_text(src)
    — to a copy of src. Cross-node aware; scrubs accepted originals from
    attribute values and comments. Returns {"applied", "scrubbed_carriers"}."""
    hdoc = HtmlDocument(src)
    n = len(hdoc.text)
    for start, end, _ in edits:
        if not 0 <= start < end <= n + 1:
            raise ValueError(f"edit ({start}, {end}) outside canonical text")

    covered: dict[int, set] = {}
    emit_at: dict[int, dict] = {}
    originals: set[str] = set()
    node_by_id = {id(tn): tn for tn in hdoc.nodes}

    for start, end, replacement in edits:
        originals.add(hdoc.text[start:end])
        for tn in hdoc.nodes:
            if tn.start >= end or tn.end <= start:
                continue
            key = id(tn)
            cov = covered.setdefault(key, set())
            lo = max(start, tn.start) - tn.start
            hi = min(end, tn.end) - tn.start
            cov.update(range(lo, hi))
            if start >= tn.start and replacement:
                emit_at.setdefault(key, {})[start - tn.start] = replacement

    for key, cov in covered.items():
        tn = node_by_id[key]
        emits = emit_at.get(key, {})
        s = tn.read()
        buf = []
        for i, ch in enumerate(s):
            if i in emits:
                buf.append(emits[i])
            if i not in cov:
                buf.append(ch)
        if len(s) in emits:
            buf.append(emits[len(s)])
        tn.write("".join(buf))

    scrubbed = _scrub_html_carriers(hdoc.tree, originals)
    Path(out).write_bytes(_serialize(hdoc.tree))
    return {"applied": len(edits), "scrubbed_carriers": scrubbed}


def _scrub_html_carriers(tree, originals: set[str]) -> int:
    """Remove redacted literals from attribute values and comments — carriers
    the visible canonical text (and thus the offset edits) never covered."""
    literals = sorted((o for o in originals if o.strip()), key=len, reverse=True)
    if not literals:
        return 0
    count = 0
    for el in tree.iter():
        if not isinstance(el.tag, str):  # comment / PI
            if el.text and any(lit in el.text for lit in literals):
                new = el.text
                for lit in literals:
                    new = new.replace(lit, "[REDACTED]")
                el.text = new
                count += 1
            continue
        for name, val in list(el.attrib.items()):
            if any(lit in val for lit in literals):
                for lit in literals:
                    val = val.replace(lit, "[REDACTED]")
                el.set(name, val)
                count += 1
    return count


# Metadata <meta> names whose content is identity/authorship data, cleared on
# hardening (parity with DOCX core-property clearing).
_META_DROP = frozenset(
    {"author", "description", "keywords", "generator", "dc.creator", "dc.title"}
)


def _harden_tree(tree) -> dict:
    n_comments = sum(1 for c in tree.iter() if not isinstance(c.tag, str))
    n_script = len(tree.findall(".//script"))
    n_style = len(tree.findall(".//style"))

    etree.strip_elements(tree, etree.Comment, with_tail=False)
    etree.strip_elements(tree, "script", "style", with_tail=False)

    n_meta = 0
    n_refresh_meta = 0
    for meta in list(tree.findall(".//meta")):
        http_equiv = (meta.get("http-equiv") or "").lower()
        if http_equiv == "refresh":
            parent = meta.getparent()
            if parent is not None:
                parent.remove(meta)
                n_refresh_meta += 1
            continue
        name = (meta.get("name") or meta.get("property") or "").lower()
        content = meta.get("content") or ""
        if name in _META_DROP or (content and _looks_like_url(content)):
            parent = meta.getparent()
            if parent is not None:
                parent.remove(meta)
                n_meta += 1

    n_resource_attrs = 0
    n_handlers = 0
    for el in tree.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in list(el.attrib):
            local = _local_attr(attr)
            if local.startswith("on"):
                del el.attrib[attr]
                n_handlers += 1
            elif (
                local in _RESOURCE_ATTRS
                or _css_url_value(el.attrib[attr])
                or _looks_like_url(el.attrib[attr])
            ):
                del el.attrib[attr]
                n_resource_attrs += 1

    return {
        "comments": n_comments,
        "scripts": n_script,
        "styles": n_style,
        "meta_dropped": n_meta,
        "refresh_meta_dropped": n_refresh_meta,
        "resource_attrs_dropped": n_resource_attrs,
        "handlers_dropped": n_handlers,
    }


def harden_html(path) -> dict:
    """Strip hidden data and dereferenceable resource attributes before shipping
    or converting HTML."""
    path = Path(path)
    tree = _parse(path)
    report = _harden_tree(tree)
    path.write_bytes(_serialize(tree))
    return report


def harden_html_text(html: str) -> str:
    tree = _parse(html.encode("utf-8"))
    _harden_tree(tree)
    return _serialize(tree).decode("utf-8")
