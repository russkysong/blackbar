"""Native HWPX: read, redact, harden, proof, and end-to-end export."""

from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

import fitz
import pytest
from PIL import Image

import redactor.service as service
from redactor.hwpx.document import (
    HwpxDocument,
    apply_hwpx_replacements,
    carrier_text,
    harden_hwpx,
    list_visuals,
    read_hwpx_text,
)
from redactor.models import ProposalStatus
from redactor.office.convert import visual_proof_available_for
from redactor.pseudonyms import PseudonymVault
from redactor.session.store import SessionStore

NS = (
    'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
    'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
    'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" '
    'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"'
)

SECTION = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<hs:sec {NS}>
 <hp:p paraPrIDRef="1"><hp:run charPrIDRef="0">
  <hp:secPr><hp:pagePr landscape="WIDELY" width="59528" height="84188">
   <hp:margin header="4252" footer="4252" left="8504" right="8504" top="5668" bottom="4252"/>
  </hp:pagePr></hp:secPr>
  <hp:ctrl><hp:header id="1" applyPageType="BOTH"><hp:subList>
   <hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>Confidential header Globex Industries</hp:t></hp:run></hp:p>
  </hp:subList></hp:header></hp:ctrl>
 </hp:run><hp:run charPrIDRef="1"><hp:t>업무협약서 MEMORANDUM</hp:t></hp:run></hp:p>
 <hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>담당자 김민준<hp:tab/>Contact Helena Vossberg. </hp:t></hp:run>
  <hp:run charPrIDRef="0"><hp:fieldBegin type="HYPERLINK" name="link"><hp:parameters>
   <hp:stringParam name="Path">mailto:helena.vossberg@globex.io</hp:stringParam>
  </hp:parameters></hp:fieldBegin><hp:t>email: helena.vossberg@globex.io</hp:t><hp:fieldEnd/></hp:run></hp:p>
 <hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:tbl rowCnt="2" colCnt="2">
  <hp:tr>
   <hp:tc><hp:subList><hp:p><hp:run charPrIDRef="0"><hp:t>갑: 글로벡스 주식회사</hp:t></hp:run></hp:p></hp:subList>
    <hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/><hp:cellSz width="21260" height="1000"/></hp:tc>
   <hp:tc><hp:subList><hp:p><hp:run charPrIDRef="0"><hp:t>Party A: Globex Industries</hp:t></hp:run></hp:p></hp:subList>
    <hp:cellAddr colAddr="1" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/><hp:cellSz width="21260" height="1000"/></hp:tc>
  </hp:tr>
  <hp:tr>
   <hp:tc><hp:subList><hp:p><hp:run charPrIDRef="0"><hp:t>서명 Signed for both parties</hp:t></hp:run></hp:p></hp:subList>
    <hp:cellAddr colAddr="0" rowAddr="1"/><hp:cellSpan colSpan="2" rowSpan="1"/><hp:cellSz width="42520" height="1000"/></hp:tc>
  </hp:tr>
 </hp:tbl></hp:run></hp:p>
 <hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:pic>
  <hp:sz width="7200" height="3600"/><hp:curSz width="7200" height="3600"/>
  <hc:img binaryItemIDRef="image1"/>
 </hp:pic><hp:t>Seal of the company</hp:t></hp:run>
  <hp:run charPrIDRef="0"><hp:ctrl><hp:footNote><hp:subList>
   <hp:p><hp:run charPrIDRef="0"><hp:t>Footnote: reviewed by Helena Vossberg</hp:t></hp:run></hp:p>
  </hp:subList></hp:footNote></hp:ctrl></hp:run></hp:p>
</hs:sec>
"""

HEADER = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<hh:head {NS}><hh:refList>
 <hh:charProperties><hh:charPr id="0" height="1000" textColor="#000000"/>
  <hh:charPr id="1" height="1600" textColor="#1A1A1A"><hh:bold/></hh:charPr></hh:charProperties>
 <hh:paraProperties><hh:paraPr id="0"><hh:align horizontal="JUSTIFY"/></hh:paraPr>
  <hh:paraPr id="1"><hh:align horizontal="CENTER"/></hh:paraPr></hh:paraProperties>
</hh:refList></hh:head>
"""

