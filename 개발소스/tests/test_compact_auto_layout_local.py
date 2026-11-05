from dataclasses import replace
from configparser import ConfigParser

import pytest
import zxingcpp
from PIL import Image,ImageChops

from barcode_label_automation.excel_reader import LabelRow
from barcode_label_automation.templates import render_label,render_auto_page,default_barcode_config,mm_to_dots,render_slcs,render_tspl,render_zpl
from barcode_label_automation.media_geometry import transform_page
from barcode_label_automation.config import DEFAULTS
from barcode_label_automation.label_media import write_config_atomic
from barcode_label_automation.label_manager_app import automatic_preview_image, _printable_rows_from_label_rows
from barcode_label_automation.data_store import save_label_rows
from barcode_label_automation.excel_reader import read_labels
from test_media_engine_payload import decode_page


ROW=LabelRow('00001','SENSOR BRACKET','001234567890','LOT250531',100,137,
    source_fields=(('상품명','SENSOR BRACKET'),('상품코드','00001'),('LOT','LOT250531'),('수량','100')))


@pytest.mark.parametrize('language',['slcs','tspl','zpl'])
@pytest.mark.parametrize('dpi',[203,300,600])
@pytest.mark.parametrize('kind',['code128','qr','datamatrix'])
def test_four_fields_fit_40x20_without_lost_text_or_barcode_resize(language,dpi,kind):
    config=replace(default_barcode_config(),barcode_type=kind)
    page=render_auto_page(ROW,40,20,dpi,config,language=language)
    layout=page.info['automatic_layout']
    assert len(layout['fields'])==4
    assert all(value in '\n'.join(layout['fields']) for value in ['SENSOR BRACKET','00001','LOT250531','100'])
    assert layout['font_pt']>=5
    symbol=layout['symbol_bounds']
    x,y,w,h=symbol
    assert 0<=x<x+w<=page.width and 0<=y<y+h<=page.height
    for tx,ty,tw,th in layout['field_bounds']:
        assert 0<=tx<tx+tw<=page.width and 0<=ty<ty+th<=page.height
        assert tx+tw<=x or x+w<=tx or ty+th<=y or y+h<=ty
    decoded=zxingcpp.read_barcodes(page)
    assert any(code.text==ROW.barcode for code in decoded)
    command=render_label(language,ROW,40,20,dpi,barcode_config=config)
    actual=decode_page(command,language,page.width,page.height)
    expected=page.convert('1',dither=Image.Dither.NONE).convert('RGB')
    assert ImageChops.difference(actual,expected).getbbox() is None
    assert {'slcs':b'P137','tspl':b'PRINT 1,137','zpl':b'^PQ137'}[language] in command
    if kind=='code128':assert layout['human_readable']==ROW.barcode
    else:assert layout['placement']=='side'


@pytest.mark.parametrize('language',['slcs','tspl','zpl'])
@pytest.mark.parametrize('orientation',['normal','rotate_180','landscape','landscape_180'])
def test_compact_print_orientation_and_offsets_are_not_applied_twice(language,orientation):
    row=replace(ROW,barcode='001234',source_fields=(('A','1'),('B','2'),('C','3'),('D','4')))
    command=render_label(language,row,40,20,203,print_orientation=orientation,offset_x_mm=.1)
    raw=render_auto_page(row,40,20,203,orientation=orientation,language=language)
    expected=transform_page(raw,(320,160),orientation,1,0).convert('1',dither=Image.Dither.NONE).convert('RGB')
    actual=decode_page(command,language,320,160)
    assert ImageChops.difference(actual,expected).getbbox() is None
    assert any(c.text==row.barcode for c in zxingcpp.read_barcodes(actual))


@pytest.mark.parametrize('render',[render_slcs,render_tspl,render_zpl])
def test_direct_renderer_uses_same_measured_compact_page(render):
    assert isinstance(render(ROW,40,20,203),bytes)


def test_cannot_fit_never_silently_drops_fields_or_shrinks_below_5pt():
    row=replace(ROW,source_fields=tuple((str(i),'value') for i in range(40)))
    with pytest.raises(ValueError,match='5pt'):render_label('slcs',row,40,20,203)
    row=replace(ROW,source_fields=(('A','X'*500),('B','2'),('C','3'),('D','4')))
    with pytest.raises(ValueError,match='5pt'):render_label('slcs',row,40,20,203)


def test_large_configured_2d_symbol_is_rejected_instead_of_shrunk():
    barcode=replace(default_barcode_config(),barcode_type='qr',qr_cell_size=10)
    with pytest.raises(ValueError,match='바코드'):render_label('slcs',ROW,40,20,203,barcode_config=barcode)


def test_manual_barcode_position_does_not_turn_into_auto_layout():
    with pytest.raises(ValueError,match='최대 2개'):
        render_label('slcs',ROW,40,20,203,barcode_config=replace(default_barcode_config(),auto_layout=False))


def test_automatic_preview_preserves_input_files_and_matches_print_bitmap(tmp_path):
    parser=ConfigParser(interpolation=None);parser.read_dict(DEFAULTS)
    parser.set('printer','brand','bixolon');parser.set('printer','mode','network');parser.set('printer','ip','127.0.0.1')
    parser.set('label','width_mm','40');parser.set('label','height_mm','20')
    path=tmp_path/'config.ini';write_config_atomic(path,parser)
    before=path.read_bytes()
    rows=[{'item_code':'00001','item_name':'SENSOR BRACKET','barcode':'001234567890','lot_no':'LOT250531','qty':'100','print_qty':'137'}]
    row_before=[dict(r) for r in rows]
    preview=automatic_preview_image(rows,tuple(rows[0]),path)
    queue=tmp_path/'print_queue.xlsx'
    save_label_rows(queue,_printable_rows_from_label_rows(rows,tuple(rows[0])))
    actual_row=read_labels(queue)[0]
    assert actual_row.source_fields == (('상품 코드','00001'),('상품명','SENSOR BRACKET'),('LOT','LOT250531'),('수량','100'))
    expected=decode_page(render_label('slcs',actual_row,40,20,203),'slcs',320,160)
    assert ImageChops.difference(preview,expected).getbbox() is None
    assert rows==row_before and path.read_bytes()==before


def test_multiline_field_height_is_measured_without_colliding_with_barcode():
    row=replace(ROW,source_fields=(('품명','두 줄\n제품'),('코드','00001'),('LOT','L01'),('수량','1')))
    page=render_auto_page(row,40,20,203,language='slcs')
    layout=page.info['automatic_layout']
    assert '두 줄\n제품' in layout['fields'][0]
    x,y,w,h=layout['symbol_bounds']
    assert all(ty+th<=y or tx+tw<=x for tx,ty,tw,th in layout['field_bounds'])
