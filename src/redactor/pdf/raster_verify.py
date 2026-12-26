"""Independent verification for the restricted manual PNG export path."""

from __future__ import annotations

import io
import math
from collections import Counter
from pathlib import Path

import fitz
from PIL import Image,ImageChops,ImageDraw,UnidentifiedImageError

from redactor.models import RedactionBox
from redactor.pdf.redact import merge_collinear_boxes, _fit_lines

_MAX_PIXELS=20_000_000
# Point-to-pixel arithmetic lands a hair either side of a whole pixel. Without
# this, an edge exactly on a pixel line demands that the neighbour be blank too.
_EDGE_ROUNDING=0.01


class RasterVerificationError(ValueError):
    pass


def _annotation_bounds(page: fitz.Page, box: RedactionBox) -> fitz.Rect:
    # Match annotation coordinate precision without using the redaction renderer.
    rect = fitz.Rect(box.x0, box.y0, box.x1, box.y1)
    return rect * ~page.transformation_matrix * page.transformation_matrix


def _scan_image(document: fitz.Document, page_no: int, *, allow_text: bool = False):
    page = document[page_no]
    if (page.rotation or page.rect.x0 or page.rect.y0 or page.cropbox != page.mediabox
            or (page.get_text().strip() and not allow_text) or page.first_annot or page.first_widget or page.get_links()):
        return None
    images = page.get_images(full=True)
    if len(images) != 1:
        return None
    xref = images[0][0]
    if any(document.xref_get_key(xref, key)[1] != 'null' for key in ('SMask', 'Mask')):
        return None
    placements = page.get_image_rects(xref, transform=True)
    if len(placements) != 1:
        return None
    rect, matrix = placements[0]
    if (not page.rect.contains(rect) or rect.is_empty or matrix.b or matrix.c
            or matrix.a <= 0 or matrix.d <= 0):
        return None
    width, height = images[0][2:4]
    if width <= 0 or height <= 0 or width * height > _MAX_PIXELS:
        return None
    with Image.open(io.BytesIO(document.extract_image(xref)['image'])) as image:
        if image.size != (width, height) or 'transparency' in image.info or 'A' in image.getbands():
            return None
        return image.convert('RGB'), rect, xref


