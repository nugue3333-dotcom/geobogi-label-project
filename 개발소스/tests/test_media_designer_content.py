from configparser import ConfigParser
from dataclasses import replace
from pathlib import Path
import json

import pytest
import zxingcpp
from PIL import ImageChops

from barcode_label_automation.config import DEFAULTS, load_config
from barcode_label_automation.label_media import write_config_atomic, read_document_media, save_document_media
from barcode_label_automation.label_designer_app import normalize_template, default_template_from_config, load_template_file
from barcode_label_automation.template_output import renderer, render_command, render_preview
from barcode_label_automation.media_geometry import transform_image, logical_size
from barcode_label_automation.media_geometry import transform_page
from PIL import Image
from barcode_label_automation.templates import mm_to_dots


def config_for(tmp_path, orientation='normal', language='tspl', dx=0, dy=0):
    parser = ConfigParser(interpolation=None)
    parser.read_dict(DEFAULTS)
    for section, name, value in [('printer','mode','network'),('printer','ip','127.0.0.1'),
        ('printer','language',language),('printer','media_handling','tear_off'),
        ('printer','print_orientation',orientation),('label','width_mm','50.5'),
        ('label','height_mm','30.25'),('label','offset_x_mm',str(dx)),('label','offset_y_mm',str(dy))]:
        parser.set(section,name,value)
    parser.set('printer','brand',{'tspl':'tsc','slcs':'bixolon','zpl':'zebra'}[language])
    path=tmp_path/'config.ini'
    write_config_atomic(path,parser)
    return load_config(path)


def design(config):
    width,height=logical_size(config.label.width_mm,config.label.height_mm,config.printer.print_orientation)
    return normalize_template({'label':{'width_mm':width,'height_mm':height,
        'print_orientation':config.printer.print_orientation},'elements':[
            {'id':'a','type':'text','text':'TOP 001','x':3,'y':3,'width':20,'height':5,'font_size':9},
            {'id':'b','type':'qr','text':'001234567890','x':4,'y':11,'width':12,'height':12,
             'barcode_options':{'human_readable':False}},
        ]})


def test_decimal_template_roundtrip_preserves_precision(tmp_path):
    from barcode_label_automation.label_designer_app import _format_mm_value
    data=normalize_template({'label':{'width_mm':50.253125,'height_mm':30.25,
        'print_orientation':'landscape'},'elements':[]})
    path=tmp_path/'decimal.cllabel'
    path.write_text(json.dumps(data),encoding='utf-8')
    loaded=load_template_file(path)
    assert loaded['label']['width_mm']==50.253125
    assert float(_format_mm_value(loaded['label']['width_mm']))==50.253125
    assert loaded['label']['print_orientation']=='landscape'


@pytest.mark.parametrize('orientation',['normal','landscape','rotate_180','landscape_180'])
def test_shared_media_document_and_default_preserve_direction(tmp_path,orientation):
    config=config_for(tmp_path,orientation)
    media=read_document_media(tmp_path/'config.ini')
    assert (media['width_mm'],media['height_mm'])==logical_size(50.5,30.25,orientation)
    assert default_template_from_config(tmp_path/'config.ini')['elements']==[]
    save_document_media(tmp_path/'config.ini',media)
    again=load_config(tmp_path/'config.ini')
    assert (again.label.width_mm,again.label.height_mm)==(50.5,30.25)
    assert again.printer.print_orientation==orientation


@pytest.mark.parametrize('orientation',['normal','landscape','rotate_180','landscape_180'])
@pytest.mark.parametrize('offset',[(0,0),(1.25,.5),(-1,-.5)])
def test_preview_exact_physical_bitmap_and_qr_decodes(tmp_path,orientation,offset):
    config=config_for(tmp_path,orientation,dx=offset[0],dy=offset[1])
    template=design(config)
    app=renderer(template,tmp_path,{})
    logical=app._render_logical_print_image(config,{})
    expected=transform_image(logical,config)
    actual=render_preview(template,{},tmp_path)
    assert actual.size==(mm_to_dots(50.5,203),mm_to_dots(30.25,203))
    assert ImageChops.difference(expected,actual).getbbox() is None
    decoded=zxingcpp.read_barcodes(actual)
    assert any(result.text=='001234567890' for result in decoded)


@pytest.mark.parametrize('language',['tspl','slcs','zpl'])
@pytest.mark.parametrize('orientation',['landscape','landscape_180','rotate_180'])
def test_output_raster_rotates_once(tmp_path,language,orientation):
    config=config_for(tmp_path,orientation,language,dx=.5)
    command=render_command(design(config),{},config,tmp_path,2)
    if language=='tspl':
        assert b'DIRECTION 1\n' in command and b'DIRECTION 0' not in command
        assert b'PRINT 1,2' in command and b'BITMAP 0,0' in command
    elif language=='slcs':
        assert b'SOT' in command and b'SOB' not in command and b'BMP0,0' in command
    else:
        assert b'^PON' in command and b'^POI' not in command and b'^GFA' in command


def test_offset_outside_paper_fails_before_command(tmp_path):
    config=config_for(tmp_path,dx=40)
    with pytest.raises(ValueError,match='영역'):
        render_command(design(config),{},config,tmp_path,1)


def test_preview_does_not_change_settings_or_template(tmp_path):
    config=config_for(tmp_path,'landscape',dx=.5)
    template=design(config)
    before=json.dumps(template,sort_keys=True)
    settings=(tmp_path/'config.ini').read_bytes()
    render_preview(template,{},tmp_path)
    assert json.dumps(template,sort_keys=True)==before
    assert (tmp_path/'config.ini').read_bytes()==settings


@pytest.mark.parametrize('orientation',['normal','landscape','rotate_180','landscape_180'])
def test_white_barcode_quiet_zone_cannot_be_shifted_beyond_stock(orientation):
    size=logical_size(100,80,orientation)
    page=Image.new('RGB',size,'white')
    page.putpixel((size[0]//2,size[1]//2),(0,0,0))
    page.info['protected_bounds']=[(0,0,*size)]
    with pytest.raises(ValueError,match='필수 여백'):
        transform_page(page,(100,80),orientation,offset_x=1)


def test_raster_barcode_clears_underlying_table_rule_from_quiet_zone(tmp_path):
    config=config_for(tmp_path)
    template=design(config)
    template['elements'].insert(0,{'type':'line','x':1,'y':11.2,'width':28,'height':.2,'stroke_width':.2})
    app=renderer(template,tmp_path,{})
    page=app._render_logical_print_image(config,{})
    barcode=template['elements'][-1]
    x,y=mm_to_dots(barcode['x'],203),mm_to_dots(barcode['y'],203)
    w,h=mm_to_dots(barcode['width'],203),mm_to_dots(barcode['height'],203)
    expected=app._render_element_bitmap(dict(barcode,_render_dpi=203),{},w,h,transparent=False).convert('RGB')
    assert ImageChops.difference(page.crop((x,y,x+w,y+h)),expected).getbbox() is None
