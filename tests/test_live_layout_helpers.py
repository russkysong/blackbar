"""Live layout helpers. Collected only when REDACTOR_LIVE_LAYOUT=true.

Default pytest stays on dxpdf,native without .app converters. These checks
spawn real helpers and record which one wrote the PDF.
"""

from __future__ import annotations

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import fitz
import pytest
from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches

from redactor.config import get_settings
from redactor.office import convert
from redactor.office import proof_backends as pb

LIVE = os.environ.get("REDACTOR_LIVE_LAYOUT", "").lower() in {"1", "true", "yes"}
pytestmark = pytest.mark.skipif(
    not LIVE,
    reason="set REDACTOR_LIVE_LAYOUT=true to spawn real layout helpers",
)

SLIDE = "PublicSlideClauseLive"
NOTE = "UniqueSpeakerNoteLive99"
VISIBLE_CELL = "PublicVisibleCellLive"
HIDDEN_CELL = "UniqueHiddenSheetLive99"
VISIBLE_SLIDE = "PublicVisibleSlideLive"
HIDDEN_SLIDE = "UniqueHiddenSlideLive99"
DOCX_BODY = "PublicDocxBodyLive"
DOCX_NOTE = "PublicDocxFootnoteLive"
HTML_TEXT = "IntendedPrintClauseLive"
SVG_FILL = (0xCC, 0x33, 0xAA)
UNRELATED = b"UnrelatedPrintMarker99"


def _enable_apps(monkeypatch, backends: str) -> None:
    monkeypatch.setenv("REDACTOR_PROOF_APP_CONVERTERS", "true")
    monkeypatch.setenv("REDACTOR_PROOF_GUI", "false")
    monkeypatch.setenv("REDACTOR_PROOF_BACKENDS", backends)
    get_settings.cache_clear()
    convert.soffice_status.cache_clear()
    if convert._macos_sandboxed():
        pytest.skip("macOS sandbox cannot spawn layout helpers")


def _pdf_text(path: Path) -> str:
    with fitz.open(path) as doc:
        return "".join(page.get_text() for page in doc)


def _pptx_notes(path: Path) -> Path:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2)).text_frame.text = SLIDE
    slide.notes_slide.notes_text_frame.text = NOTE
    prs.save(str(path))
    return path


def _xlsx_hidden(path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Visible"
    ws["A1"] = VISIBLE_CELL
    hidden = wb.create_sheet("Hidden")
    hidden["A1"] = HIDDEN_CELL
    hidden.sheet_state = "hidden"
    wb.save(str(path))
    return path


def _pptx_hidden_slide(path: Path) -> Path:
    prs = Presentation()
    shown = prs.slides.add_slide(prs.slide_layouts[6])
    shown.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2)).text_frame.text = VISIBLE_SLIDE
    concealed = prs.slides.add_slide(prs.slide_layouts[6])
    concealed.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2)).text_frame.text = HIDDEN_SLIDE
    concealed._element.set("show", "0")
    prs.save(str(path))
    return path


def _docx_with_footnote(tmp_path: Path) -> Path:
    from tests.test_docx_footnotes import _inject_note

    src = tmp_path / "body.docx"
    doc = Document()
    doc.add_paragraph(DOCX_BODY)
    doc.save(src)
    dest = tmp_path / "notes.docx"
    _inject_note(src, dest, part="footnotes", reltype="footnotes", secret=DOCX_NOTE)
    return dest


def _record_chain(monkeypatch, source: Path):
    attempted: list[str] = []
    produced: list[str] = []
    real = pb.iter_proof_backends

    def wrapped(path):
        for backend in real(path):
            yield _Recorder(backend, attempted, produced)

    monkeypatch.setattr(pb, "iter_proof_backends", wrapped)
    return attempted, produced


class _Recorder:
    def __init__(self, inner, attempted: list[str], produced: list[str]):
        self._inner = inner
        self.name = inner.name
        self._attempted = attempted
        self._produced = produced

    def available(self, source: Path) -> bool:
        return self._inner.available(source)

    def convert(self, source: Path, dest: Path, timeout=None) -> Path:
        self._attempted.append(self.name)
        result = self._inner.convert(source, dest, timeout=timeout)
        self._produced.append(self.name)
        return result


def _convert_or_omit(backend, source: Path, dest: Path, needle: str) -> str:
    try:
        backend.convert(source, dest, timeout=90)
    except convert.ConversionError as exc:
        message = str(exc).lower()
        assert "omitted" in message, exc
        return f"refused:{exc}"
    text = _pdf_text(dest)
    assert needle in text
    return f"kept:{backend.name}"


