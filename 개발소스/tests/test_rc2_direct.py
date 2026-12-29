"""Generated test archives only. No real documents or device names."""
import io
from pathlib import Path
import runpy
import struct
import zlib

from PIL import Image, ImageDraw
import pytest

from barcode_label_automation import btw_snapshot as snap
from barcode_label_automation import label_designer_app as app
from barcode_label_automation.bartender_document import _tag as tag, _definition as cls


def legacy():
    png = runpy.run_path(str(Path(__file__).with_name('test_bartender_preview.py')))['png_record']
    prefix = b'\r\nBar Tender Format File\r\nDocument: CompatibleVersion=10.1; ArchiveVersion=88634\r\n\x1a'
    prefix += struct.pack('<4I',88634,2,0,88634)+bytes(8)+tag('Demo')+bytes(4)
    pic = Image.new('RGB',(400,200),'white')
    for y in (30,65):
        ImageDraw.Draw(pic).rectangle((20,y,250,y+20),fill='black')
    prefix += png(pic)+png(Image.new('L',pic.size,0))+b'\0\1'
    body = tag('BarTender')+tag('idbtlf')
    body += struct.pack('<11i',4000,2000,0,0,0,0,0,4000,2000,1,1)+bytes(43)+tag('BackgroundPicturePage')
    body += tag('Column')+b'\x03\x80'+tag('Column')+bytes(4)+tag('')+b'\xff\0'
    body += snap.VALUE+tag('Sample 0007')+b'\1'+tag('')+cls(b'ExternalFileDs')
    body += snap.ROOT+b'\2\0'+cls(b'TextData')+snap.VALUE+tag('Header')+b'\1'+tag('Header')
    frame = snap.BOX+bytes(40)+tag('Box')+bytes(16)+b'\xff\xff'+bytes(4)+b'\xff'*4
    body += frame+cls(b'RichTextData')+cls(b'ScriptDs')+struct.pack('<I',1)+tag('Column')
    body += bytes(5)+b'\xff\xff'+frame+b'\1\0\xff\xff'
    return prefix+zlib.compress(body)


def artist():
    example = runpy.run_path(str(Path(__file__).with_name('test_artist_picture.py')))['embedded_example']
    return example().replace(struct.pack('<II',2,3),struct.pack('<II',2,4))


def test_direct_without_ocr(tmp_path):
    for name, data in [('legacy.btw',legacy()),('embedded.lafx',artist())]:
        f = tmp_path/name
        f.write_bytes(data)
        doc = app._load_editor_document(f)
        if name.endswith('.btw'):
            assert [i['text'] for i in doc['elements']]==['Header','Sample 0007']
        else:
            assert sum(bool(i.get('artist_picture_png')) for i in doc['elements'])==2
        assert all(not i.get('review_confirmed') for i in doc['elements'])
        copy = f.with_suffix('.cllabel')
        app._atomic_write_json(copy,doc)
        assert app._load_editor_document(copy)['elements']==doc['elements']
        assert f.read_bytes()==data
        f.write_bytes(data[:-4])
        with pytest.raises(ValueError):
            app._load_editor_document(f)


def test_reject_conflicting_snapshots():
    buf = snap.VALUE+tag('0012')+b'\1'+tag('0013')
    with pytest.raises(ValueError):
        snap._cached(buf,0,len(buf))


def test_embedded_jpeg_only():
    buf = io.BytesIO()
    Image.new('RGB',(40,40),'red').save(buf,'JPEG')
    data = buf.getvalue()
    payload = tag('jpg')+struct.pack('<I',len(data))+data+bytes(42)
    assert snap._photo(payload,0,len(payload))['artist_picture_png']
    with pytest.raises(ValueError):
        snap._photo(payload,0,len(payload)-1)
