"""Synthetic records only. No customer labels or manufacturer DLLs in this suite."""
from __future__ import annotations

import struct
import tkinter as tk

import pytest

from barcode_label_automation import label_artist as artist
from barcode_label_automation import label_artist_ui as ui
from barcode_label_automation import label_designer_app as designer


def string(value=""):
    data = value.encode("utf-16-le")
    return b"\xff\xfe\xff" + bytes([len(data) // 2]) + data


def record(kind, name, text, coords, field=""):
    prefix = struct.pack("<III", kind, 2, 7) + string(name) + string(text)
    return (prefix + bytes(9) + struct.pack("<4d", *coords) + string(field)
            + bytes(44) + string() * 2)


def tx(name, text, coords):
    return (record(4, name, text, coords) + bytes(56) + string("Arial")
            + struct.pack("<f", 12) + bytes(61) + string("data") + bytes(16))


def example():
    doc = struct.pack("<II", 2, 7) + string("Demo")
    doc += bytes(5) + struct.pack("<I", 203) + bytes(3) + string() + string("50") + string("30")
    doc += string("path.xlsx") + struct.pack("<IIII", 96, 189, 113, 2)
    doc += struct.pack("<IHHH", 7, 65535, 1, 14) + b"CEntityBarcode"
    doc += record(7, "code", "00123", (10, 4, 100, 20), "SKU")
    doc += bytes(93) + string() * 3 + bytes(28) + string("Arial") + bytes(59) + string() * 2
    doc += struct.pack("<6i", 0, 10, 4, 100, 16, 0)
    doc += tx("", "00123", (40, 17, 40, 17)) + tx("", "00123", (30, 17, 70, 21))
    doc += bytes(52) + struct.pack("<IHHH", 4, 65535, 1, 11) + b"CEntityText"
    return doc + tx("caption", "샘플", (10, 30, 100, 55))


def test_pilot_roundtrip_moves_bars_and_captions_and_preserves_source(tmp_path):
    data = example()
    original = tmp_path / "원본.LAFX"
    original.write_bytes(data)
    doc = artist.read_label(original)
    barcode, text = doc.items
    assert (doc.width, doc.height, doc.dpi) == (50, 30, 203)
    assert barcode.value == "00123" and barcode.field == "SKU"
    assert text.value == "샘플"
    shifted = doc.moved("code", 11, 2)
    dst = tmp_path / "copy.lafx"
    artist.save_copy(shifted, dst)
    reopened = artist.read_label(dst)
    assert reopened == shifted
    assert reopened.items[1] == text
    assert reopened.items[0].rect == (21, 6, 111, 22)
    assert struct.unpack_from("<4i", reopened.data, barcode.bars_offset) == (21, 6, 111, 18)
    for position in barcode.positions:
        before = struct.unpack_from("<4d", data, position)
        after = struct.unpack_from("<4d", reopened.data, position)
        assert tuple(a - b for a, b in zip(after, before)) == (11, 2, 11, 2)
    assert reopened.moved("code", -11, -2).data == original.read_bytes() == data
    with pytest.raises(FileExistsError):
        artist.save_copy(shifted, original)
    with pytest.raises(ValueError):
        artist.save_copy(shifted, tmp_path / "bad.cllabel")


def test_template_requires_explicit_symbol_review_and_never_executes_db(tmp_path):
    doc = artist.parse(example()).moved("caption", 5, -2)
    with pytest.raises(ValueError, match="종류"):
        doc.template({})
    path = tmp_path / "검토.cllabel"
    artist.save_copy(doc, path, codes={"code": "code128"})
    template = designer.load_template_file(path)
    bar, text = template["elements"]
    assert "data_source" not in template
    assert bar["field"] == "" and bar["text"] == "00123" and bar["barcode_type"] == "code128"
    assert not bar["review_confirmed"] and not text["review_confirmed"]
    assert text["x"] == round(15 * 25.4 / 96, 2)
    assert "path.xlsx" not in path.read_text("utf-8")


@pytest.mark.parametrize("change", [
    lambda s: s[:5], lambda s: s[:-1], lambda s: s + b"x",
    lambda s: s.replace(b"CEntityBarcode", b"CEntityPicture"),
    lambda s: s.replace(artist.VERSION, struct.pack("<II", 2, 3), 1),
    lambda s: s.replace(struct.pack("<d", 30), struct.pack("<d", float("nan"))),
    lambda s: s.replace(string("caption"), string("code")),
    lambda s: s.replace(string("50"), string("inf")),
    lambda s: s.replace(struct.pack("<II", 96, 189), struct.pack("<II", 72, 189)),
    lambda s: s + bytes(artist.MAX_SIZE),
])
def test_damaged_or_unsupported_records_fail_closed(change):
    with pytest.raises(ValueError):
        artist.parse(change(example()))


@pytest.mark.parametrize("name,x,y", [("code", 200, 0), ("caption", -11, 1), ("a", 0, 0), ("code", 0, 100)])
def test_does_not_move_off_label(name, x, y):
    with pytest.raises(ValueError):
        artist.parse(example()).moved(name, x, y)


def test_pilot_window_saves_only_on_explicit_request(tmp_path, monkeypatch):
    path = tmp_path / "label.lafx"
    path.write_bytes(example())
    root = tk.Tk()
    try:
        editor = ui.ArtistEditor(root)
        editor.load(path)
        root.update()
        assert editor.item().name == "code"
        editor.move(11, 0)
        assert editor.label != editor.saved
        editor.revert()
        assert editor.label.data == example()
        editor.fields[0].delete(0, "end")
        editor.fields[0].insert(0, "8.1")
        editor.apply()
        assert editor.item().rect[0] == 31
        monkeypatch.setattr(ui.filedialog, "asksaveasfilename", lambda **kw: "")
        editor.save(True)
        assert editor.label != editor.saved
        dest = tmp_path / "test.lafx"
        monkeypatch.setattr(ui.filedialog, "asksaveasfilename", lambda **kw: str(dest))
        editor.save(True)
        assert editor.saved == artist.read_label(dest)
        assert path.read_bytes() == example()
        editor.save(False)
        assert "종류" in editor.status.get()
    finally:
        root.destroy()


def test_designer_opens_converted_copy_in_own_tab(tmp_path, monkeypatch):
    src = tmp_path / "test.lafx"
    src.write_bytes(example())
    dst = tmp_path / "converted.cllabel"
    active = tmp_path / "active.cllabel"
    active.write_text('{"version":1,"label":{"width_mm":50,"height_mm":30},"elements":[]}', encoding="utf8")
    app = designer.LabelDesignerApp(tmp_path, initial_template_path=active, register_file_association=False)
    try:
        app.update()
        previous = app.template_path
        monkeypatch.setattr(ui.filedialog, "asksaveasfilename", lambda **kw: str(dst))
        monkeypatch.setattr(ui.messagebox, "askyesno", lambda *args, **kw: True)
        monkeypatch.setattr(ui.messagebox, "askyesnocancel", lambda *args, **kw: True)

        def exercise(dialog):
            app.update()
            app._offer_start_dialog()
            assert app.grab_current() == dialog
            frame = next(w for w in dialog.winfo_children() if isinstance(w, ui.ArtistEditor))
            frame.load(src)
            frame.code.set("Code 128")
            frame.set_code(None)
            frame.save(False)

        monkeypatch.setattr(app, "wait_window", exercise)
        app.open_artist_editor()
        app.update()
        assert app.template_path == dst.resolve()
        assert [item["text"] for item in app.elements] == ["00123", "샘플"]
        assert app.data_source_path is None
        assert not app.elements[0]["review_confirmed"]
        assert len(app._document_tabs) == 2
        app._switch_document_tab(0)
        assert app.template_path == previous
        assert src.read_bytes() == example()
    finally:
        app.destroy()
