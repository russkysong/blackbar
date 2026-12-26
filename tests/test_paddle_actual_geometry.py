"""Captured actual Paddle output, with independent injected glyph pixel truth."""
import hashlib
import copy
import io
import json
from pathlib import Path

import fitz
from PIL import Image,ImageChops,ImageDraw
import pytest

from redactor.config import get_settings
from redactor.models import RedactionBox
from redactor.ocr.paddle import words_from_paddle_result
from redactor.ocr.engine import OcrError
from redactor.pdf.document import PdfDocument
from redactor.pdf.redact import apply_redactions
from redactor.pdf.raster_verify import verify_manual_raster

FIXTURE=Path(__file__).parent/'fixtures/paddle-actual-v5'


@pytest.mark.parametrize('targets',[['김민준','Jane','Doe'],['Jane'],['terms']])
def test_actual_paddle_boxes_remove_all_target_ink_and_preserve_public_words(tmp_path,targets):
    data=json.loads((FIXTURE/'output.json').read_text());image=FIXTURE/'known-source.png'
    assert hashlib.sha256(image.read_bytes()).hexdigest()==data['source_sha256']
    words=words_from_paddle_result(data['output'],1.0)
    assert [w.text for w in words]==['김민준','Jane','Doe','Public','terms','remain']
    with fitz.open(image) as png:
        with fitz.open(stream=png.convert_to_pdf(),filetype='pdf') as pdf:
            width,height=pdf[0].rect.width,pdf[0].rect.height;pdf.save(tmp_path/'source.pdf')
    sx,sy=width/1000,height/280
    boxes=[RedactionBox(page=0,x0=w.x0*sx,y0=w.y0*sy,x1=w.x1*sx,y1=w.y1*sy) for w in words if w.text in targets]
    apply_redactions(tmp_path/'source.pdf',boxes,tmp_path/'out.pdf')
    cleared=verify_manual_raster(tmp_path/'source.pdf',tmp_path/'out.pdf',boxes)
    assert cleared is not None
    with Image.open(io.BytesIO(cleared)) as after,Image.open(image) as before:
        for target in targets:assert after.crop(tuple(data['truth'][target])).getextrema()==((255,255),)*3
        for public in set(data['truth'])-set(targets):
            region=tuple(data['truth'][public]);assert ImageChops.difference(before.convert('RGB').crop(region),after.crop(region)).getbbox() is None


def test_explicit_paddle_word_boundaries_do_not_use_tesseract_syllable_joining(tmp_path,monkeypatch):
    source=tmp_path/'source.pdf'
    with fitz.open() as pdf:pdf.new_page();pdf.save(source)
    monkeypatch.setenv('REDACTOR_OCR_BACKEND','paddle');get_settings.cache_clear()
    monkeypatch.setattr(PdfDocument,'_collect_page_word_lists',lambda doc:[[(10,10,15,20,'과',0,0,0,.99),(15,10,20,20,'송',0,0,1,.99)]])
    try:
        with PdfDocument(source,ocr=True) as pdf:assert pdf.text=='과 송'
    finally:get_settings.cache_clear()


@pytest.mark.parametrize('damage',['missing_parent','overlap','outside','nonfinite','zero_area'])
def test_ambiguous_word_envelopes_fail_closed(damage):
    data=copy.deepcopy(json.loads((FIXTURE/'output.json').read_text())['output'][0])
    if damage=='missing_parent':
        for key in ['rec_boxes','rec_polys','dt_polys']:data.pop(key,None)
    elif damage=='overlap':data['text_word_boxes'][1][2][0]=450
    elif damage=='outside':data['text_word_boxes'][0][0][0]=0
    elif damage=='nonfinite':data['text_word_boxes'][0][0][2]=float('inf')
    elif damage=='zero_area':data['text_word_boxes'][0][0][2]=data['text_word_boxes'][0][0][0]
    with pytest.raises(OcrError):words_from_paddle_result(data,1.0)


