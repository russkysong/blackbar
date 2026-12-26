"""Image content follows one label rule, and whole pictures / pages can be
redacted outright.

- Black out: image content gets plain black boxes.
- Label: image content gets black boxes carrying the same alias the text uses.
- Replace: text gets stand-ins; image content (scans, pictures, whole pages)
  keeps the Label-style alias. A stand-in is never typed onto pixels.
- Whole page (PDF): the page is swapped for a blank one, then boxed.
- Whole image: every pixel of the picture is destroyed.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import redactor.service as service
from redactor.api.app import create_app
from redactor.ocr.engine import tesseract_available

tess = pytest.mark.skipif(not tesseract_available(), reason="tesseract not available")


@pytest.fixture(autouse=True)
def deterministic_mode(monkeypatch, tmp_path):
    from redactor.pseudonyms import PseudonymVault

    monkeypatch.setattr(service, "choose_mode", lambda settings, deep=None, level=None, **kw: ("deterministic", []))
    vault = PseudonymVault(tmp_path / "vault.json")
    monkeypatch.setattr(service, "get_vault", lambda: vault)


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(sessions_dir=tmp_path / "sessions"))


def _photo_png(size=(400, 300)) -> bytes:
    """A busy picture: every pixel row differs, so any survivor is visible."""
    img = Image.new("RGB", size)
    draw = ImageDraw.Draw(img)
    for y in range(size[1]):
        draw.line([(0, y), (size[0], y)], fill=(y % 256, 255, 0))  # never neutral grey
    draw.text((20, 20), "Vossberg Holdings LLC", fill="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _neutral(colour) -> bool:
    """Black, white or grey: label antialiasing, never the green picture."""
    return max(colour[:3]) - min(colour[:3]) < 24


def _two_page_pdf(path: Path) -> None:
    doc = fitz.open()
    p0 = doc.new_page(width=595, height=842)
    p0.insert_text((72, 100), "This Agreement is made with Vossberg Holdings LLC.", fontsize=11)
    p0.insert_text((72, 130), "Governing terms follow on the next page.", fontsize=11)
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 80), "Exhibit A photo of Vossberg Holdings LLC premises.", fontsize=11)
    p1.insert_image(fitz.Rect(100, 200, 500, 500), stream=_photo_png())
    doc.save(path)
    doc.close()


def _upload(client, path: Path, mime="application/pdf") -> str:
    with open(path, "rb") as f:
        resp = client.post("/api/v1/documents", files={"file": (path.name, f, mime)})
    assert resp.status_code == 200, resp.text
    return resp.json()["meta"]["id"]


def _export(client, doc_id, mode):
    resp = client.post(f"/api/v1/documents/{doc_id}/export",
                       json={"mode": mode, "require_all_reviewed": False})
    assert resp.status_code == 200, resp.text
    pdf = client.get(resp.json()["redacted_url"].split("?")[0])
    assert pdf.status_code == 200
    return resp.json(), fitz.open(stream=pdf.content, filetype="pdf")


def _pdf_doc(client, tmp_path):
    path = tmp_path / "exhibit.pdf"
    _two_page_pdf(path)
    return _upload(client, path)


# --- PDF: whole pictures ------------------------------------------------------


def test_pdf_images_are_listed_with_their_rectangles(client, tmp_path):
    doc_id = _pdf_doc(client, tmp_path)
    images = client.get(f"/api/v1/documents/{doc_id}/images").json()["images"]
    assert len(images) == 1
    image = images[0]
    assert image["page"] == 1
    assert (round(image["x0"]), round(image["y0"]), round(image["x1"]), round(image["y1"])) == (100, 200, 500, 500)


def test_region_rectangle_comes_from_the_file_not_the_client(client, tmp_path):
    doc_id = _pdf_doc(client, tmp_path)
    resp = client.post(f"/api/v1/documents/{doc_id}/regions", json={"scope": "image", "image": 0})
    assert resp.status_code == 200, resp.text
    proposal = resp.json()
    assert proposal["scope"] == "image" and proposal["status"] == "accepted"
    assert proposal["boxes"][0]["page"] == 1
    # Asking twice reuses the same redaction.
    again = client.post(f"/api/v1/documents/{doc_id}/regions", json={"scope": "image", "image": 0}).json()
    assert again["id"] == proposal["id"]
    # And it cannot be resized into something smaller.
    patched = client.patch(f"/api/v1/documents/{doc_id}/proposals/{proposal['id']}",
                           json={"boxes": [{"page": 1, "x0": 100, "y0": 200, "x1": 110, "y1": 210}]})
    assert patched.status_code == 400


def test_region_requests_are_validated(client, tmp_path):
    doc_id = _pdf_doc(client, tmp_path)
    url = f"/api/v1/documents/{doc_id}/regions"
    assert client.post(url, json={"scope": "image", "image": 5}).status_code == 400
    assert client.post(url, json={"scope": "page", "page": 9}).status_code == 400
    assert client.post(url, json={"scope": "paragraph"}).status_code == 400


@pytest.mark.parametrize("mode", ["box", "label", "replace"])
def test_whole_image_destroys_every_pixel(client, tmp_path, mode):
    doc_id = _pdf_doc(client, tmp_path)
    client.post(f"/api/v1/documents/{doc_id}/regions", json={"scope": "image", "image": 0})
    _, out = _export(client, doc_id, mode)
    page = out[1]
    pix = page.get_pixmap(clip=fitz.Rect(102, 202, 498, 498), dpi=72)
    samples = pix.samples
    # Only black and (for the label) white remain: none of the gradient.
    colours = {tuple(samples[i:i + 3]) for i in range(0, len(samples), 3)}
    assert all(_neutral(c) for c in colours), list(colours)[:8]
    text = page.get_text()
    assert ("Image redacted" in text) == (mode != "box")
    # The rest of the page is untouched.
    assert "Exhibit A photo" in text


# --- PDF: whole pages -----------------------------------------------------------


@pytest.mark.parametrize("mode", ["box", "label", "replace"])
def test_whole_page_is_replaced_by_a_blank_black_page(client, tmp_path, mode):
    doc_id = _pdf_doc(client, tmp_path)
    resp = client.post(f"/api/v1/documents/{doc_id}/regions", json={"scope": "page", "page": 1})
    assert resp.status_code == 200, resp.text
    body, out = _export(client, doc_id, mode)
    page = out[1]
    assert not page.get_images(full=True)
    text = " ".join(page.get_text().split())
    assert text == ("" if mode == "box" else "Page redacted")
    assert "Vossberg" in out[0].get_text()  # page 1 untouched
    assert out.page_count == 2
    manifest = client.get(body["manifest_url"].split("?")[0]).json()
    assert any("Whole page(s) [2]" in note for note in manifest["notes"])


def test_text_redactions_on_a_wiped_page_do_not_draw_labels_there(client, tmp_path):
    doc_id = _pdf_doc(client, tmp_path)
    made = client.post(f"/api/v1/documents/{doc_id}/redact-text",
                       json={"text": "Vossberg Holdings LLC"}).json()["proposals"]
    assert {box["page"] for p in made for box in p["boxes"]} == {0, 1}
    client.post(f"/api/v1/documents/{doc_id}/regions", json={"scope": "page", "page": 1})
    labels = client.get(f"/api/v1/documents/{doc_id}/style-labels?mode=label").json()["labels"]
    alias = labels[made[0]["id"]]
    _, out = _export(client, doc_id, "label")
    assert " ".join(out[1].get_text().split()) == "Page redacted"
    page0 = out[0].get_text()
    assert "Vossberg" not in page0 and alias in page0


# --- Replace style never types onto pixels ----------------------------------------


def test_replace_style_labels_image_regions_and_replaces_text(client, tmp_path):
    doc_id = _pdf_doc(client, tmp_path)
    client.post(f"/api/v1/documents/{doc_id}/redact-text", json={"text": "Vossberg Holdings LLC"})
    region = client.post(f"/api/v1/documents/{doc_id}/regions", json={"scope": "image", "image": 0}).json()

    labels = client.get(f"/api/v1/documents/{doc_id}/style-labels?mode=replace").json()["labels"]
    assert labels[region["id"]] == "Image redacted"

    body, out = _export(client, doc_id, "replace")
    text = out[0].get_text() + out[1].get_text()
    assert "Vossberg" not in text
    assert "Image redacted" in text
    legend = client.get(body["legend_url"].split("?")[0]).json()
    rows = legend if isinstance(legend, list) else legend.get("rows", legend.get("entries", []))
    assert region["id"] not in json.dumps(rows)


@tess
def test_scanned_page_uses_label_in_replace_style(client, tmp_path):
    img = Image.new("RGB", (1400, 300), "white")
    draw = ImageDraw.Draw(img)
    from PIL import ImageFont

    font = ImageFont.truetype(io.BytesIO(fitz.Font("helv").buffer), 48)
    draw.text((40, 100), "Signed by Vossberg Holdings LLC", fill="black", font=font)
    png = tmp_path / "scan.png"
    img.save(png)
    doc_id = _upload(client, png, "image/png")
    detected = client.post(f"/api/v1/documents/{doc_id}/detect", json={})
    assert detected.status_code == 200
    import time

    for _ in range(300):
        if client.get(f"/api/v1/jobs/{doc_id}").json()["status"] in ("done", "error"):
            break
        time.sleep(0.2)
    made = client.post(f"/api/v1/documents/{doc_id}/redact-text", json={"text": "Vossberg"}).json()["proposals"]
    if not made:
        pytest.skip("OCR did not read the test name")
    labels = client.get(f"/api/v1/documents/{doc_id}/style-labels?mode=replace").json()["labels"]
    fake = service.get_vault().get_or_create("Vossberg", made[0]["span"]["category"])
    assert all(label != fake for label in labels.values())
    client.patch(f"/api/v1/documents/{doc_id}/proposals",
                 json={"ids": [p["id"] for p in client.get(f"/api/v1/documents/{doc_id}/proposals").json()["proposals"]],
                       "status": "rejected"})
    client.patch(f"/api/v1/documents/{doc_id}/proposals/{made[0]['id']}", json={"status": "accepted"})
    resp = client.post(f"/api/v1/documents/{doc_id}/export",
                       json={"mode": "replace", "acknowledge_scanned": True})
    assert resp.status_code == 200, resp.text
    out = fitz.open(stream=client.get(resp.json()["redacted_url"].split("?")[0]).content, filetype="pdf")
    assert fake not in out[0].get_text()


# --- Office pictures ----------------------------------------------------------------


def _docx_with_picture(path: Path) -> None:
    from docx import Document
    from docx.shared import Inches

    picture = path.parent / "photo.png"
    picture.write_bytes(_photo_png())
    doc = Document()
    doc.add_paragraph("See the attached photo of the premises.")
    doc.add_picture(str(picture), width=Inches(4))
    doc.save(str(path))


def test_office_pictures_are_listed_and_served(client, tmp_path):
    docx = tmp_path / "deal.docx"
    _docx_with_picture(docx)
    doc_id = _upload(client, docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    images = client.get(f"/api/v1/documents/{doc_id}/images").json()["images"]
    assert len(images) == 1 and images[0]["part"].startswith("word/media/")
    assert (images[0]["width"], images[0]["height"]) == (400, 300)
    served = client.get(f"/api/v1/documents/{doc_id}/images/0/file")
    assert served.status_code == 200 and served.content == _photo_png()
    assert client.post(f"/api/v1/documents/{doc_id}/regions", json={"scope": "page", "page": 0}).status_code == 400
    region = client.post(f"/api/v1/documents/{doc_id}/regions", json={"scope": "image", "image": 0}).json()
    assert region["part"] == images[0]["part"] and region["boxes"] == []


@pytest.mark.skipif(
    not __import__("redactor.office.convert", fromlist=["visual_proof_available_for"]).visual_proof_available_for(".docx"),
    reason="no layout PDF proof backend for DOCX",
)
@pytest.mark.parametrize("mode", ["box", "label"])
def test_office_whole_picture_is_painted_out(client, tmp_path, mode):
    docx = tmp_path / "deal.docx"
    _docx_with_picture(docx)
    doc_id = _upload(client, docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    client.post(f"/api/v1/documents/{doc_id}/regions", json={"scope": "image", "image": 0})
    resp = client.post(f"/api/v1/documents/{doc_id}/export", json={"mode": mode})
    assert resp.status_code == 200, resp.text
    censored = client.get(resp.json()["censored_url"].split("?")[0]).content
    with zipfile.ZipFile(io.BytesIO(censored)) as z:
        part = next(n for n in z.namelist() if n.startswith("word/media/"))
        img = Image.open(io.BytesIO(z.read(part))).convert("RGB")
    colours = img.getcolors(maxcolors=1 << 16)
    assert colours is not None
    assert all(_neutral(c) for _, c in colours)  # black (+ white label and its antialiasing)
    has_white = any(min(c) > 215 for _, c in colours)
    assert has_white == (mode == "label")


def test_office_word_boxes_carry_labels(tmp_path):
    """Label style draws the alias inside the black box on the picture."""
    from redactor.office.media import redact_media

    picture = tmp_path / "photo.png"
    picture.write_bytes(_photo_png())
    docx = tmp_path / "deal.docx"
    _docx_with_picture(docx)
    with zipfile.ZipFile(docx) as z:
        part = next(n for n in z.namelist() if n.startswith("word/media/"))
    out = tmp_path / "out.docx"
    rect = (10, 10, 300, 60)
    redact_media(docx, out, {part: [rect]}, {part: [(rect, "Organization 1")]})
    with zipfile.ZipFile(out) as z:
        img = Image.open(io.BytesIO(z.read(part))).convert("RGB")
    inside = img.crop(rect).getcolors(maxcolors=1 << 16)
    assert any(min(c) > 215 for _, c in inside)  # label pixels
    assert all(_neutral(c) for _, c in inside)  # nothing of the green gradient
    assert img.getpixel((350, 200)) != (0, 0, 0)  # outside the box untouched
