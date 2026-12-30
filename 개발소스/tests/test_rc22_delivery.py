"""Portable OCR and nonprinting document regressions. Synthetic inputs only."""
from pathlib import Path
import runpy

import pytest

from barcode_label_automation import label_designer_app as app, runtime_paths


@pytest.mark.parametrize('width,height', [(100,100), (101.6,50.8), (60.05,40.07)])
def test_ocr_minimum_stays_inside_at_both_edges(width, height):
    label = dict(width_mm=width, height_mm=height)
    x,y,w,h = app._pixel_box_to_label_mm((3999,1999,4000,2000),(4000,2000),label)
    assert w == h == 1 and 0 <= x <= width-1+1e-9 and 0 <= y <= height-1+1e-9
    for i in range(1,101):
        box = (i*39,i*19,4000,2000)
        a = app._pixel_box_to_label_mm(box,(4000,2000),label, pad_mm=.08)
        b = app._pixel_box_to_label_mm(tuple(n*2 for n in box),(8000,4000),label,pad_mm=.08)
        assert a == b and a[0]+a[2]<=width+1e-9 and a[1]+a[3]<=height+1e-9


def test_rc22_models_and_preferences_are_isolated(tmp_path, monkeypatch):
    (tmp_path/'ChaeumLAB-RC2.2.txt').touch()
    monkeypatch.setattr(app.sys,"frozen",True,raising=False)
    monkeypatch.setattr(app,"executable_dir",lambda: tmp_path)
    monkeypatch.setattr(runtime_paths,"executable_dir",lambda: tmp_path)
    other = tmp_path/'other.exe'
    other.touch()
    monkeypatch.setenv("TESSERACT_EXE", str(other))
    assert app._resolve_tesseract_executable() is None
    local = tmp_path/'tools/ocr/tesseract.exe'
    local.parent.mkdir(parents=True)
    local.touch()
    assert app._resolve_tesseract_executable() == local
    assert app._tesseract_data_dir(local) == local.parent/'tessdata'
    assert runtime_paths._local_app_data_dir().name == 'LabelPrintNext-RC2.2'


def test_reference_tab_requires_consent_and_keeps_original(tmp_path,monkeypatch):
    sample = runpy.run_path(str(Path(__file__).with_name("test_rc22_preview.py")))["fixture"]()
    path = tmp_path/'도안.BTW'
    path.write_bytes(sample)
    editor = app.LabelDesignerApp(tmp_path,register_file_association=False)
    try:
        editor.add_element("text")
        editor.elements[0]["text"]="00120"
        monkeypatch.setattr(app.filedialog, "askopenfilename",lambda **kw: str(path))
        monkeypatch.setattr(app.messagebox, "showerror",lambda *a,**kw: pytest.fail("preview failed"))
        monkeypatch.setattr(app.messagebox, "askyesno",lambda *a,**kw: False)
        editor.open_template()
        assert len(editor._document_tabs)==1 and editor.elements[0]["text"]=="00120"
        assert not list(tmp_path.rglob("*.png"))
        monkeypatch.setattr(app.messagebox, "askyesno",lambda *a,**kw: True)
        editor.open_template()
        assert len(editor._document_tabs)==2 and editor.grab_current() is None
        guide, = editor.elements
        assert guide["printable"] is False and guide["analysis_applied"] is False
        assert "인쇄 제외" in editor.status_var.get()
        editor._switch_document_tab(0)
        assert editor.elements[0]["text"]=="00120" and path.read_bytes()==sample
        with pytest.raises(ValueError):
            app._resolve_initial_document(path,tmp_path,print_requested=True)
    finally:
        editor.destroy()