def test_libreoffice_alone_on_notes_hidden_sheet_and_hidden_slide(tmp_path, monkeypatch):
    _enable_apps(monkeypatch, "libreoffice")
    backend = pb.LibreOfficeBackend()
    if not backend.available(tmp_path / "probe.pptx"):
        pytest.skip("LibreOffice helper is not available")
    notes = _convert_or_omit(
        backend, _pptx_notes(tmp_path / "notes.pptx"), tmp_path / "notes.pdf", NOTE
    )
    sheet = _convert_or_omit(
        backend, _xlsx_hidden(tmp_path / "hidden.xlsx"), tmp_path / "hidden.pdf", HIDDEN_CELL
    )
    slide = _convert_or_omit(
        backend,
        _pptx_hidden_slide(tmp_path / "hidden.pptx"),
        tmp_path / "hidden-slide.pdf",
        HIDDEN_SLIDE,
    )
    print(f"LIVE_LO notes={notes} sheet={sheet} slide={slide}")
    assert notes.startswith(("kept:", "refused:"))
    assert sheet.startswith(("kept:", "refused:"))
    assert slide.startswith(("kept:", "refused:"))


def test_chain_preserves_notes_and_records_helper(tmp_path, monkeypatch):
    _enable_apps(monkeypatch, "libreoffice,native")
    src = _pptx_notes(tmp_path / "notes.pptx")
    dest = tmp_path / "chain.pdf"
    attempted, produced = _record_chain(monkeypatch, src)
    convert.convert_to_pdf(src, dest, timeout=90)
    text = _pdf_text(dest)
    assert NOTE in text
    assert SLIDE in text
    print(f"LIVE_CHAIN_NOTES attempted={attempted} produced={produced}")
    assert produced
    assert produced[-1] in {"libreoffice", "native"}
    if produced[-1] == "native":
        assert "libreoffice" in attempted


def test_dxpdf_alone_then_chain_on_docx_footnote(tmp_path, monkeypatch):
    _enable_apps(monkeypatch, "dxpdf,native")
    src = _docx_with_footnote(tmp_path)
    dest = tmp_path / "dxpdf.pdf"
    backend = pb.DxpdfBackend()
    if not backend.available(src):
        pytest.skip("dxpdf helper is not available")
    alone = _convert_or_omit(backend, src, dest, DOCX_NOTE)
    chain = tmp_path / "dxpdf-chain.pdf"
    attempted, produced = _record_chain(monkeypatch, src)
    convert.convert_to_pdf(src, chain, timeout=90)
    text = _pdf_text(chain)
    assert DOCX_BODY in text
    assert DOCX_NOTE in text
    print(f"LIVE_DXPDF alone={alone} attempted={attempted} produced={produced}")
    assert produced[-1] in {"dxpdf", "native"}


def _svg_fill_present(path: Path) -> bool:
    with fitz.open(path) as doc:
        pix = doc[0].get_pixmap()
        n = pix.n
        samples = pix.samples
        for i in range(0, len(samples), n):
            r, g, b = samples[i], samples[i + 1], samples[i + 2]
            if (
                abs(r - SVG_FILL[0]) < 18
                and abs(g - SVG_FILL[1]) < 18
                and abs(b - SVG_FILL[2]) < 18
            ):
                return True
    return False


def test_chromium_print_includes_document_content_not_extra_image(
    tmp_path, monkeypatch
):
    _enable_apps(monkeypatch, "chromium-html,native")
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(UNRELATED)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        src = tmp_path / "print.html"
        src.write_text(
            "<html><body>"
            f"<p>{HTML_TEXT}</p>"
            '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80">'
            f'<rect width="120" height="80" fill="#{SVG_FILL[0]:02X}{SVG_FILL[1]:02X}{SVG_FILL[2]:02X}"/>'
            "</svg>"
            f'<img src="http://127.0.0.1:{port}/unrelated.png" alt="extra">'
            "</body></html>",
            encoding="utf-8",
        )
        dest = tmp_path / "print.pdf"
        attempted, produced = _record_chain(monkeypatch, src)
        convert.convert_to_pdf(src, dest, timeout=40)
    finally:
        server.shutdown()
        server.server_close()

    text = _pdf_text(dest)
    svg_ok = _svg_fill_present(dest)
    print(
        f"LIVE_PRINT attempted={attempted} produced={produced} "
        f"svg_fill={svg_ok} hits={hits}"
    )
    assert HTML_TEXT in text
    assert UNRELATED not in dest.read_bytes()
    assert hits == []
    assert produced
    if produced[-1] == "chromium-html" and not svg_ok:
        pytest.fail(
            "print ran but the intended in-document SVG fill never appeared; "
            "the extra-image check is inconclusive"
        )