def verify_scan_pages(source: str | Path, output: str | Path,
                      boxes: list[RedactionBox], *,
                      labels: list[tuple[RedactionBox, str | None]] | None = None) -> dict[int, bytes]:
    """Alternative proof only for bounded, single-image reviewed scan pages.

    Unsupported sources retain conservative OCR. A changed eligible output fails.
    Canonical word coverage is checked by the service before calling this path.
    """
    verified = {}
    if labels is not None:
        if any(box not in boxes or (text is not None and (not isinstance(text, str) or not text))
               for box, text in labels):
            raise RasterVerificationError('Invalid scanned label plan')
        if Counter(tuple(box.model_dump().items()) for box in boxes) != Counter(
                tuple(box.model_dump().items()) for box, _ in labels):
            raise RasterVerificationError('Scanned label plan does not cover accepted boxes')
        labels = merge_collinear_boxes(labels)
    with fitz.open(source) as before, fitz.open(output) as after:
        if before.xref_length() > 10000 or before.embfile_count():
            return verified
        if len(before) != len(after) or after.embfile_count() or after.xref_length() > 10000:
            raise RasterVerificationError('Scanned output structure changed')
        source_images = {x for x in range(1, before.xref_length())
                         if before.xref_get_key(x, 'Subtype')[1] == '/Image'}
        output_images = {x for x in range(1, after.xref_length())
                         if after.xref_get_key(x, 'Subtype')[1] == '/Image'}
        source_uses = {x: [p.number for p in before if p.get_image_rects(x)] for x in source_images}
        if any(not uses for uses in source_uses.values()):
            return verified
        for page_no in sorted({b.page for b in boxes}):
            if type(page_no) is not int or not 0 <= page_no < len(before):
                raise RasterVerificationError('Invalid scanned verification page')
            original = _scan_image(before, page_no)
            if original is None or before[page_no].get_drawings():
                continue
            image, rect, original_xref = original
            if source_uses[original_xref] != [page_no]:
                continue
            size = (math.ceil(before[page_no].rect.width * image.width / rect.width),
                    math.ceil(before[page_no].rect.height * image.height / rect.height))
            if size[0] * size[1] > _MAX_PIXELS:
                continue
            # Exclude clipping, hidden layers or other source content our profile cannot model.
            buffer = io.BytesIO(); image.save(buffer, format='PNG')
            with fitz.open() as expected:
                page = expected.new_page(width=before[page_no].rect.width, height=before[page_no].rect.height)
                page.insert_image(rect, stream=buffer.getvalue(), keep_proportion=False)
                if ImageChops.difference(_render(page, size), _render(before[page_no], size)).getbbox():
                    continue
            redacted = _scan_image(after, page_no, allow_text=labels is not None)
            if (redacted is None or after[page_no].rect != before[page_no].rect
                    or redacted[0].size != image.size or redacted[1] != rect):
                raise RasterVerificationError('Scanned output image or placement changed')
            if (len(output_images) > len(source_images)
                    or any(not any(p.get_image_rects(x) for p in after) for x in output_images)):
                raise RasterVerificationError('Output retained extra or hidden images')
            # Also reject an original image retained as an untyped stream.
            originals = [before.xref_stream(original_xref), before.xref_stream_raw(original_xref)]
            for xref in range(1, after.xref_length()):
                if after.xref_is_stream(xref):
                    streams = (after.xref_stream(xref), after.xref_stream_raw(xref))
                    if any(payload and payload in stream for payload in originals for stream in streams):
                        raise RasterVerificationError('Original scanned image stream survived')
                    for stream in streams:
                        try:
                            with Image.open(io.BytesIO(stream)) as hidden:
                                if xref not in output_images:
                                    raise RasterVerificationError('Unexpected hidden image container')
                                if (hidden.width * hidden.height > _MAX_PIXELS
                                        or getattr(hidden, 'n_frames', 1) != 1):
                                    raise RasterVerificationError('Unsupported hidden image container')
                                if hidden.size == image.size and hidden.convert('RGB').tobytes() == image.tobytes():
                                    raise RasterVerificationError('Original scan survived in an image container')
                        except UnidentifiedImageError:
                            pass
                        except Image.DecompressionBombError as exc:
                            raise RasterVerificationError('Oversized hidden image container') from exc
            page_boxes = [b for b in boxes if b.page == page_no]
            effective = [b for b, _ in merge_collinear_boxes([(b, None) for b in page_boxes])]
            allowed = Image.new('L', image.size, 0); draw = ImageDraw.Draw(allowed)
            for box in page_boxes + effective:
                values = (box.x0, box.y0, box.x1, box.y1)
                if (not all(math.isfinite(v) for v in values) or fitz.Rect(values).is_empty
                        or not rect.contains(fitz.Rect(values))):
                    raise RasterVerificationError('Invalid scanned image region')
                edges = ((box.x0 - rect.x0) * image.width / rect.width,
                         (box.y0 - rect.y0) * image.height / rect.height,
                         (box.x1 - rect.x0) * image.width / rect.width,
                         (box.y1 - rect.y0) * image.height / rect.height)
                covered = (math.floor(edges[0]), math.floor(edges[1]),
                           math.ceil(edges[2]), math.ceil(edges[3]))
                cleared = (math.floor(edges[0] + _EDGE_ROUNDING), math.floor(edges[1] + _EDGE_ROUNDING),
                           math.ceil(edges[2] - _EDGE_ROUNDING), math.ceil(edges[3] - _EDGE_ROUNDING))
                if redacted[0].crop(cleared).getextrema() != ((255, 255),) * 3:
                    raise RasterVerificationError('Accepted scan pixels were not cleared')
                draw.rectangle((covered[0], covered[1], covered[2]-1, covered[3]-1), fill=255)
            difference = ImageChops.difference(image, redacted[0]); outside = ImageChops.invert(allowed)
            if any(ImageChops.multiply(c, outside).getbbox() for c in difference.split()):
                raise RasterVerificationError('Pixels outside accepted scan regions changed')
            buffer = io.BytesIO(); redacted[0].save(buffer, format='PNG')
            with fitz.open() as expected:
                page = expected.new_page(width=before[page_no].rect.width, height=before[page_no].rect.height)
                page.insert_image(rect, stream=buffer.getvalue(), keep_proportion=False)
                plan = ([(b, text) for b, text in labels if b.page == page_no]
                        if labels is not None else [(b, None) for b in effective])
                for box, _ in plan:
                    page.draw_rect(_annotation_bounds(page, box), color=(0,0,0), fill=(0,0,0))
                for box, text in plan:
                    if text is None:
                        continue
                    # Independent composition: only planned white labels may accompany black boxes.
                    font, font_size, lines = _fit_lines(fitz.Rect(box.x0, box.y0, box.x1, box.y1), text, maximum=7)
                    writer = fitz.TextWriter(page.rect)
                    for i, line in enumerate(lines):
                        writer.append((box.x0, box.y0 + font.ascender * font_size
                                       + i * (font.ascender - font.descender) * font_size),
                                      line, font=font, fontsize=font_size)
                    writer.write_text(page, color=(1,1,1))
                if ''.join(page.get_text().split()) != ''.join(after[page_no].get_text().split()):
                    raise RasterVerificationError('Scanned output text differs from planned labels')
                if ImageChops.difference(_render(page, size), _render(after[page_no], size)).getbbox():
                    raise RasterVerificationError('Rendered scan differs from verified pixels and black boxes')
            verified[page_no] = buffer.getvalue()
    return verified


