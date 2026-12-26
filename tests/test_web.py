"""Wave W4: HTML + Markdown censored replacement and extraction-safe PDF proof.

HTML is redacted via a deep visible-text-node walk with offset-exact, cross-tag
edits (the DOCX model); sensitive data in attributes/comments is scrubbed and
surfaced to the export gate. Markdown is a flat-text splice; its proof is
rendered MD -> HTML -> PDF.
"""

import pytest

from redactor.office.convert import proof_available_for
from redactor.web.html_doc import (
    HtmlDocument,
    apply_html_replacements,
    harden_html,
    html_carrier_text,
    read_html_text,
)
from redactor.web.md_doc import apply_md_replacements, md_to_html, read_md_text

proof = pytest.mark.skipif(
    not proof_available_for(".html"), reason="no PDF proof backend for HTML/Markdown"
)


# --- HTML canonical text + offset index -------------------------------------


def test_html_canonical_covers_visible_excludes_script_comment(tmp_path):
    path = tmp_path / "a.html"
    path.write_text(
        "<html><head><title>T</title><style>.x{color:red}</style></head>"
        "<body><p>Hello <b>Margaret</b> Ellison.</p>"
        "<script>var secret='SHOULDNOTAPPEAR';</script>"
        "<!-- HIDDENCOMMENT --></body></html>",
        encoding="utf-8",
    )
    ddoc = HtmlDocument(path)
    assert "Margaret Ellison" in ddoc.text  # joined across <b> + tail
    assert "SHOULDNOTAPPEAR" not in ddoc.text  # script body excluded
    assert "HIDDENCOMMENT" not in ddoc.text  # comment excluded
    # offset invariant detection relies on
    for tn in ddoc.nodes:
        assert ddoc.text[tn.start : tn.end] == tn.read()


def test_html_decodes_windows1252_smart_punctuation(tmp_path):
    """SEC exhibits are often unlabeled Windows-1252, not UTF-8 C1 controls."""
    path = tmp_path / "cp1252.html"
    path.write_bytes(
        b"<html><body><p>The Company"
        + bytes([0x92])
        + b"s obligations survive.</p></body></html>"
    )
    text = read_html_text(path)
    assert "Company\u2019s obligations" in text
    assert "\x92" not in text
    assert "\x80" not in text


def test_html_reads_edgar_document_wrapper(tmp_path):
    path = tmp_path / "ex.htm"
    path.write_text(
        "<DOCUMENT>\n<TYPE>EX-10.1\n<FILENAME>x.htm\n<TEXT>\n"
        "<html><body><p>VisiblePartyName shall pay.</p></body></html>\n"
        "</TEXT></DOCUMENT>",
        encoding="utf-8",
    )
    assert "VisiblePartyName shall pay." in read_html_text(path)


def test_html_cross_tag_replacement(tmp_path):
    src = tmp_path / "a.html"
    src.write_text("<p>Hello <b>Margaret</b> <i>Ellison</i> signed.</p>", encoding="utf-8")
    text = read_html_text(src)
    start = text.index("Margaret Ellison")
    out = tmp_path / "out.html"
    report = apply_html_replacements(src, [(start, start + len("Margaret Ellison"), "[X]")], out)
    assert report["applied"] == 1
    blob = out.read_text(encoding="utf-8")
    assert "Margaret" not in blob and "Ellison" not in blob
    assert "[X]" in blob
    assert "signed" in blob  # untouched content survives


def test_html_attribute_and_comment_carrier_scrub(tmp_path):
    src = tmp_path / "a.html"
    src.write_text(
        "<p>Client <b>Vossberg</b>.</p>"
        "<a href='https://x.example' title='Vossberg'>link</a>"
        "<!-- note: Vossberg -->",
        encoding="utf-8",
    )
    text = read_html_text(src)
    start = text.index("Vossberg")
    out = tmp_path / "out.html"
    report = apply_html_replacements(src, [(start, start + len("Vossberg"), "[X]")], out)
    assert report["scrubbed_carriers"] >= 2  # title attribute + comment
    blob = out.read_text(encoding="utf-8")
    assert "Vossberg" not in blob  # gone from visible text, attribute, and comment


def test_html_carrier_text_reads_attrs_and_comments(tmp_path):
    path = tmp_path / "a.html"
    path.write_text(
        "<a title='SECRET_ATTR' href='https://h.example'>x</a><!-- SECRET_COMMENT -->",
        encoding="utf-8",
    )
    blob = html_carrier_text(path)
    assert "SECRET_ATTR" in blob
    assert "SECRET_COMMENT" in blob


