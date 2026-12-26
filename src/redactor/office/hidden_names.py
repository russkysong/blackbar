"""Descriptions and names inside Office files that no page shows.

Alt text, picture and slide names, tooltips, input prompts and Excel page headers are not part of the
reviewed text, so nobody can be asked about them: accepted text is removed from
them outright, and export re-checks the finished file.
"""

from __future__ import annotations

import zipfile
from collections.abc import Iterator
from pathlib import Path

from lxml import etree

from redactor.detection.broken import find_every_form, is_cjk, letters_of
from redactor.office.ooxml_rels import _rewrite_zip

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)

# Free text for people, wherever it occurs.
_TEXT_ATTRS = {"descr", "title", "tooltip", "alt", "altText", "prompt", "promptTitle", "error", "errorTitle"}
# "name" is often a fixed keyword or a reviewed sheet name, so only on these elements.
_NAMED = {"docPr", "cNvPr", "cSld", "section", "custShow", "tag", "docVar"}
_VALUED = {"alias", "tag", "tblCaption", "tblDescription", "docVar", "statusText", "helpText"}
# Text elements: a Hangul picture description, and the page headers Excel only prints.
_TEXT_TAGS = {"shapeComment", "oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter"}
# A bookmark name takes no brackets, and links to it must keep matching.
_ANCHORS = {("bookmarkStart", "name"), ("hyperlink", "anchor")}


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def _ranges(value: str, terms: list[str]) -> list[tuple[int, int]]:
    found: list[tuple[int, int]] = []
    spaced = value.replace("_", " ")
    letters, at = letters_of(spaced)
    for term in terms:
        wanted = letters_of(term)[0]
        if not wanted:
            continue
        found += find_every_form(spaced, term)
        # Nobody reviews these fields, so a distinctive term counts even inside a word.
        if len(wanted) >= (3 if all(map(is_cjk, wanted)) else 6):
            start = letters.find(wanted)
            while start >= 0:
                found.append((at[start], at[start + len(wanted) - 1] + 1))
                start = letters.find(wanted, start + len(wanted))
    merged: list[tuple[int, int]] = []
    for start, end in sorted(found):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def without(value: str, terms: list[str], mark: str = "[REDACTED]") -> str:
    for start, end in reversed(_ranges(value, terms)):
        value = value[:start] + mark + value[end:]
    return value


def _fields(part: str, root) -> Iterator[tuple[object, str | None, str]]:
    """(element, attribute or None for its text, value) of every hidden field."""
    for el in root.iter(etree.Element):
        tag = _local(el.tag)
        if el.text and (tag in _TEXT_TAGS or part == "docProps/app.xml"):
            yield el, None, el.text
        for key, value in el.attrib.items():
            attr = _local(key)
            if (attr in _TEXT_ATTRS or attr == "name" and tag in _NAMED
                    or attr == "val" and tag in _VALUED or (tag, attr) in _ANCHORS):
                yield el, key, value


def _parts(path: Path) -> Iterator[tuple[str, object]]:
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name.endswith((".xml", ".vml")) and name != "[Content_Types].xml":
                try:
                    yield name, etree.fromstring(z.read(name), _PARSER)
                except etree.XMLSyntaxError:
                    continue


def clean(path: Path, terms: list[str]) -> int:
    """Remove every form of ``terms`` from the hidden fields, in place."""
    updates: dict[str, bytes] = {}
    count = 0
    for name, root in _parts(path):
        changed = False
        for el, key, value in list(_fields(name, root)):
            anchor = key is not None and (_local(el.tag), _local(key)) in _ANCHORS
            new = without(value, terms, "REDACTED" if anchor else "[REDACTED]")
            if new == value:
                continue
            if key is None:
                el.text = new
            else:
                el.set(key, new)
            count += 1
            changed = True
        if changed:
            updates[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    if updates:
        _rewrite_zip(path, updates)
    return count


def survivors(path: Path, terms: list[str]) -> list[str]:
    """Accepted text still held by a hidden field of the finished file."""
    return list(dict.fromkeys(
        f"description or name in {part}: {value[start:end]!r}"
        for part, root in _parts(path)
        for _, _, value in _fields(part, root)
        for start, end in _ranges(value, terms)))
