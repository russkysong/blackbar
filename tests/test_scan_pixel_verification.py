import io

import fitz
from PIL import Image,ImageDraw
import pytest

from redactor.models import RedactionBox
from redactor.pdf.redact import apply_redactions
from redactor.pdf import raster_verify


@pytest.fixture
def scan(tmp_path):
    image=Image.new('RGB',(120,80),'white');draw=ImageDraw.Draw(image)
    draw.rectangle((20,20,45,35),fill='black');draw.rectangle((70,50,100,65),fill='black')
    buffer=io.BytesIO();image.save(buffer,format='PNG')
    source=tmp_path/'source.pdf'
    with fitz.open() as doc:
        doc.new_page(width=200,height=200).insert_text((20,30),'Public contract cover')
        page=doc.new_page(width=200,height=200)
        page.insert_image(fitz.Rect(20,40,180,160),stream=buffer.getvalue(),keep_proportion=False)
        doc.save(source)
    box=RedactionBox(page=1,x0=44,y0=67,x1=84,y1=96)
    return source,box


def test_inset_scan_pixel_proof_preserves_public_pixels(scan,tmp_path):
    source,box=scan;out=tmp_path/'out.pdf';apply_redactions(source,[box],out)
    images=raster_verify.verify_scan_pages(source,out,[box])
    assert set(images)=={1}
    with Image.open(io.BytesIO(images[1])) as image:
        assert image.getpixel((25,25))==(255,255,255)
        assert image.getpixel((80,55))==(0,0,0)


@pytest.mark.parametrize('damage',['overlay','partial','public','hidden_image','hidden_stream','hidden_png','hidden_thumbnail','geometry','added_text','gray_box'])
def test_invalid_scan_output_never_becomes_an_alternate_proof(scan,tmp_path,damage):
    source,box=scan;out=tmp_path/'bad.pdf'
    if damage=='overlay':
        with fitz.open(source) as doc:
            doc[1].draw_rect(fitz.Rect(box.x0,box.y0,box.x1,box.y1),fill=(0,0,0));doc.save(out)
    else:
        chosen=box.model_copy(update={'x1':60}) if damage=='partial' else box
        boxes=[chosen]
        if damage=='public':boxes.append(RedactionBox(page=1,x0=110,y0=110,x1=160,y1=145))
        apply_redactions(source,boxes,out)
        with fitz.open(source) as before,fitz.open(out) as after:
            if damage in {'hidden_image','hidden_stream','hidden_png','hidden_thumbnail'}:
                original=before[1].get_images()[0][0];hidden=after.get_new_xref()
                after.update_object(hidden,before.xref_object(original) if damage=='hidden_image' else '<<>>')
                payload=before.extract_image(original)['image'] if damage=='hidden_png' else before.xref_stream(original)
                if damage=='hidden_thumbnail':
                    image=Image.open(io.BytesIO(before.extract_image(original)['image'])).resize((60,40))
                    buffer=io.BytesIO();image.save(buffer,format='PNG');payload=buffer.getvalue()
                after.update_stream(hidden,payload)
                after.xref_set_key(after.pdf_catalog(),'PrivateOriginal',f'{hidden} 0 R')
            elif damage=='geometry':after[1].set_rotation(90)
            elif damage=='added_text':after[1].insert_text((10,20),'Retained secret')
            elif damage=='gray_box':after[1].draw_rect(fitz.Rect(box.x0,box.y0,box.x1,box.y1),fill=(.5,.5,.5))
            after.saveIncr()
    with pytest.raises(raster_verify.RasterVerificationError):raster_verify.verify_scan_pages(source,out,[box])


def test_unsupported_rotated_source_keeps_conservative_path(scan,tmp_path):
    source,box=scan;out=tmp_path/'rotated.pdf'
    with fitz.open(source) as doc:doc[1].set_rotation(90);doc.save(out)
    assert raster_verify.verify_scan_pages(out,out,[box])=={}


def test_labeled_scan_verifies_pixels_and_exact_rendered_labels(scan,tmp_path):
    source,box=scan;out=tmp_path/'labeled.pdf'
    apply_redactions(source,[(box,'Person 1')],out)
    images=raster_verify.verify_scan_pages(source,out,[box],labels=[(box,'Person 1')])
    assert set(images)=={1}
    with Image.open(io.BytesIO(images[1])) as image:
        assert image.getpixel((25,25))==(255,255,255)
        assert image.getpixel((80,55))==(0,0,0)


@pytest.mark.parametrize('damage',['missing_label','wrong_label','hidden_text','gray_box','overlay','retained_image'])
def test_labeled_scan_never_accepts_an_incorrect_composition(scan,tmp_path,damage):
    source,box=scan;out=tmp_path/'bad-label.pdf'
    if damage=='overlay':
        with fitz.open(source) as pdf:
            pdf[1].draw_rect(fitz.Rect(box.x0,box.y0,box.x1,box.y1),fill=(0,0,0));pdf.save(out)
    else:
        apply_redactions(source,[(box,None if damage=='missing_label' else 'Other 1' if damage=='wrong_label' else 'Person 1')],out)
        with fitz.open(out) as pdf:
            if damage=='hidden_text':pdf[1].insert_text((10,20),'Unrequested invisible text',render_mode=3)
            elif damage=='gray_box':pdf[1].draw_rect(fitz.Rect(box.x0,box.y0,box.x1,box.y1),fill=(.5,.5,.5))
            elif damage=='retained_image':
                with fitz.open(source) as before:
                    x=pdf.get_new_xref();pdf.update_object(x,'<<>>');pdf.update_stream(x,before.extract_image(before[1].get_images()[0][0])['image']);pdf.xref_set_key(pdf.pdf_catalog(),'PrivateOriginal',f'{x} 0 R')
            pdf.saveIncr()
    with pytest.raises(raster_verify.RasterVerificationError):
        raster_verify.verify_scan_pages(source,out,[box],labels=[(box,'Person 1')])


@pytest.mark.parametrize('shape',['reverse_order','duplicate','touching'])
def test_labeled_scan_normalizes_the_full_render_plan(scan,tmp_path,shape):
    source,box=scan;out=tmp_path/'ordered.pdf'
    if shape=='reverse_order':
        bottom=box.model_copy(update={'y0':110,'y1':140})
        labels=[(bottom,'Person 2'),(box,'Person 1')]
    elif shape=='duplicate':labels=[(box,'Person 1'),(box,'Person 1')]
    else:labels=[(box.model_copy(update={'x1':64}),'Person 1'),(box.model_copy(update={'x0':64}),'Person 1')]
    apply_redactions(source,labels,out)
    assert set(raster_verify.verify_scan_pages(source,out,[b for b,_ in labels],labels=labels))=={1}