def test_vertical_cells_preserve_recognition_order_and_confidence():
    output={'rec_texts':['Jane Doe'],'rec_scores':[.99],'rec_boxes':[[40,10,70,200]],
            'text_word':[['Jane',' ','Doe']],'text_word_boxes':[[[45,120,65,190],[45,100,65,110],[45,20,65,90]]]}
    words=words_from_paddle_result(output,.5)
    assert [w.text for w in words]==['Jane','Doe']
    assert all(w.confidence==.99 for w in words)
    assert (words[0].x0,words[0].y0,words[0].x1,words[0].y1)==(20,52.5,35,100)
    assert (words[1].x0,words[1].y0,words[1].x1,words[1].y1)==(20,5,35,52.5)


def test_overlapping_parent_lines_refuse_cross_line_public_pixel_ownership():
    output={'rec_texts':['SECRET nearby','PUBLIC'],'rec_scores':[.99,.99],
            'rec_boxes':[[0,0,200,80],[35,35,100,100]],
            'text_word':[['SECRET',' ','nearby'],['PUBLIC']],
            'text_word_boxes':[[[5,5,30,25],[35,5,45,25],[130,5,190,25]],[[50,50,80,65]]]}
    with pytest.raises(OcrError,match='overlapping detected lines'):
        words_from_paddle_result(output,1.0)


@pytest.mark.parametrize('location',['parent','word'])
def test_nonfinite_polygon_vertices_cannot_be_hidden_by_extrema(location):
    output={'rec_texts':['SECRET'],'rec_scores':[.99],
            'rec_polys':[[[0,0],[200,0],[200,80],[0,80]]],
            'text_word':[['SECRET']],
            'text_word_boxes':[[[[5,5],[30,5],[30,25],[5,25]]]]}
    polygon=output['rec_polys'][0] if location=='parent' else output['text_word_boxes'][0][0]
    polygon[3][0]=float('nan')
    with pytest.raises(OcrError,match='nonfinite'):
        words_from_paddle_result(output,1.0)


def _line(parent,word):
    return {'rec_texts':['General Counsel'],'rec_scores':[.99],'rec_boxes':[parent],
            'text_word':[['General',' ','Counsel']],'text_word_boxes':[word]}


def test_last_word_spilling_by_column_rounding_grows_the_line_to_cover_it():
    # Real Paddle 3.7 boxes from page 3 of the scanned NDA corpus file.
    output=_line([293,644,760,697],[[430,644,590,697],[590,644,603,697],[603,644,762,697]])
    general,counsel=words_from_paddle_result(output,1.0)
    assert (counsel.x0,counsel.x1)==(596.5,762)
    assert (general.x0,general.x1)==(293,596.5)


def test_vertical_last_word_spill_grows_the_line_downward():
    output=_line([40,10,70,200],[[40,10,70,90],[40,90,70,100],[40,100,70,204]])
    words=words_from_paddle_result(output,1.0)
    assert (words[1].y0,words[1].y1)==(95,204)
    output['text_word_boxes'][0][2][3]=208
    with pytest.raises(OcrError,match='line ownership'):words_from_paddle_result(output,1.0)


@pytest.mark.parametrize('box',[[603,644,774,697],[603,643,760,697],[603,644,760,698]])
def test_spill_past_column_rounding_or_across_the_line_still_refuses(box):
    output=_line([293,644,760,697],[[430,644,590,697],[590,644,603,697],box])
    with pytest.raises(OcrError,match='line ownership'):words_from_paddle_result(output,1.0)


def test_spill_before_the_line_start_still_refuses():
    output=_line([293,644,760,697],[[292,644,590,697],[590,644,603,697],[603,644,760,697]])
    with pytest.raises(OcrError,match='line ownership'):words_from_paddle_result(output,1.0)


def test_spill_into_a_neighbouring_line_still_refuses():
    output=_line([293,644,760,697],[[430,644,590,697],[590,644,603,697],[603,644,762,697]])
    output['rec_texts'].append('Public');output['rec_scores'].append(.99)
    output['rec_boxes'].append([761,644,900,697])
    output['text_word'].append(['Public']);output['text_word_boxes'].append([[770,644,890,697]])
    with pytest.raises(OcrError,match='overlapping detected lines'):words_from_paddle_result(output,1.0)