def _image(document: fitz.Document) -> Image.Image | None:
    if len(document)!=1 or document.xref_length()>1000:
        return None
    page=document[0]
    if page.rotation or page.rect.x0 or page.rect.y0 or page.get_text().strip():
        return None
    if document.embfile_count() or page.first_annot or page.first_widget or page.get_links():
        return None
    xrefs=[xref for xref in range(1,document.xref_length())
           if document.xref_get_key(xref,'Subtype')[1]=='/Image']
    if len(xrefs)!=1:
        return None
    xref=xrefs[0]
    if document.xref_get_key(xref,'SMask')[1]!='null' or document.xref_get_key(xref,'Mask')[1]!='null':
        return None
    placements=page.get_image_rects(xref,transform=True)
    expected=fitz.Matrix(page.rect.width,0,0,page.rect.height,0,0)
    if placements!=[(page.rect,expected)]:
        return None
    width=int(document.xref_get_key(xref,'Width')[1])
    height=int(document.xref_get_key(xref,'Height')[1])
    if width<=0 or height<=0 or width*height>_MAX_PIXELS:
        return None
    with Image.open(io.BytesIO(document.extract_image(xref)['image'])) as image:
        if image.size!=(width,height) or 'transparency' in image.info or 'A' in image.getbands():
            return None
        return image.convert('RGB')


def _render(page: fitz.Page, size: tuple[int,int]) -> Image.Image:
    pix=page.get_pixmap(matrix=fitz.Matrix(size[0]/page.rect.width,size[1]/page.rect.height),
                        alpha=False,colorspace=fitz.csRGB)
    if (pix.width,pix.height)!=size:
        raise RasterVerificationError('Raster rendering dimensions changed')
    return Image.frombytes('RGB',size,pix.samples)


def verify_manual_raster(source: str | Path,output: str | Path,
                         boxes: list[RedactionBox]) -> bytes | None:
    """Return verified output PNG bytes, or None for unsupported source structure.

    Unsupported/changed OUTPUT never falls back to OCR: it fails verification.
    Only this bounded full-page opaque raster shape can use the alternative proof.
    """
    with fitz.open(source) as before,fitz.open(output) as after:
        original=_image(before)
        if original is None or before[0].get_drawings():
            return None
        before_render=_render(before[0],original.size)
        if ImageChops.difference(original,before_render).getbbox() is not None:
            return None
        redacted=_image(after)
        if redacted is None or redacted.size!=original.size or after[0].rect!=before[0].rect:
            raise RasterVerificationError('Output raster structure changed or retained extra images')
        if not boxes:
            raise RasterVerificationError('No accepted raster regions')
        page=before[0].rect
        sx,sy=original.width/page.width,original.height/page.height
        allowed=Image.new('L',original.size,0);draw=ImageDraw.Draw(allowed)
        rendered=_render(after[0],original.size)
        effective=[item[0] for item in merge_collinear_boxes([(box,None) for box in boxes])]
        # Check originals as well: merging must never hide a partially cleared accepted box.
        for box in boxes+effective:
            values=(box.x0,box.y0,box.x1,box.y1)
            if box.page!=0 or not all(math.isfinite(v) for v in values):
                raise RasterVerificationError('Invalid manual raster region')
            rect=fitz.Rect(values)
            if rect.is_empty or not page.contains(rect):
                raise RasterVerificationError('Manual raster region outside page')
            x0,y0,x1,y1=[v*s for v,s in zip(values,(sx,sy,sx,sy))]
            covered=(math.floor(x0),math.floor(y0),math.ceil(x1),math.ceil(y1))
            if redacted.crop(covered).getextrema()!=((255,255),)*3:
                raise RasterVerificationError('Accepted embedded pixels were not cleared')
            outer=(covered[0],covered[1],covered[2]-1,covered[3]-1)
            draw.rectangle(outer,fill=255)
        outside=ImageChops.invert(allowed)
        difference=ImageChops.difference(original,redacted)
        if any(ImageChops.multiply(channel,outside).getbbox() is not None for channel in difference.split()):
            raise RasterVerificationError('Pixels outside accepted regions changed')
        buffer=io.BytesIO();redacted.save(buffer,format='PNG')
        image_bytes=buffer.getvalue()
        # Compare the full page to an independent image+rectangle composition,
        # including the renderer's antialiased rectangle edges.
        with fitz.open() as expected:
            proof=expected.new_page(width=page.width,height=page.height)
            proof.insert_image(proof.rect,stream=image_bytes)
            for box in effective:
                proof.draw_rect(_annotation_bounds(proof,box),color=(0,0,0),fill=(0,0,0))
            if ImageChops.difference(_render(proof,original.size),rendered).getbbox() is not None:
                raise RasterVerificationError('Rendered page differs from verified image and accepted boxes')
        return image_bytes
