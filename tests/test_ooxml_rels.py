"""OOXML relationship leak: external rel neutralization + gate coverage."""

import zipfile

from redactor.office.ooxml_rels import (
    external_rel_targets,
    neutralize_leaking_rels,
)


def _write_rels_zip(path, rels_xml: bytes):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/_rels/document.xml.rels", rels_xml)


def test_neutralize_removes_all_external_rels(tmp_path):
    path = tmp_path / "x.docx"
    _write_rels_zip(
        path,
        (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="r1" Type="t" Target="https://acme.example/marcus.webb" TargetMode="External"/>'
            '<Relationship Id="r2" Type="t" Target="https://example.com/help" TargetMode="External"/>'
            '<Relationship Id="r3" Type="t" Target="styles.xml"/>'
            "</Relationships>"
        ).encode(),
    )
    assert set(external_rel_targets(path)) == {
        "https://acme.example/marcus.webb",
        "https://example.com/help",
    }

    report = neutralize_leaking_rels(path, ["marcus.webb"])
    assert report["neutralized"] == 1
    assert report["external_kept"] == []
    assert report["external_removed"] == [
        "https://acme.example/marcus.webb",
        "https://example.com/help",
    ]

    assert external_rel_targets(path) == []
    with zipfile.ZipFile(path) as z:
        out = z.read("word/_rels/document.xml.rels").decode()
    assert "TargetMode=\"External\"" not in out
    assert "https://example.com/help" not in out
    assert "styles.xml" in out  # internal relationships untouched


def test_neutralize_handles_no_literals(tmp_path):
    path = tmp_path / "x.docx"
    _write_rels_zip(
        path,
        (
            '<?xml version="1.0"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="r1" Type="t" Target="https://example.com" TargetMode="External"/>'
            "</Relationships>"
        ).encode(),
    )
    report = neutralize_leaking_rels(path, [])
    assert report["neutralized"] == 0
    assert report["external_kept"] == []
    assert report["external_removed"] == ["https://example.com"]
    assert external_rel_targets(path) == []


def test_gate_catches_rels_only_leak_and_neutralization_closes_it(tmp_path):
    """A real .docx whose only copy of an accepted literal lives in a hyperlink
    Target must trip the native-re-read gate, and surgical neutralization must
    then clear it."""
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE as RT

    from redactor.office.service import _native_reread_leaks

    path = tmp_path / "leak.docx"
    doc = Document()
    doc.add_paragraph("See the linked agreement.")
    doc.part.relate_to(
        "https://acme.example/marcus.webb-contract", RT.HYPERLINK, is_external=True
    )
    doc.save(str(path))

    # The literal is nowhere in the visible text — only in a rels Target.
    leaks = _native_reread_leaks("docx", path, ["marcus.webb"])
    assert any("rels-target" in leak for leak in leaks), leaks

    # Surgical neutralization removes it; the gate then passes.
    neutralize_leaking_rels(path, ["marcus.webb"])
    assert _native_reread_leaks("docx", path, ["marcus.webb"]) == []
