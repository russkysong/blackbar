import io

import fitz
import pytest
from PIL import Image,ImageDraw

from redactor.models import RedactionBox
from redactor.pdf.redact import apply_redactions
from redactor.pdf.raster_verify import RasterVerificationError,verify_manual_raster
from redactor.session.store import _image_to_pdf_bytes


@pytest.fixture
def raster(tmp_path):
    image=Image.new('RGB',(120,80),'white');draw=ImageDraw.Draw(image)
    draw.rectangle((23,23,30,36),fill='black');draw.rectangle((37,26,47,36),fill='black')
    draw.rectangle((10,55,20,62),fill='black')
    buffer=io.BytesIO();image.save(buffer,format='PNG')
    source=tmp_path/'source.pdf';source.write_bytes(_image_to_pdf_bytes(buffer.getvalue(),'png'))
    with fitz.open(source) as pdf:sx,sy=pdf[0].rect.width/120,pdf[0].rect.height/80
    box=RedactionBox(page=0,x0=20*sx,y0=20*sy,x1=50*sx,y1=40*sy)
    return source,box


def test_destructive_export_returns_actual_cleared_embedded_image(raster,tmp_path):
    source,box=raster;out=tmp_path/'out.pdf';apply_redactions(source,[box],out)
    result=verify_manual_raster(source,out,[box])
    with Image.open(io.BytesIO(result)) as image:
        assert image.crop((20,20,50,40)).getextrema()==((255,255),)*3
        assert image.getpixel((15,58))==(0,0,0)


def test_cosmetic_black_overlay_is_rejected(raster,tmp_path):
    source,box=raster;out=tmp_path/'overlay.pdf'
    with fitz.open(source) as pdf:
        pdf[0].draw_rect(fitz.Rect(box.x0,box.y0,box.x1,box.y1),fill=(0,0,0),color=None)
        pdf.save(out)
    with pytest.raises(RasterVerificationError):verify_manual_raster(source,out,[box])


def test_partial_pixel_removal_is_rejected(raster,tmp_path):
    source,box=raster;out=tmp_path/'partial.pdf'
    partial=box.model_copy(update={'x1':25})
    apply_redactions(source,[partial],out)
    with pytest.raises(RasterVerificationError):verify_manual_raster(source,out,[box])


def test_public_pixel_damage_is_rejected(raster,tmp_path):
    source,box=raster;out=tmp_path/'public-gone.pdf'
    extra=RedactionBox(page=0,x0=5,y0=38,x1=22,y1=50)
    apply_redactions(source,[box,extra],out)
    with pytest.raises(RasterVerificationError):verify_manual_raster(source,out,[box])


def test_hidden_original_image_is_rejected(raster,tmp_path):
    source,box=raster;out=tmp_path/'hidden.pdf';apply_redactions(source,[box],out)
    with fitz.open(source) as before,fitz.open(out) as after:
        old=before[0].get_images()[0][0];hidden=after.get_new_xref()
        after.update_object(hidden,before.xref_object(old));after.update_stream(hidden,before.xref_stream(old))
        after.saveIncr()
    with pytest.raises(RasterVerificationError):verify_manual_raster(source,out,[box])


@pytest.mark.parametrize('change',[{'x0':float('nan')},{'x0':-1},{'x1':0},{'page':1}])
def test_invalid_boxes_fail_closed(raster,tmp_path,change):
    source,box=raster;out=tmp_path/'out.pdf';apply_redactions(source,[box],out)
    with pytest.raises(RasterVerificationError):verify_manual_raster(source,out,[box.model_copy(update=change)])


@pytest.mark.parametrize('unsupported',['rotation','extra_page','text_layer'])
def test_unsupported_source_returns_no_alternate_proof(raster,tmp_path,unsupported):
    source,box=raster;changed=tmp_path/'source-unsupported.pdf'
    with fitz.open(source) as pdf:
        if unsupported=='rotation':pdf[0].set_rotation(90)
        elif unsupported=='extra_page':pdf.new_page()
        else:pdf[0].insert_text((10,10),'Hidden original')
        pdf.save(changed)
    assert verify_manual_raster(changed,changed,[box]) is None


def test_added_output_text_is_rejected(raster,tmp_path):
    source,box=raster;out=tmp_path/'extra.pdf';apply_redactions(source,[box],out)
    with fitz.open(out) as pdf:
        pdf[0].insert_text((1,10),'Surviving original',fontsize=4);pdf.saveIncr()
    with pytest.raises(RasterVerificationError):verify_manual_raster(source,out,[box])