def test_leading_space_in_a_punctuation_token_separates_words():
    # Paddle returns "LP (each" as 'LP', ' (', 'each'; gluing it hid "Nimbus Ventures LP" from detection.
    output=_line([0,0,100,20],[[0,0,30,20],[30,0,40,20],[40,0,90,20]])
    output['text_word']=[['LP',' (','each']]
    assert [w.text for w in words_from_paddle_result(output,1.0)]==['LP','(each']


def _two_words(size=(300,60),blocks=((20,90),(96,104),(130,280)),rule=False):
    """Ink blocks with a letter gap at 90-96 and the word gap at 104-130."""
    image=Image.new('L',size,255);draw=ImageDraw.Draw(image)
    for x0,x1 in blocks:draw.rectangle([x0,15,x1-1,29],fill=0)
    if rule:draw.line([0,50,size[0],50],fill=0,width=2)
    return image


@pytest.mark.parametrize('rule',[False,True])
@pytest.mark.parametrize('scale',[1.0,.24])
def test_word_cut_moves_from_inside_a_letter_to_the_blank_word_gap(scale,rule):
    # Estimated boxes put the midpoint at x=140, inside the second word's ink.
    output=_line([10,5,290,55],[[15,5,135,55],[135,5,145,55],[145,5,285,55]])
    blind=words_from_paddle_result(output,scale)
    assert blind[0].x1==pytest.approx(140*scale)
    first,second=words_from_paddle_result(output,scale,_two_words(rule=rule))
    assert first.x1==second.x0==pytest.approx(117*scale)


def test_vertical_word_cut_uses_the_blank_gap():
    output=_line([5,10,55,290],[[5,15,55,135],[5,135,55,145],[5,145,55,285]])
    image=_two_words().transpose(Image.Transpose.TRANSPOSE)
    first,second=words_from_paddle_result(output,1.0,image)
    assert first.y1==second.y0==pytest.approx(117)


def test_word_cut_handles_light_text_on_a_dark_background():
    output=_line([10,5,290,55],[[15,5,135,55],[135,5,145,55],[145,5,285,55]])
    first,_=words_from_paddle_result(output,1.0,ImageChops.invert(_two_words()))
    assert first.x1==pytest.approx(117)


def test_captured_scan_line_redacts_the_whole_first_letter(tmp_path):
    """Page 3 of the scanned NDA: Paddle's own estimate left part of the "P" showing."""
    source=Path(__file__).parent/'corpus/scanned/nda_two_party_scanned.pdf'
    with fitz.open(source) as pdf:pix=pdf[2].get_pixmap(dpi=300,colorspace=fitz.csGRAY)
    image=Image.frombytes('L',(pix.width,pix.height),pix.samples)
    output=json.loads((FIXTURE/'nda-page3-name-line.json').read_text())
    words=words_from_paddle_result(output,1.0,image)
    assert [w.text for w in words]==['Name:','Priya','Raghunathan']
    for word in words[1:]:
        edge=image.crop((int(word.x0)-2,int(word.y0),int(word.x0)+3,int(word.y1)))
        assert edge.getextrema()[0]>200,word.text


def test_scanner_specks_do_not_hide_the_word_gap():
    output=_line([10,5,290,55],[[15,5,135,55],[135,5,145,55],[145,5,285,55]])
    image=_two_words()
    for x in range(105,130,3):image.putpixel((x,10+x%7*5),0)
    first,_=words_from_paddle_result(output,1.0,image)
    assert first.x1==pytest.approx(117,abs=1)


def test_one_pixel_strokes_still_count_as_ink():
    output=_line([10,5,290,55],[[15,5,135,55],[135,5,145,55],[145,5,285,55]])
    image=Image.new('L',(300,60),255);draw=ImageDraw.Draw(image)
    for x in [*range(20,105,6),*range(130,280,6)]:draw.line([x,15,x,44],fill=0)
    first,_=words_from_paddle_result(output,1.0,image)
    assert 104<=first.x1<=130


def test_measured_lines_cover_two_pixels_past_the_detected_edge():
    output=_line([10,5,290,55],[[15,5,135,55],[135,5,145,55],[145,5,285,55]])
    first,last=words_from_paddle_result(output,.5,_two_words())
    assert (first.x0,first.y0,first.y1)==(4,1.5,28.5)
    assert (last.x1,last.y0,last.y1)==(146,1.5,28.5)