def test_harden_html_strips_comments_scripts_meta_resources(tmp_path):
    path = tmp_path / "a.html"
    path.write_text(
        "<html><head>"
        "<meta name='author' content='Jane Doe'>"
        "<meta name='description' content='secret summary'>"
        "<meta http-equiv='refresh' content='0;url=https://internal.example/secret-id'>"
        "</head><body><!-- c --><script>x=1</script><style>.a{}</style>"
        "<img src='file:///etc/passwd' srcset='http://127.0.0.1/a 1x' onerror='alert(1)'>"
        "<a href='https://tracker.example/x' style='background:url(http://127.0.0.1/b)'>"
        "link</a><p>Visible</p></body></html>",
        encoding="utf-8",
    )
    report = harden_html(path)
    assert report["comments"] >= 1 and report["scripts"] >= 1 and report["styles"] >= 1
    assert report["meta_dropped"] >= 2
    assert report["refresh_meta_dropped"] >= 1
    assert report["resource_attrs_dropped"] >= 4
    assert report["handlers_dropped"] >= 1
    blob = path.read_text(encoding="utf-8")
    assert "Jane Doe" not in blob and "secret summary" not in blob
    assert "x=1" not in blob
    assert "file:///etc/passwd" not in blob
    assert "127.0.0.1" not in blob
    assert "tracker.example" not in blob
    assert "internal.example" not in blob
    assert "onerror" not in blob
    assert "Visible" in blob  # content preserved


def test_harden_html_strips_legacy_and_css_url_fetch_attrs(tmp_path):
    path = tmp_path / "legacy.html"
    path.write_text(
        "<html><body><p>Visible</p>"
        "<object codebase='http://127.0.0.1/code' classid='http://127.0.0.1/cls' "
        "archive='http://127.0.0.1/a.jar'></object>"
        "<svg xmlns:xlink='http://www.w3.org/1999/xlink'>"
        "<rect fill='url(http://127.0.0.1/paint)' xlink:href='http://127.0.0.1/use'/>"
        "</svg></body></html>",
        encoding="utf-8",
    )
    report = harden_html(path)
    assert report["resource_attrs_dropped"] >= 1
    blob = path.read_text(encoding="utf-8")
    assert "Visible" in blob
    assert "127.0.0.1" not in blob
    assert "url(" not in blob


def test_harden_html_strips_iframe_srcdoc_scripts(tmp_path):
    """Nested HTML in iframe srcdoc must not keep executable script for Chromium."""
    path = tmp_path / "frame.html"
    path.write_text(
        "<html><body><p>Visible</p>"
        "<iframe srcdoc='<script>fetch(\"http://127.0.0.1:9/sentinel\")</script>'>"
        "</iframe></body></html>",
        encoding="utf-8",
    )
    harden_html(path)
    blob = path.read_text(encoding="utf-8")
    assert "Visible" in blob
    assert "fetch(" not in blob
    assert "127.0.0.1" not in blob


def test_harden_html_strips_smil_to_and_css_escaped_url(tmp_path):
    path = tmp_path / "smil.html"
    path.write_text(
        "<html><body><p>Visible</p>"
        "<svg><set attributeName='href' to='http://127.0.0.1:9/probe'></set>"
        "<rect fill='u\\72l(http://127.0.0.1:9/paint)'/></svg>"
        "</body></html>",
        encoding="utf-8",
    )
    harden_html(path)
    blob = path.read_text(encoding="utf-8")
    assert "Visible" in blob
    assert "127.0.0.1" not in blob
    assert "url(" not in blob.lower()


# --- Markdown ----------------------------------------------------------------


def test_md_canonical_is_raw_and_splice(tmp_path):
    src = tmp_path / "a.md"
    src.write_text("# Deal\n\nBetween **Vossberg Holdings LLC** and client.\n", encoding="utf-8")
    text = read_md_text(src)
    assert "Vossberg Holdings LLC" in text
    start = text.index("Vossberg Holdings LLC")
    out = tmp_path / "out.md"
    apply_md_replacements(src, [(start, start + len("Vossberg Holdings LLC"), "[ORG]")], out)
    new = out.read_text(encoding="utf-8")
    assert "Vossberg" not in new
    assert "[ORG]" in new
    assert new.startswith("# Deal")  # structure preserved


