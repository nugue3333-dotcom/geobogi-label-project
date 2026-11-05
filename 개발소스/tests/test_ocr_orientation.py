import json
from copy import deepcopy

import pytest
from PIL import Image, ImageDraw

from barcode_label_automation.ocr_orientation import clean_analysis_grid, restore_elements, best_cell_transcription
from barcode_label_automation import label_designer_app as designer


def tsv(text, confidence=95):
    return ('level\tleft\ttop\twidth\theight\tconf\ttext\n'
            f'5\t10\t10\t40\t10\t{confidence}\t{text}\n')


def test_grid_cleanup_preserves_source_and_non_grid_punctuation():
    source=Image.new('L',(100,100),255)
    draw=ImageDraw.Draw(source)
    for x in range(10,90,10):
        for y in range(10,90,10):
            draw.point((x,y),fill=0)
    draw.line((0,95,99,95),fill=0,width=2)
    draw.rectangle((34,34,37,45),fill=0)
    draw.point((42,45),fill=0)
    before=source.tobytes()
    result=clean_analysis_grid(source)
    assert source.tobytes()==before
    assert result.getpixel((10,10))==255
    assert result.getpixel((50,95))==255
    assert result.getpixel((42,45))==0
    assert result.getpixel((35,40))==0


@pytest.mark.parametrize('angle,expected',[
    (90,(72,5,8,20)),(180,(75,42,20,8)),(270,(12,25,8,20)),
])
def test_inverse_boxes_and_text_rotation_preserve_original_placement(angle,expected):
    label={'width_mm':100,'height_mm':70}
    original={'type':'text','text':'00123','x':5,'y':20,'width':20,'height':8,
              'rotation':0,'review_source':'ocr_estimate','review_confirmed':False}
    if angle==270:
        original.update(x=25,y=12)
    result=restore_elements([original],label,angle)[0]
    assert tuple(result[k] for k in ('x','y','width','height'))==expected
    assert result['rotation']==angle
    assert not result['review_confirmed'] and result['text']=='00123'
    assert original['rotation']==0


@pytest.mark.parametrize('angle',[0,90,180,270])
def test_orientation_selected_before_cell_ocr_and_not_written_to_source(monkeypatch,angle):
    source=Image.new('RGB',(160,100),'white')
    ImageDraw.Draw(source).rectangle((10,10,40,25),fill='black')
    before=source.tobytes()
    outputs=iter((tsv('WRONG',5),source.size) if a!=angle else (tsv('CORRECT001234567890',99),source.size)
                 for a in (0,90,180,270))
    monkeypatch.setattr(designer,'_run_tesseract_stdout',lambda *a,**kw: next(outputs))
    seen=[]
    def upright(image,label,**kwargs):
        seen.append((image.size,deepcopy(label)))
        return [{'type':'text','text':'00123','x':10,'y':10,'width':20,'height':5,'review_source':'ocr_estimate','review_confirmed':False}]
    monkeypatch.setattr(designer,'_design_template_elements_upright',upright)
    result=designer._design_template_elements_from_image(source,{'width_mm':80,'height_mm':50})
    assert seen[0][0]==((100,160) if angle in (90,270) else (160,100))
    assert source.tobytes()==before
    assert result[0].get('rotation',0)==angle
    assert not result[0]['review_confirmed']


def test_cell_confidence_beats_long_garbage_and_preserves_leading_zero():
    responses=iter([tsv('longlonggarbagecharacters',8),tsv('001-234-5678',96),None,None,None,None])
    calls=[]
    def run(image,**kwargs):
        calls.append(image.size)
        value=next(responses)
        return (value,image.size) if value else None
    text,confidence=best_cell_transcription(Image.new('L',(80,30),255),run)
    assert text=='001-234-5678' and confidence==96
    assert len(calls)==6


def test_unreadable_cell_is_not_completed_from_a_reference():
    assert best_cell_transcription(Image.new('L',(80,30),255),lambda *a,**kw:None)==('',0)


def test_bartender_renamed_as_png_has_actionable_error(tmp_path):
    path=tmp_path/'label.png'
    path.write_bytes(b'\r\nBar Tender Format File\r\n(c) Example')
    before=path.read_bytes()
    with pytest.raises(ValueError,match='BarTender'):
        designer._open_design_image(path)
    assert path.read_bytes()==before


def test_rotation_provenance_survives_saved_template():
    template=designer.normalize_template({'label':{'width_mm':60,'height_mm':40},'elements':[
        {'type':'text','text':'001','x':1,'y':2,'width':10,'height':4,'rotation':270,
         'ocr_analysis_rotation':270,'review_source':'ocr_estimate','review_confirmed':False}]})
    again=designer.normalize_template(json.loads(json.dumps(template)))
    assert again['elements'][0]['ocr_analysis_rotation']==270
    assert again['elements'][0]['rotation']==270
    assert again['elements'][0]['review_confirmed'] is False
