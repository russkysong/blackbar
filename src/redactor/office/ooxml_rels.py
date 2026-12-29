"""OOXML external relationship hardening, plus a rels verification surface.

A censored Office file can still leak an accepted-original literal inside a
relationship *Target* — e.g. a hyperlink to ``https://acme.com/marcus.webb`` or
a ``mailto:marcus.webb@acme.example``. The visible-text and carrier scans never
look there, so without this the leak ships silently.

``external_rel_targets`` exposes every external (http/https/mailto, or
``TargetMode="External"``) Target as a verification surface. ``neutralize_leaking_rels``
now removes every external dereference and also counts accepted literal hits.

Parsing uses the package's own tree module rather than regex, so attribute
order, namespaces, and whitespace do not matter. Concept adapted from
document-redactor's rels hardening; made literal-scoped and gate-covered.
"""

from __future__ import annotations

import os
import re
import tempfile
import zipfile
from pathlib import Path

from ..web._htmltree import Element, fromstring as _fromstring, tostring as _tostring

_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_REL = f"{{{_NS}}}Relationship"
_REL_NAME = "Relationship"


def _rels_parts(zin: zipfile.ZipFile) -> list[str]:
    return [n for n in zin.namelist() if n.endswith(".rels")]


def _is_external(rel: Element) -> bool:
    if (rel.get("TargetMode") or "").lower() == "external":
        return True
    return (rel.get("Target") or "").lower().startswith(("http://", "https://", "mailto:"))


def _parse(data: bytes) -> Element | None:
    try:
        return _fromstring(data)
    except Exception:
        return None


def external_rel_targets(path: str | Path) -> list[str]:
    """Every external relationship Target in the package (verification surface)."""
    path = Path(path)
    out: list[str] = []
    with zipfile.ZipFile(path) as zin:
        for name in _rels_parts(zin):
            root = _parse(zin.read(name))
            if root is None:
                continue
            for rel in root.iter(_REL_NAME):
                target = rel.get("Target") or ""
                if target and _is_external(rel):
                    out.append(target)
    return out


def neutralize_leaking_rels(path: str | Path, literals: list[str]) -> dict:
    """Remove external relationship dereferences. ``neutralized`` counts accepted
    literal hits; ``external_removed`` lists the blocked targets."""
    path = Path(path)
    # Longest-first so a contained literal does not pre-empt a longer overlap.
    patterns = [
        re.compile(re.escape(lit), re.IGNORECASE)
        for lit in sorted((lit for lit in literals if lit and lit.strip()), key=len, reverse=True)
    ]
    updates: dict[str, bytes] = {}
    neutralized = 0
    external_removed: list[str] = []

    with zipfile.ZipFile(path) as zin:
        for name in _rels_parts(zin):
            root = _parse(zin.read(name))
            if root is None:
                continue
            changed = False
            for rel in list(root.iter(_REL_NAME)):
                if not _is_external(rel):
                    continue
                target = rel.get("Target") or ""
                for pat in patterns:
                    neutralized += len(pat.findall(target))
                if target:
                    external_removed.append(target)
                parent = rel.getparent()
                if parent is not None:
                    parent.remove(rel)
                changed = True
            if changed:
                body = _tostring(root, encoding="unicode")
                updates[name] = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + body
                ).encode("utf-8")

    if updates:
        _rewrite_zip(path, updates)
    return {
        "neutralized": neutralized,
        "external_kept": [],
        "external_removed": external_removed,
    }


def _rewrite_zip(path: Path, updates: dict[str, bytes]) -> None:
    """Rewrite the zip with `updates` applied, atomically (same-dir temp)."""
    fd, tmp_name = tempfile.mkstemp(suffix=path.suffix, dir=str(path.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with (
            zipfile.ZipFile(path) as zin,
            zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout,
        ):
            for item in zin.infolist():
                zout.writestr(item, updates.get(item.filename, zin.read(item.filename)))
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
