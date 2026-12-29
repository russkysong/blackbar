"""A small HTML tree, written for this pipeline.

The office exporters used to lean on a third-party HTML library for two
things: a parser that tolerates real-world HTML (stray tags, unclosed
<meta>, Windows-1252 bytes) and a node model that keeps comments,
attributes and tails so a redaction can rewrite every carrier of a
surface. This module does both, in a few hundred lines, with the node
API the rest of the package expects:

    root = fromstring(data)          # tolerant parse -> Element
    for el in root.iter(): ...       # walk; comments have a non-str tag
    el.text / el.tail / el.attrib    # the carrier slots
    parent = el.getparent()
    strip_elements(root, Comment, "script", "style", with_tail=False)
    data = tostring(root, encoding="utf-8")   # round-trips

Namespaces, the entity set below, and XML declarations are handled the
way an HTML document actually uses them; this is not a general XML
parser.
"""

from __future__ import annotations

import re
from typing import Iterator

__all__ = ["Comment", "Element", "ParseError", "fromstring", "tostring", "strip_elements"]


# --------------------------------------------------------------------------
# Node model
# --------------------------------------------------------------------------


class _Node:
    __slots__ = ("tag", "attrib", "text", "tail", "children", "parent")

    def __init__(self, tag, parent=None):
        self.tag = tag
        self.attrib: dict[str, str] = {}
        self.text: str | None = None   # text before the first child
        self.tail: str | None = None   # text after this node, before parent's next child
        self.children: list["_Node"] = []
        self.parent: "_Node | None" = parent


class Comment:
    """Marker type: a node whose ``tag`` is this class is a comment."""

    __slots__ = ()


class Element:
    __slots__ = ("_node",)

    def __init__(self, node: _Node):
        self._node = node

    # -- carrier slots ----------------------------------------------------
    @property
    def tag(self):
        return self._node.tag

    @property
    def attrib(self) -> dict[str, str]:
        return self._node.attrib

    @property
    def text(self):
        return self._node.text

    @text.setter
    def text(self, value):
        self._node.text = value

    @property
    def tail(self):
        return self._node.tail

    @tail.setter
    def tail(self, value):
        self._node.tail = value

    # -- tree access ------------------------------------------------------
    def get(self, name, default=None):
        attrib = self._node.attrib
        if name in attrib:
            return attrib[name]
        low = name.lower()
        for k, v in attrib.items():
            if k.lower() == low:
                return v
        return default

    def set(self, name, value) -> None:
        attrib = self._node.attrib
        if name in attrib:
            attrib[name] = value
            return
        low = name.lower()
        for k in attrib:
            if k.lower() == low:
                attrib[k] = value
                return
        attrib[name] = value

    def remove(self, child: "Element") -> None:
        node = child._node
        if node in self._node.children:
            self._node.children.remove(node)
            node.parent = None

    def getparent(self) -> "Element | None":
        return Element(self._node.parent) if self._node.parent else None

    def __iter__(self) -> Iterator["Element"]:
        return iter([Element(c) for c in self._node.children])

    def getroottree(self) -> "_Tree":
        node = self._node
        while node.parent is not None:
            node = node.parent
        return _Tree(node)

    # -- traversal --------------------------------------------------------
    def iter(self, tag: str | None = None) -> Iterator["Element"]:
        stack: list[_Node] = [self._node]
        while stack:
            node = stack.pop()
            if tag is None or (isinstance(node.tag, str) and _local(node.tag) == _local(tag)):
                yield Element(node)
            stack.extend(reversed(node.children))

    def findall(self, path: str) -> list["Element"]:
        return _findall(self, path)


class _Tree:
    __slots__ = ("_root",)

    def __init__(self, root: _Node):
        self._root = root

    def getroot(self) -> Element:
        return Element(self._root)

    def iter(self, tag: str | None = None) -> Iterator[Element]:
        return Element(self._root).iter(tag)

    def findall(self, path: str) -> list[Element]:
        return _findall(Element(self._root), path)


def _local(tag) -> str:
    if not isinstance(tag, str):
        return tag
    return tag.split("}")[-1].lower()


def _findall(el: Element, path: str) -> list[Element]:
    """Support the ``.//name`` and ``name`` shapes the callers use."""
    path = path.strip()
    descendant = path.startswith(".//") or path.startswith("//")
    target = path.lstrip("./").lstrip("/")
    target = target.split("[")[0]
    out: list[Element] = []
    for node in el.iter():
        tag = node.tag
        if not isinstance(tag, str):
            continue
        if descendant:
            if _local(tag) == _local(target) or target == "*":
                out.append(node)
        else:
            if node is el and (_local(tag) == _local(target) or target == "*"):
                out.append(node)
            elif node._node.parent is el._node and (_local(tag) == _local(target) or target == "*"):
                out.append(node)
    return out