CONTENT_HPF = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<opf:package xmlns:opf="http://www.idpf.org/2007/opf/" version="" unique-identifier="" id="">
 <opf:metadata><opf:title>Globex Industries MOU</opf:title><opf:language>ko</opf:language>
  <opf:meta name="creator" content="Helena Vossberg"/><opf:meta name="lastsaveby" content="Helena Vossberg"/>
 </opf:metadata>
 <opf:manifest>
  <opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>
  <opf:item id="section0" href="Contents/section0.xml" media-type="application/xml"/>
  <opf:item id="image1" href="BinData/image1.png" media-type="image/png" isEmbeded="1"/>
 </opf:manifest>
 <opf:spine><opf:itemref idref="header" linear="yes"/><opf:itemref idref="section0" linear="yes"/></opf:spine>
</opf:package>
"""

SENSITIVE = ["Globex Industries", "Helena Vossberg", "helena.vossberg@globex.io"]


def _png(color=(200, 30, 30), size=(60, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def make_hwpx(path: Path) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/hwp+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("version.xml", '<?xml version="1.0" encoding="UTF-8"?><hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version"/>')
        z.writestr("META-INF/container.xml", "<container/>")
        z.writestr("Contents/content.hpf", CONTENT_HPF)
        z.writestr("Contents/header.xml", HEADER)
        z.writestr("Contents/section0.xml", SECTION)
        z.writestr("BinData/image1.png", _png())
        z.writestr("Preview/PrvText.txt", "Globex Industries / Helena Vossberg preview")
        z.writestr("Preview/PrvImage.png", _png((10, 10, 10), (40, 50)))
    return path


@pytest.fixture
def hwpx(tmp_path) -> Path:
    return make_hwpx(tmp_path / "mou.hwpx")


def test_reads_body_cells_header_notes_and_inline_tab(hwpx):
    text = read_hwpx_text(hwpx)
    for piece in (
        "업무협약서 MEMORANDUM",
        "담당자 김민준\tContact Helena Vossberg",
        "갑: 글로벡스 주식회사",
        "Party A: Globex Industries",
        "Confidential header Globex Industries",
        "Footnote: reviewed by Helena Vossberg",
        "Seal of the company",
    ):
        assert piece in text
    assert list_visuals(hwpx) == ["BinData/image1.png"]


def test_edits_are_offset_exact_across_segments_and_paragraphs(hwpx, tmp_path):
    text = read_hwpx_text(hwpx)
    a = text.index("김민준")
    b = text.index("Party A: Globex Industries") + len("Party A: ")
    # one edit crosses the tab control, another spans two table cells
    cross_tab = (a, text.index("Contact") + len("Contact"), "[담당]")
    cross_cells = (text.index("글로벡스"), b + len("Globex"), "[A]")
    out = tmp_path / "out.hwpx"
    apply_hwpx_replacements(hwpx, [cross_tab, cross_cells], out)
    got = read_hwpx_text(out)
    assert "김민준" not in got and "Contact" not in got
    assert "글로벡스" not in got and "Party A: Globex" not in got
    assert "[담당]" in got and "[A]" in got
    assert "Industries" in got  # untouched remainder of the second cell
    with zipfile.ZipFile(out) as z:
        first = z.infolist()[0]
        assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED


def test_edit_outside_text_is_refused(hwpx, tmp_path):
    with pytest.raises(ValueError):
        apply_hwpx_replacements(hwpx, [(10_000, 10_005, "x")], tmp_path / "x.hwpx")


def test_harden_rewrites_preview_and_clears_metadata(hwpx, tmp_path):
    out = tmp_path / "out.hwpx"
    text = read_hwpx_text(hwpx)
    start = text.index("Globex Industries")
    apply_hwpx_replacements(hwpx, [(start, start + len("Globex Industries"), "[ORG]")], out)
    report = harden_hwpx(out)
    assert "Preview/PrvText.txt" in report["cleared_parts"]
    with zipfile.ZipFile(out) as z:
        assert z.read("Preview/PrvText.txt").decode() == read_hwpx_text(out)
        hpf = z.read("Contents/content.hpf").decode()
        assert "Helena Vossberg" not in hpf and "Globex Industries MOU" not in hpf
        preview = Image.open(io.BytesIO(z.read("Preview/PrvImage.png"))).convert("RGB")
        assert preview.size == (40, 50) and preview.getextrema() == ((255, 255),) * 3


def test_carrier_text_reports_field_parameters(hwpx):
    assert "mailto:helena.vossberg@globex.io" in carrier_text(hwpx)


def test_redacting_an_address_scrubs_the_hyperlink_target(hwpx, tmp_path):
    text = read_hwpx_text(hwpx)
    start = text.index("helena.vossberg@globex.io")
    out = tmp_path / "out.hwpx"
    report = apply_hwpx_replacements(hwpx, [(start, start + 25, "[EMAIL]")], out)
    assert report["scrubbed_carriers"] == 1
    assert "helena.vossberg@globex.io" not in carrier_text(out).casefold()


def test_upload_accepts_hwpx_without_libreoffice(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import redactor.office.convert as convert
    from redactor.api.app import create_app

    monkeypatch.setattr(convert, "soffice_status", lambda *a, **k: (False, "blocked"))
    client = TestClient(create_app(sessions_dir=tmp_path / "s"))
    src = make_hwpx(tmp_path / "계약.hwpx")
    resp = client.post(
        "/api/v1/documents",
        files={"file": ("계약.hwpx", src.read_bytes(), "application/hwp+zip")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["meta"]["kind"] == "hwpx"


needs_layout = pytest.mark.skipif(
    not visual_proof_available_for(".hwpx"), reason="dxpdf cannot run in this environment"
)


@needs_layout
def test_layout_proof_keeps_table_columns_and_picture(hwpx, tmp_path):
    from redactor.office.convert import convert_to_pdf

    pdf = convert_to_pdf(hwpx, tmp_path / "proof.pdf")
    with fitz.open(pdf) as doc:
        assert doc.metadata.get("producer") != "Blackbar native text proof"
        page = doc[0]
        assert page.get_images()
        words = {w[4]: w for w in page.get_text("words")}
    # The two cells of the bilingual row sit side by side, not stacked.
    left, right = words["글로벡스"], words["Party"]
    assert right[0] > left[2]
    assert abs(right[1] - left[1]) < 12


@needs_layout
def test_export_redacts_hwpx_and_proof(tmp_path, monkeypatch):
    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)
    store = SessionStore(tmp_path / "sessions")
    src = make_hwpx(tmp_path / "mou.hwpx")
    doc_id = store.create_document("mou.hwpx", src.read_bytes())
    assert store.load(doc_id).meta.kind == "hwpx"
    service.run_detection(store, doc_id, mode="deterministic")
    with store.lock(doc_id):
        state = store.load(doc_id)
        state.proposals = [
            p.model_copy(update={"status": ProposalStatus.ACCEPTED}) for p in state.proposals
        ]
        store.save(doc_id, state)
    surfaces = {p.span.text for p in store.load(doc_id).proposals if p.span}
    assert any("vossberg@globex.io" in s for s in surfaces)

    out, manifest_path, result = service.export_document(store, doc_id, mode="box")
    assert result.safe
    censored = store.censored_office(doc_id, "hwpx")
    body = read_hwpx_text(censored)
    with fitz.open(out) as doc:
        proof = " ".join(page.get_text() for page in doc)
    for s in surfaces:
        assert s not in body and s not in proof
    with zipfile.ZipFile(censored) as z:
        assert z.read("Preview/PrvText.txt").decode() == body
    assert json.loads(manifest_path.read_text())["outputs"] == ["censored.hwpx", "redacted.pdf"]


@pytest.mark.skipif(
    not os.environ.get("REDACTOR_TEST_LOCAL_DOCUMENTS"),
    reason="reads real documents; set REDACTOR_TEST_LOCAL_DOCUMENTS to their folder",
)
def test_real_documents_round_trip_when_present(tmp_path):
    """Owner-machine smoke: the local HWPX samples read, edit and harden."""
    samples = sorted(Path(os.environ["REDACTOR_TEST_LOCAL_DOCUMENTS"]).expanduser().rglob("*.hwpx"))
    if not samples:
        pytest.skip("no local HWPX samples")
    for i, sample in enumerate(samples):
        doc = HwpxDocument(sample)
        ref = next(r for r in doc.paras if r.end - r.start > 8)
        out = tmp_path / f"{i}.hwpx"
        apply_hwpx_replacements(sample, [(ref.start + 2, ref.start + 6, "[X]")], out)
        expected = doc.text[: ref.start + 2] + "[X]" + doc.text[ref.start + 6 :]
        assert read_hwpx_text(out) == expected
        harden_hwpx(out)
