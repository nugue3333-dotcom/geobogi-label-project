from pathlib import Path
import runpy
import struct
import zlib

import pytest
from barcode_label_automation import bartender_document as doc, bartender_preview as preview


def legacy(n=770):
    tests = runpy.run_path(str(Path(__file__).with_name("test_bartender_preview.py")))
    data = tests["alternate"](88634).replace(b"=Example;", b"=10.1;")
    length = bytes([n]) if n < 255 else b"\xff" + struct.pack("<H", n)
    prefix = b"\xff\xfe\xff"
    data = data.replace(prefix + bytes(5), prefix + length + b"X\0"*n + struct.pack("<I", 1), 1)
    return data[:-5] + zlib.compress(doc._tag("BarTender")+doc._tag("idbtlf")+doc._tag("BackgroundPicturePage"))


@pytest.mark.parametrize("n", [1, 254, 255, 770, 4096])
def test_only_reference(tmp_path, n):
    f = tmp_path / "old.btw"
    data = legacy(n)
    f.write_bytes(data)
    assert preview.has_alternate_preview(f)
    assert preview.read_bartender_preview(f).size == (260, 130)
    with pytest.raises(ValueError, match="10.1"):
        doc.read_document(f)
    assert f.read_bytes() == data


@pytest.mark.parametrize("data", [legacy(4097), legacy()[:-2], legacy()+b"!", legacy().replace(b"88634", b"88734")], ids=["limit","short","tail","version"])
def test_bad_preview(tmp_path, data):
    f = tmp_path / "bad.btw"
    f.write_bytes(data)
    assert not preview.has_alternate_preview(f)


def test_sheet_reference_needs_consent(tmp_path, monkeypatch):
    from barcode_label_automation import label_designer_app as designer
    payload = legacy()
    page = struct.pack("<11i", 8500, 11000, 0, 500, 500, 250, 250, 4000, 2000, 5, 2)
    stub = doc._tag("BarTender")+doc._tag("idbtlf")
    marker = doc._tag("BackgroundPicturePage")
    f = tmp_path / "sheet.btw"
    f.write_bytes(payload[:-len(zlib.compress(stub+marker))] + zlib.compress(stub+page+bytes(43)+marker))
    app = designer.LabelDesignerApp.__new__(designer.LabelDesignerApp)
    app.template = {"label": {"width_mm": 60, "height_mm": 40}}
    app.base_dir = tmp_path
    app.elements = []
    monkeypatch.setattr(designer.messagebox, "askyesno", lambda *a, **kw: False)
    assert not app._add_design_reference(f)
    assert app.template["label"]["width_mm"] == 60 and not app.elements
    monkeypatch.setattr(designer.messagebox, "askyesno", lambda *a, **kw: True)
    from types import SimpleNamespace
    app.status_var = SimpleNamespace(set=lambda value: None)
    for name in ("_load_values_to_controls", "load_selected_properties", "redraw", "_animate_selected_element"):
        setattr(app, name, lambda: None)
    assert app._add_design_reference(f)
    assert app.template["label"] == dict(width_mm=101.6, height_mm=50.8, columns=1)
    assert not app.elements[0]["printable"]


def test_rc_never_uses_another_engine(tmp_path, monkeypatch):
    from barcode_label_automation import label_designer_app as host
    monkeypatch.setattr(host.sys, "frozen", True, raising=False)
    monkeypatch.setattr(host, "executable_dir", lambda: tmp_path)
    (tmp_path / "ChaeumLAB-RC1.txt").touch()
    other = tmp_path / "other.exe"
    other.touch()
    monkeypatch.setenv("TESSERACT_EXE", str(other))
    assert host._resolve_tesseract_executable() is None
    engine = tmp_path / "tools/ocr/tesseract.exe"
    engine.parent.mkdir(parents=True)
    engine.touch()
    assert host._resolve_tesseract_executable() == engine
    assert host._tesseract_data_dir(engine) == engine.parent / "tessdata"