# --------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------

_VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
_ENTITIES = {
    "amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'",
    "nbsp": "\u00a0", "copy": "\u00a9", "reg": "\u00ae", "trade": "\u2122",
    "hellip": "\u2026", "mdash": "\u2014", "ndash": "\u2013",
    "lsquo": "\u2018", "rsquo": "\u2019", "ldquo": "\u201c", "rdquo": "\u201d",
    "bull": "\u2022", "middot": "\u00b7", "laquo": "\u00ab", "raquo": "\u00bb",
    "deg": "\u00b0", "para": "\u00b6", "sect": "\u00a7", "dagger": "\u2020",
}
_ENTITY_RE = re.compile(r"&(#x[0-9a-fA-F]+|#\d+|[a-zA-Z][a-zA-Z0-9]*);")
_TAG_RE = re.compile(
    r"<(/?)([a-zA-Z][-a-zA-Z0-9:._]*)((?:\"[^\"]*\"|'[^']*'|[^>\"'])*?)(/?)>", re.S
)
_ATTR_RE = re.compile(
    r"([a-zA-Z_:@][-a-zA-Z0-9_:.]*)(?:\s*=\s*(\"([^\"]*)\"|'([^']*)'|([^\s\"'>]+)))?", re.S
)
_COMMENT_RE = re.compile(r"<!--(.*?)-->", re.S)
_CDATA_RE = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)
_DOCTYPE_RE = re.compile(r"<!DOCTYPE[^>]*>", re.I)
_PROCESSING_RE = re.compile(r"<\?.*?\?>", re.S)


class ParseError(Exception):
    pass


def _unescape(text: str) -> str:
    def repl(m):
        ent = m.group(1)
        if ent[:2] in ("#x", "#X"):
            return chr(int(ent[2:], 16))
        if ent.startswith("#"):
            return chr(int(ent[1:]))
        return _ENTITIES.get(ent.lower(), m.group(0))

    return _ENTITY_RE.sub(repl, text)


def _decode(data) -> str:
    """Best-effort decode: declared charset, then utf-8, then cp1252."""
    if isinstance(data, str):
        return data
    m = re.search(rb"charset=[\"']?([a-zA-Z0-9_-]+)", data[:2048], re.I)
    if m:
        try:
            return data.decode(m.group(1).decode("ascii"))
        except (UnicodeDecodeError, LookupError):
            pass
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def fromstring(data) -> Element:
    """Tolerant parse of an HTML fragment or document."""
    text = _decode(data)
    text = _DOCTYPE_RE.sub("", text)
    text = _PROCESSING_RE.sub("", text)

    root = _Node("#document")
    stack: list[_Node] = [root]
    pos, n = 0, len(text)

    def add_text(chunk: str):
        if not chunk:
            return
        node = stack[-1]
        value = _unescape(chunk)
        if node.text is None and not node.children:
            node.text = value
        elif node.children:
            last = node.children[-1]
            last.tail = (last.tail or "") + value
        else:
            node.text = (node.text or "") + value

    while pos < n:
        lt = text.find("<", pos)
        if lt == -1:
            add_text(text[pos:])
            break
        add_text(text[pos:lt])

        cm = _COMMENT_RE.match(text, lt)
        if cm:
            comment = _Node(Comment, parent=stack[-1])
            comment.text = cm.group(1)
            stack[-1].children.append(comment)
            pos = cm.end()
            continue

        cdata = _CDATA_RE.match(text, lt)
        if cdata:
            add_text(cdata.group(1))
            pos = cdata.end()
            continue

        tag = _TAG_RE.match(text, lt)
        if not tag:
            add_text(text[lt])
            pos = lt + 1
            continue

        closing, name, attr_blob, selfclose = tag.groups()
        pos = tag.end()

        if closing:
            # a closing tag may carry a prefix: </r:Relationship>
            cname = _split_attr(name)[1]
            for i in range(len(stack) - 1, 0, -1):
                opentag = stack[i].tag
                if isinstance(opentag, str) and _split_tag(opentag)[1] == cname:
                    del stack[i:]
                    break
            continue

        node = _Node(name, parent=stack[-1])
        for am in _ATTR_RE.finditer(attr_blob or ""):
            attr = am.group(1)
            val = am.group(3) or am.group(4) or am.group(5) or ""
            # tolerate backslash-escaped quotes inside a quoted value
            val = val.replace('\\"', '"').replace("\\'", "'")
            node.attrib[attr] = _unescape(val)
        stack[-1].children.append(node)
        if not selfclose and name not in _VOID:
            stack.append(node)

    return Element(root)


