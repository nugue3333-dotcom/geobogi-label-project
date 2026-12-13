"""Construct minimal synthetic archive records. No private label fixtures."""
import json
import struct
import tkinter as tk
import zlib
from io import BytesIO

import pytest
from PIL import Image

from barcode_label_automation import bartender_document as bt
from barcode_label_automation import bartender_document_ui as ui
from barcode_label_automation import label_designer_app as designer


def s(text):
    body = text.encode('utf-16le')
    return b'\xff\xfe\xff' + bytes([len(body)//2]) + body


def name(label):
    return s(label) + bytes(16) + b'\xff\xff'


def header(kind):
    return b'\xff\xff\x01\0' + struct.pack('<H', len(kind)) + kind


def text(title, value, x, y):
    prefix = struct.pack('<5i', x,y,0,0,1) + s('DataSource') + bytes(41) + name(title)
    field = bytearray(1216)
    field[:13] = b'\0'+s('')+bytes(4)+b'\x01\x00\x03\x80'
    field[-40:] = s('(???) ???-????')+s('')+b'\xff'*4
    style = bytearray(328)
    style[:5] = b'\x01'+s('')
    struct.pack_into('<6i',style,147,-300,-300,0,900,900,400)
    struct.pack_into('<i',style,252,900)
    struct.pack_into('<5i',style,308,x-100,y-100,0,0,1)
    return prefix+field+s(value)+style+s('Box Options')+bytes(41)+name('nested')+bytes(4)+b'\xff'*4


def body():
    page = struct.pack('<11i',2100,1200,0,0,0,50,50,2000,1200,1,1) + bytes(43)
    line = (struct.pack('<5i',900,500,0,0,3)+s('Line Options')+bytes(41)+name('divider')
            +struct.pack('<7i',800,900,100,900,900,500,14)+bytes(39))
    frame = (struct.pack('<5i',80,50,0,0,0)+s('Box Options')+bytes(41)+name('frame')
             +struct.pack('<3i',1000,1800,14*256)+bytes(70))
    return (s('BarTender')+s('idbtlf')+page+s('BackgroundPicturePage')+s('form')
            +b'\x01\0\0\0'+s('')+bytes(4)+b'\x01\x02\0\0\0\x04\0'
            +header(b'TextData')+text('key','번호',200,900)+b'\x0d\x80'+text('value','0017',1100,900)
            +header(b'LineData')+line+header(b'BoxData')+frame+struct.pack('<5H',4,14,20,27,29)
            +bytes(32)+header(b'BackgroundData')+s('external.xlsx'))


def archive(data):
    prefix = (b'\r\nBar Tender Format File\r\nDocument: CompatibleVersion=2016 R1; ArchiveVersion=88734\r\n\x1a'
              +struct.pack('<6I',88734,2,0,88734,100,10002)+s('')+bytes(4))
    for mode in ['RGB','L']:
        out = BytesIO()
        Image.new(mode,(100,60)).save(out,'PNG')
        png = out.getvalue()
        prefix += struct.pack('<I',len(png))+png
    return prefix + b'\0\1' + zlib.compress(data)


def test_position_only_preserves_content_and_reverses_exactly(tmp_path):
    source = tmp_path/'원본.btw'
    original = archive(body())
    source.write_bytes(original)
    doc = bt.read_document(source)
    assert [a.kind for a in doc.items] == ['text','text','line','box']
    assert (doc.width,doc.height) == (2000,1200)
    d = doc.move('value', 1115*bt.MM, 862*bt.MM)
    assert d.prefix == doc.prefix and len(d.body) == len(doc.body)
    expected = bytearray(doc.body)
    value = doc.items[1]
    for pos in value.coords:
        x,y = struct.unpack_from('<ii',doc.body,pos)
        struct.pack_into('<ii',expected,pos,x+15,y-38)
    assert bytes(expected) == d.body and d.items[1].value == '0017'
    out = tmp_path/'changed.BTW'
    bt.save_new(d,out)
    assert bt.read_document(out) == d
    assert d.move('value',1100*bt.MM,900*bt.MM) == doc
    for path in (out,source):
        with pytest.raises(FileExistsError):
            bt.save_new(d,path)
    assert source.read_bytes() == original


def test_copy_into_reviewable_elements_never_activates_links(tmp_path):
    doc = bt.parse(archive(body()))
    out = tmp_path/'draft.cllabel'
    bt.save_new(doc,out)
    assert 'external.xlsx' not in out.read_text('utf8')
    payload = designer.normalize_template(json.loads(out.read_text('utf8')))
    title,value,line,box = payload['elements']
    assert value['review_source']=='btw' and not title['review_confirmed']
    assert value['text']=='0017' and value['rotation']==270 and not value['field']
    assert line['rotation']==90 and line['x']+0.5 == pytest.approx(900*bt.MM)
    assert box['type']=='box' and box['stroke_width']==0.36
    with pytest.raises(ValueError):
        bt.save_new(doc,tmp_path/'bad.png')


@pytest.mark.parametrize('change',[
    lambda raw:raw[:20], lambda raw:raw[:-1], lambda raw:raw+b'x',
    lambda raw:raw.replace(b'2016 R1',b'2022 R1'),
    lambda raw:raw.replace(b'\x89PNG',b'\x89ZIP'),
    lambda raw:archive(body().replace(b'TextData',b'CodeData')),
    lambda raw:archive(body().replace(s('value'),s('key'))),
    lambda raw:archive(body().replace(s('0017'),s('{id}'))),
    lambda raw:archive(body().replace(b'\x0d\x80',b'\x01\x80')),
    lambda raw:archive(body().replace(b'BackgroundData',b'None')),
    lambda raw:archive(body().replace(struct.pack('<ii',900,900),struct.pack('<ii',450,900))),
    lambda raw:archive(body().replace(s('Line Options'),s('Other'))),
    lambda raw:archive(body().replace(s('DataSource'),s('other'))),
    lambda raw:archive(body()+bytes(bt.MAX_BODY)),
    lambda raw:raw+bytes(bt.MAX_FILE),
])
def test_refuse_unsupported_and_damaged_archives(change):
    with pytest.raises(ValueError,match='BarTender'):
        bt.parse(change(archive(body())))


@pytest.mark.parametrize('key,x,y',[('key',-1,5),('key',55,12),('key',5,1),('key',1,float('nan')),
                                     ('key',float('inf'),2),('divider',5,5),('missing',5,5)])
def test_reject_invalid_moves(key,x,y):
    doc=bt.parse(archive(body()))
    with pytest.raises(ValueError):
        doc.move(key,x,y)
    assert doc.body == body()


def test_interactive_save_guard_cancel_and_undo(tmp_path,monkeypatch):
    src = tmp_path/'demo.btw'
    src.write_bytes(archive(body()))
    root = tk.Tk()
    try:
        editor = ui.BartenderEditor(root)
        editor.load(src)
        root.update()
        assert editor.item().value == '번호'
        editor.objects.current(1)
        editor.select(None)
        assert editor.item().value == '0017'
        editor.fields[0].delete(0,'end')
        editor.fields[0].insert(0,'30')
        editor.save(False)
        assert '위치 적용' in editor.status.get()
        editor.apply()
        assert editor.doc != editor.original
        monkeypatch.setattr(ui.messagebox,'askyesno',lambda *a,**k:False)
        editor.save(True)
        assert list(tmp_path.iterdir()) == [src]
        monkeypatch.setattr(ui.filedialog,'asksaveasfilename',lambda **k:'')
        editor.save(False)
        assert editor.saved != editor.doc
        editor.revert()
        assert editor.doc == editor.original
        editor.move(30,22)
        monkeypatch.setattr(ui.messagebox,'askyesno',lambda *a,**k:True)
        dest = tmp_path/'move.btw'
        monkeypatch.setattr(ui.filedialog,'asksaveasfilename',lambda **k:str(dest))
        editor.save(True)
        assert bt.read_document(dest)==editor.doc
        assert src.read_bytes()==archive(body())
    finally:
        root.destroy()


def test_designer_imports_in_new_tab_and_blocks_unconfirmed_print(tmp_path,monkeypatch):
    src = tmp_path/'demo.btw'
    src.write_bytes(archive(body()))
    dest = tmp_path/'draft.cllabel'
    prev = tmp_path/'active.cllabel'
    prev.write_text('{"version":1,"label":{"width_mm":50,"height_mm":30},"elements":[]}',encoding='utf8')
    app = designer.LabelDesignerApp(tmp_path,initial_template_path=prev,register_file_association=False)
    try:
        app.update()
        monkeypatch.setattr(ui.filedialog,'asksaveasfilename',lambda **kw:str(dest))
        monkeypatch.setattr(ui.messagebox,'askyesno',lambda *a,**kw:True)
        monkeypatch.setattr(ui.messagebox,'askyesnocancel',lambda *a,**kw:True)

        def exercise(dialog):
            app.update()
            editor = next(w for w in dialog.winfo_children() if isinstance(w,ui.BartenderEditor))
            editor.load(src)
            editor.save(False)

        monkeypatch.setattr(app,'wait_window',exercise)
        app.open_bartender_editor()
        app.update()
        assert app.template_path==dest.resolve() and len(app.elements)==4
        assert app.data_source_path is None and app.elements[1]['text']=='0017'
        with pytest.raises(ValueError,match='미확인'):
            app._validate_output_row({},row_number=1)
        app._switch_document_tab(0)
        assert app.template_path==prev.resolve()
    finally:
        app.destroy()


def _widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from _widgets(child)


def _button(parent, caption):
    return next(w for w in _widgets(parent)
                if isinstance(w, (tk.Button, designer.ttk.Button)) and w.cget("text") == caption)


def test_direct_open_edit_print_review_cancel_and_save_copy(tmp_path, monkeypatch):
    src = tmp_path / "도안.BTW"
    original = archive(body())
    src.write_bytes(original)
    app = designer.LabelDesignerApp(tmp_path, register_file_association=False)
    try:
        app.update()
        sent = []
        monkeypatch.setattr(app, "_dispatch_prepared_print", lambda *a, **kw: sent.append(True))
        options = {}

        def choose(**kw):
            options.update(kw)
            return str(src)

        monkeypatch.setattr(designer.filedialog, "askopenfilename", choose)
        app.open_template()
        app.update()
        assert "*.btw" in options["filetypes"][0][1]
        assert app.template_path == src and len(app.elements) == 4
        assert app.data_source_path is None
        # The outer frame appears after the text in the source archive.
        for element in app.elements[:2]:
            left, top, right, bottom = app.element_bbox(element)
            x, y = (left + right) / 2, (top + bottom) / 2
            assert app.find_element_at(x, y) is element
        click = tk.Event()
        click.x = round(x - app.canvas.canvasx(0))
        click.y = round(y - app.canvas.canvasy(0))
        app.on_canvas_double_click(click)
        edit = app.grab_current()
        entry = next(w for w in _widgets(edit) if isinstance(w, designer.ttk.Entry) and w.get() == "0017")
        entry.delete(0, "end")
        entry.insert(0, "0021")
        _button(edit, "확인").invoke()
        app.update()
        assert app.elements[1]["text"] == "0021"
        app._switch_document_tab(0)
        app.open_template()
        assert len(app._document_tabs) == 2 and app.elements[1]["text"] == "0021"

        app.open_print_dialog()
        review = app.grab_current()
        assert review.title() == "BarTender · 인쇄 전 확인"
        review.destroy()
        with pytest.raises(ValueError, match="미확인"):
            app._validate_output_row({}, row_number=1)
        app.open_print_dialog()
        _button(app.grab_current(), "전체 확인 후 인쇄 설정").invoke()
        printing = app.grab_current()
        assert printing.title() == "인쇄"
        assert all(e["review_confirmed"] for e in app.elements[:2])
        _button(printing, "취소").invoke()
        assert not list(tmp_path.rglob("*.cllabel"))
        assert sent == []
        assert not list((tmp_path / "out").glob("designer_label_*"))

        monkeypatch.setattr(designer.filedialog, "asksaveasfilename", choose)
        errors = []
        monkeypatch.setattr(designer.messagebox, "showerror", lambda title, *a, **kw: errors.append(title))
        assert not app.save_template() and errors == ["저장 형식 확인"]
        assert options["initialfile"] == "도안.cllabel"
        dest = tmp_path / "보관.cllabel"
        monkeypatch.setattr(designer.filedialog, "asksaveasfilename", lambda **kw: str(dest))
        assert app.save_template()
        assert designer.load_template_file(dest)["elements"][1]["text"] == "0021"
        assert src.read_bytes() == original
    finally:
        app.destroy()


def test_drop_btw_preserves_previous_work_on_error_and_disallows_automatic_print(tmp_path):
    src = tmp_path / "한글 파일.btw"
    src.write_bytes(archive(body()))
    with pytest.raises(ValueError, match="확인"):
        designer._resolve_initial_document(src, tmp_path, print_requested=True)
    app = designer.LabelDesignerApp(tmp_path, initial_template_path=src, register_file_association=False)
    try:
        app.update()
        assert app.elements[1]["text"] == "0017"
        app.confirm_recognized_values({str(app.elements[1]["id"]): " 0018 "})
        broken = tmp_path / "unknown.btw"
        broken.write_bytes(archive(body().replace(b"TextData", b"CodeData")))
        with pytest.raises(ValueError, match="btw"):
            app._start_document_tab(broken)
        assert app.template_path == src and len(app._document_tabs) == 1
        assert app.elements[1]["text"] == " 0018 " and app._has_unsaved_changes()
        assert src.read_bytes() == archive(body())
    finally:
        app.destroy()


def test_2016_object_font_size_and_horizontal_scaling_are_preserved():
    item = bt.parse(archive(body())).editable_template()["elements"][0]
    assert (item["font_size"], item["text_scale_x"]) == (15, .9)
    assert not item.get("fit_source_ink")


@pytest.mark.parametrize("issue", ["", "missing-rule", "stale", "multiple", "paper-ratio"])
def test_only_fit_single_text_inside_matching_preview_cell(monkeypatch, issue):
    from PIL import ImageDraw
    from barcode_label_automation import bartender_preview

    frame = bt.Item("frame", "box", 100, 100, 800, 800, stroke=4)
    text = bt.Item("text", "text", 220, 700, 160, 400, value="17")
    items = (frame, text)
    if issue == "multiple":
        items += (bt.Item("other", "text", 520, 600, 140, 300, value="X"),)
    doc = bt.Document(b"", b"", 1000, 1000, items)
    mask = Image.new("L", (500, 520 if issue == "paper-ratio" else 500), 255)
    draw = ImageDraw.Draw(mask)
    draw.rectangle((50, 50, 450, 450), outline=0, width=2)
    if issue == "missing-rule":
        draw.line((50, 50, 450, 50), fill=255, width=6)
    start = 315 if issue == "stale" else 121
    draw.rectangle((start, 184, start+59, 346), fill=0)
    monkeypatch.setattr(bartender_preview, "read_preview_stream", lambda stream: mask)
    item = doc.editable_template()["elements"][1]
    if issue:
        assert item == doc.template()["elements"][1]
    else:
        assert item["text"] == "17" and item["fit_source_ink"]
        assert item["width"] == pytest.approx(120*bt.MM, abs=.001)
