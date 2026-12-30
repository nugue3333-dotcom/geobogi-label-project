"""Synthetic BTW fallback regressions. No installed BarTender or real printer required."""
from pathlib import Path
import runpy
import struct
import zlib

import pytest
from PIL import Image, ImageDraw

from barcode_label_automation import btw_edit as edit, btw_edit_ui as dialog, label_designer_app as ui
from barcode_label_automation.bartender_document import _tag


def sample(tmp_path):
    fixture = runpy.run_path(str(Path(__file__).with_name("test_rc22_preview.py")))["fixture"]
    head = fixture()
    body = _tag("BarTender") + _tag("idbtlf")
    body += struct.pack("<11i", 2000, 1000, 0, 0, 0, 0, 0, 2000, 1000, 1, 1) + bytes(43)
    path = tmp_path / "원본.btw"
    path.write_bytes(head[:head.rindex(b"\0\1\x78")+2]+zlib.compress(body+_tag("BackgroundPicturePage")))
    return path


def test_size_and_damage(tmp_path):
    path = sample(tmp_path)
    assert edit.preview(path).info["btw_size_hint"] == (50.8, 25.4)
    path.write_bytes(path.read_bytes()[:-1])
    assert edit.preview(path) is None


def test_read_edit_save_reopen_and_undo(tmp_path, monkeypatch):
    path = sample(tmp_path)
    original = path.read_bytes()
    target = tmp_path / "작업.cllabel"
    app = ui.LabelDesignerApp(tmp_path, register_file_association=False)
    try:
        app.add_element("text")
        app.elements[0]["text"] = "previous"
        monkeypatch.setattr(ui.filedialog, "askopenfilename", lambda **kw: str(path))
        monkeypatch.setattr(ui.filedialog, "asksaveasfilename", lambda **kw: str(target))
        monkeypatch.setattr(ui.messagebox, "showerror", lambda *a, **kw: pytest.fail("load failed"))
        monkeypatch.setattr(app, "_start_background_job", lambda title, work, apply: apply(work()))
        monkeypatch.setattr(ui, "_run_tesseract_stdout", lambda im, **kw:
                            ("5\t1\t1\t1\t1\t1\t40\t30\t125\t25\t95\t0012", im.size))
        monkeypatch.setattr(dialog, "offer", lambda app, source, im: dialog.start_copy(app, source, im, "eng"))
        app.open_template()
        assert len(app._document_tabs) == 2 and app._has_unsaved_changes()
        item, = app._recognition_review_candidates()
        assert item["text"] == "0012"
        with pytest.raises(ValueError, match="미확인"):
            app._validate_output_row({}, row_number=1)
        assert app.confirm_recognized_values({item["id"]: "000003"}) == 1
        assert app.save_template()
        saved = ui._load_editor_document(target)
        assert saved["label"]["btw_proof"] == app.template["label"]["btw_proof"]
        assert any(e["text"] == "000003" for e in saved["elements"])
        app._switch_document_tab(0)
        assert app.elements[0]["text"] == "previous" and path.read_bytes() == original
    finally:
        app.destroy()


@pytest.mark.parametrize("bad", ["", "  ", "{{qty}}", "x\0y"])
def test_bad_manual_text(bad):
    with pytest.raises(ValueError):
        dialog.make_item("text", bad, (0, 0, 50, 50), (100, 100), {})


def test_manual_code_preserves_zeroes():
    item = dialog.make_item("barcode", "0000123", (0, 0, 50, 50), (100, 100), {})
    assert item["text"] == "0000123" and item["barcode_type"] == "unconfirmed"
    assert not item["review_confirmed"] and item["ocr_source_region"] == [0, 0, .5, .5]


def test_ignore_invalid_recognition():
    tsv = "5\t1\t1\t1\t1\t1\t40\t30\t125\t25\t95\t{{price}}"
    assert not list(edit._lines(tsv, (1000, 1000)))
    assert not list(edit._lines(tsv.replace("{{price}}", "123"), (99, 99)))


def test_no_external_app_without_consent(tmp_path, monkeypatch):
    monkeypatch.setattr(ui.messagebox, "askyesno", lambda *a, **kw: False)
    dialog.import_original(object(), sample(tmp_path))


def test_proof_is_data_only():
    with pytest.raises(ValueError):
        ui.normalize_template({"label": {"btw_proof": "C:/bad.png"}})


def test_thin_rules_both_directions():
    im = Image.new("L", (200, 100), 255)
    draw = ImageDraw.Draw(im)
    draw.line((0, 15, 199, 15), fill=0)
    draw.line((35, 0, 35, 99), fill=0)
    assert {e["rotation"] for e in edit._rules(im, dict(width_mm=80, height_mm=40))} == {0, 90}


def test_startup_does_not_cover_pending_import(tmp_path):
    editor = ui.LabelDesignerApp(tmp_path, register_file_association=False)
    try:
        editor._active_background_job = {"title": "BTW"}
        editor._offer_start_dialog()
        assert editor.grab_current() is None
    finally:
        editor.destroy()