# --------------------------------------------------------------------------
# Serialization
# --------------------------------------------------------------------------


def _escape_text(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _escape_attr(value: str) -> str:
    return value.replace("&", "&amp;").replace('"', "&quot;")


def _split_tag(tag: str):
    """``{ns}local`` -> ``(ns, local)``; HTML tags have no namespace."""
    if isinstance(tag, str) and tag.startswith("{"):
        ns, _, local = tag[1:].partition("}")
        return ns, local
    return None, tag


def _split_attr(name: str):
    if ":" in name:
        prefix, _, local = name.partition(":")
        return prefix, local
    return None, name


_NS_DECL_RE = re.compile(r'xmlns(:[A-Za-z0-9_.-]+)?\s*=')


def _collect_ns_decls(node: _Node) -> dict[str, str]:
    """Map prefix -> uri from the ``xmlns`` attributes in the tree.

    ``xmlns="..."`` (no prefix) registers the default namespace; an empty
    mapping means the document uses no namespaces.
    """
    decls: dict[str, str] = {}
    stack = [node]
    while stack:
        cur = stack.pop()
        for name, val in cur.attrib.items():
            if name == "xmlns":
                decls[""] = val
            elif name.startswith("xmlns:"):
                decls[name[len("xmlns:") :]] = val
        stack.extend(cur.children)
    return decls


def _serialize(node: _Node, out: list[str], nsmap: dict[str, str], is_root: bool = False):
    if node.tag is Comment:
        out.append(f"<!--{node.text or ''}-->")
        return
    if node.tag == "#document":
        first = True
        for child in node.children:
            _serialize(child, out, nsmap, is_root=first)
            first = False
        return

    ns, local = _split_tag(node.tag)
    qname = _qname(node.tag, nsmap, ns)

    out.append(f"<{qname}")
    for name, val in node.attrib.items():
        if name == "xmlns" or name.startswith("xmlns:"):
            continue  # declarations are emitted once, on the root
        ansp, alocal = _split_attr(name)
        aq = _qname(name, nsmap, ansp) if ansp else alocal
        out.append(f' {aq}="{_escape_attr(val)}"')
    # re-declare namespaces on the root
    if is_root:
        for prefix, uri in nsmap.items():
            out.append(f' xmlns{":" + prefix if prefix else ""}="{uri}"')

    if node.tag in _VOID and not node.children and not node.text:
        out.append(">")
        if node.tail:
            out.append(_escape_text(node.tail))
        return
    out.append(">")

    if node.text:
        out.append(_escape_text(node.text))
    for child in node.children:
        _serialize(child, out, nsmap)
    out.append(f"</{qname}>")

    if node.tail and not is_root:
        out.append(_escape_text(node.tail))


def _qname(tag: str, nsmap: dict[str, str], ns: str | None) -> str:
    if ns is None:
        return tag
    for prefix, uri in nsmap.items():
        if uri == ns:
            return f"{prefix}:{tag.split('}')[-1]}" if prefix else tag.split("}")[-1]
    return f"ns0:{tag.split('}')[-1]}"


def tostring(el, encoding: str | None = None) -> bytes | str:
    """Serialize a node (or tree) back to text."""
    node = el._node if isinstance(el, Element) else el
    nsmap = _collect_ns_decls(node)
    out: list[str] = []
    _serialize(node, out, nsmap, is_root=True)
    text = "".join(out)
    if encoding is None or encoding == "unicode":
        return text
    return text.encode(encoding)


# --------------------------------------------------------------------------
# strip_elements
# --------------------------------------------------------------------------


def strip_elements(el: Element, *tags, with_tail: bool = True) -> None:
    """Remove nodes whose tag matches one of ``tags``.

    ``tags`` may be the :data:`Comment` marker or a tag-name string.
    ``with_tail=False`` keeps the removed node's tail text (it is merged
    into the previous sibling or the parent's text).
    """
    root = el._node
    targets = {t for t in tags}

    def walk(node: _Node):
        keep = []
        for child in node.children:
            if child.tag in targets:
                if with_tail:
                    pass  # drop tail with the node
                else:
                    tail = child.tail or ""
                    if keep:
                        keep[-1].tail = (keep[-1].tail or "") + tail
                    else:
                        node.text = (node.text or "") + tail
                continue
            walk(child)
            keep.append(child)
        node.children = keep

    walk(root)