def test_empty_boxes_cannot_produce_pixel_proof(raster):
    source,_=raster
    with pytest.raises(RasterVerificationError):verify_manual_raster(source,source,[])


def _pixel_page(image,path):
    buffer=io.BytesIO();image.save(buffer,format='PNG')
    with fitz.open() as pdf:
        page=pdf.new_page(width=image.width,height=image.height)
        page.insert_image(page.rect,stream=buffer.getvalue());pdf.save(path)


def test_fractional_boundary_pixels_cannot_survive_under_black_rectangle(tmp_path):
    image=Image.new('RGB',(120,80),'white');image.putpixel((10,20),(0,0,0))
    source=tmp_path/'source.pdf';_pixel_page(image,source)
    # A cosmetic overlay conceals a retained source pixel intersecting the box edge.
    out=tmp_path/'boundary-leak.pdf';_pixel_page(image,out)
    box=RedactionBox(page=0,x0=10.2,y0=10.2,x1=30.8,y1=40.8)
    with fitz.open(out) as pdf:
        pdf[0].draw_rect(fitz.Rect(10.2,10.2,30.8,40.8),color=(0,0,0),fill=(0,0,0));pdf.saveIncr()
    with pytest.raises(RasterVerificationError):verify_manual_raster(source,out,[box])


def test_adjacent_boxes_preserve_unselected_gap_pixels(tmp_path):
    image=Image.new('RGB',(120,80),'white');draw=ImageDraw.Draw(image)
    draw.rectangle((20,20,50,30),fill='black');draw.rectangle((80,55,90,65),fill='black')
    source=tmp_path/'source.pdf';_pixel_page(image,source)
    boxes=[RedactionBox(page=0,x0=18,y0=18,x1=33,y1=33),RedactionBox(page=0,x0=38,y0=18,x1=53,y1=33)]
    out=tmp_path/'merged.pdf';apply_redactions(source,boxes,out)
    result=verify_manual_raster(source,out,boxes)
    with Image.open(io.BytesIO(result)) as verified:
        assert verified.getpixel((35,25))==(0,0,0)
        assert verified.getpixel((25,25))==verified.getpixel((45,25))==(255,255,255)
        assert verified.getpixel((85,60))==(0,0,0)


def test_differing_heights_do_not_discard_accepted_pixels(tmp_path):
    image=Image.new('RGB',(120,80),'white');image.putpixel((25,19),(0,0,0))
    source=tmp_path/'source.pdf';_pixel_page(image,source)
    boxes=[RedactionBox(page=0,x0=18,y0=18,x1=33,y1=35),RedactionBox(page=0,x0=38,y0=20,x1=53,y1=33)]
    out=tmp_path/'shrunk.pdf';apply_redactions(source,boxes,out)
    result=verify_manual_raster(source,out,boxes)
    with Image.open(io.BytesIO(result)) as image:assert image.getpixel((25,19))==(255,255,255)


@pytest.mark.parametrize('size,values',[
    ((1100,280),(37.44,69.6,137.76,107.52)),
    ((1100,280),(56.64,45.6,186.72,95.52)),
    ((280,1100),(165.6,31.2,224.64,179.28)),
])
@pytest.mark.parametrize('mode',['manual','scan','label'])
def test_fractional_annotation_coordinates_have_exact_independent_render_proof(tmp_path,size,values,mode):
    from redactor.pdf.raster_verify import verify_scan_pages
    image=Image.new('RGB',size,'white');image.putpixel((int(values[0])+5,int(values[1])+5),(0,0,0))
    image.putpixel((5,5),(0,0,0))
    source=tmp_path/'source.pdf';_pixel_page(image,source)
    box=RedactionBox(page=0,x0=values[0],y0=values[1],x1=values[2],y1=values[3])
    labels=[(box,'Person 1')] if mode=='label' else None
    output=tmp_path/'output.pdf';apply_redactions(source,labels or [box],output)
    result=verify_manual_raster(source,output,[box]) if mode=='manual' else verify_scan_pages(source,output,[box],labels=labels)[0]
    with Image.open(io.BytesIO(result)) as cleared:
        assert cleared.getpixel((int(values[0])+5,int(values[1])+5))==(255,255,255)
        assert cleared.getpixel((5,5))==(0,0,0)