def test_md_to_html_renders():
    html = md_to_html("# Title\n\n- a\n- b\n")
    assert "<h1" in html.lower()
    assert "<li" in html.lower()


def test_md_to_html_strips_resource_attrs():
    html = md_to_html(
        "[link](http://127.0.0.1:9/x)\n\n"
        "![alt](file:///etc/passwd)\n\n"
        "<img src='https://tracker.example/x' onload='evil()'>"
        "<meta http-equiv='refresh' content='0;url=https://internal.example/leak'>"
    )
    assert "127.0.0.1" not in html
    assert "file:///etc/passwd" not in html
    assert "tracker.example" not in html
    assert "internal.example" not in html
    assert "onload" not in html


# --- End-to-end export (soffice-gated) --------------------------------------


def _accept_all_via_search(store, doc_id, surface):
    import redactor.service as service

    return service.redact_text_everywhere(store, doc_id, surface)


@pytest.fixture
def isolated_vault(tmp_path, monkeypatch):
    import redactor.service as service
    from redactor.pseudonyms import PseudonymVault

    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)
    return vault


@proof
def test_native_html_proof_accepts_windows1252_exhibit(tmp_path):
    from redactor.office.convert import convert_to_pdf

    paragraph = ("The Executive shall devote full business time. " * 8).encode("ascii")
    src = tmp_path / "ex.html"
    src.write_bytes(
        b"<html><body><p>Counsel for "
        + bytes([0x93])
        + b"Parent"
        + bytes([0x94])
        + b" agrees. "
        + paragraph
        + b"</p></body></html>"
    )
    harden_html(src)
    out = tmp_path / "proof.pdf"
    convert_to_pdf(src, out)
    import fitz

    blob = " ".join(page.get_text() for page in fitz.open(out))
    assert "Parent" in blob
    assert "Executive shall devote" in blob


@proof
def test_html_export_extraction_safe(tmp_path):
    import fitz

    import redactor.service as service
    from redactor.session.store import SessionStore

    org = "Vossberg Holdings LLC"
    html = (
        f"<html><body><h1>Agreement</h1>"
        f"<p>Between <b>{org}</b> and the client.</p>"
        f"<a href='https://x.example' title='{org}'>site</a>"
        f"<!-- internal note: {org} --></body></html>"
    )
    src = tmp_path / "deal.html"
    src.write_text(html, encoding="utf-8")
    store = SessionStore(tmp_path / "s")
    doc_id = store.create_document("deal.html", src.read_bytes())
    assert store.load(doc_id).meta.kind == "html"
    assert store.source_proof_pdf(doc_id).is_file()

    assert _accept_all_via_search(store, doc_id, org)
    out, _, result = service.export_document(store, doc_id, mode="box")
    assert result.safe
    proof = " ".join(p.get_text() for p in fitz.open(out))
    assert org not in proof
    censored = store.censored_office(doc_id, "html").read_text(encoding="utf-8")
    assert org not in censored  # visible, title attribute, and comment all gone


@proof
def test_md_export_extraction_safe_replace_mode(tmp_path, isolated_vault):
    import fitz

    import redactor.service as service
    from redactor.models import ProposalStatus
    from redactor.session.store import SessionStore

    org = "Vossberg Holdings LLC"
    # Plain prose (no bold markers around the org) so deterministic detection
    # tags it ORG -> the vault generates a real company-name fake.
    md = f"# Agreement\n\nAgreement between {org} and the client.\n\n{org} is the seller.\n"
    src = tmp_path / "deal.md"
    src.write_text(md, encoding="utf-8")
    store = SessionStore(tmp_path / "s")
    doc_id = store.create_document("deal.md", src.read_bytes())
    assert store.load(doc_id).meta.kind == "md"

    service.run_detection(store, doc_id, mode="deterministic")
    with store.lock(doc_id):
        s = store.load(doc_id)
        s.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED}) for p in s.proposals
        ]
        store.save(doc_id, s)
    assert any(p.span and org in p.span.text for p in store.load(doc_id).proposals)

    out, _, result = service.export_document(store, doc_id, mode="replace")
    assert result.safe
    proof = " ".join(p.get_text() for p in fitz.open(out))
    assert org not in proof
    censored = store.censored_office(doc_id, "md").read_text(encoding="utf-8")
    assert org not in censored
    assert censored.startswith("# Agreement")  # markdown structure intact
