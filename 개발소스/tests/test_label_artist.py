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

def symbol_example(symbol_id=16, symbol_class=1, value="00123456"):
    """Two independently located codes with variable-length strings between them."""
    data = bytearray(example())
    prefix = record(7, "code", "00123", (10, 4, 100, 20), "SKU")
    start = data.index(prefix) + len(prefix)
    struct.pack_into("<I", data, start + 40, symbol_id)
    start += 93 + 3 * len(string()) + 28 + len(string("Arial"))
    data[start + 18] = symbol_class
    return bytes(data).replace(string("00123"), string(value))


@pytest.mark.parametrize("symbol_id,group,kind,value", [
    (16, 1, "code128", "00123456"), (7, 0, "code39", "ABC-123"),
    (24, 4, "code93", "00765"), (13, 7, "ean13", "4006381333931"),
    (12, 8, "ean8", "96385074"), (30, 5, "upca", "036000291452"),
])
def test_both_artist_markers_identify_symbol_without_reconnecting_database(tmp_path, symbol_id, group, kind, value):
    source = tmp_path / "제품.lafx"
    data = symbol_example(symbol_id, group, value).replace(string("Arial"), string("가변 글꼴 이름"))
    source.write_bytes(data)
    draft = designer._load_editor_document(source)
    bar, caption = draft["elements"]
    assert bar["source_symbol"] == bar["barcode_type"] == kind
    assert bar["text"] == value and caption["text"] == "샘플"
    assert bar["source_field_hint"] == "SKU" and not bar["field"]
    assert not bar["review_confirmed"] and not caption["review_confirmed"]
    assert source.read_bytes() == data
    assert "path.xlsx" not in str(draft)


@pytest.mark.parametrize("symbol_id,group,value", [
    (16, 0, "00123456"), (7, 1, "AB"), (17, 1, "AB"), (18, 1, "ABC"), (19, 1, "0012"),
    (89, 255, "0012345678901"), (13, 7, "400638133393"), (13, 7, "4006381333932"),
    (12, 8, "96385075"), (30, 5, "036000291453"), (7, 0, "abcd"), (16, 1, " 012"),
    (16, 1, "１２０"), (16, 1, ""), (16, 1, "A" * 80),
])
def test_uncertain_or_nonfitting_artist_barcode_remains_blocked(tmp_path, symbol_id, group, value):
    source = tmp_path / "수동확인.lafx"
    source.write_bytes(symbol_example(symbol_id, group, value))
    bar = designer._load_editor_document(source)["elements"][0]
    assert bar["barcode_type"] == "unconfirmed"
    assert not bar["review_confirmed"] and not bar["field"]


def test_verified_automatic_barcode_only_expands_into_unoccupied_space(tmp_path):
    source = tmp_path / "확장.lafx"
    data = symbol_example(value="WIDGET 00000015")
    source.write_bytes(data)
    draft = designer._load_editor_document(source)
    bar = draft["elements"][0]
    assert bar["barcode_type"] == "code128"
    assert 0 < bar["source_width_mm"] < bar["width"] <= 50
    assert bar["x"] >= 0 and bar["x"] + bar["width"] <= 50
    assert not bar["review_confirmed"]
    source.write_bytes(data.replace(tx("caption", "샘플", (10, 30, 100, 55)),
                                    tx("caption", "샘플", (101, 5, 145, 28))))
    pending = designer._load_editor_document(source)["elements"][0]
    assert pending["barcode_type"] == "unconfirmed" and pending["width"] == bar["source_width_mm"]


def flagged_example(index, *, locked=False, excluded=False, known=True):
    data = bytearray(symbol_example() if known else example())
    item = artist.parse(bytes(data)).items[index]
    pos = item.positions[0]
    data[pos-5] = int(locked)
    _, body = artist._string(data, pos+32)
    body = artist._skip_strings(data, body+44, 2)
    struct.pack_into("<I", data, body+16, int(excluded))
    return bytes(data)


@pytest.mark.parametrize("index", [0, 1])
def test_native_print_exclusion_preserved_in_editor_saved_preview_and_all_three_streams(tmp_path, index):
    from dataclasses import replace
    from copy import deepcopy
    import json
    from pathlib import Path
    from barcode_label_automation.config import load_config
    from barcode_label_automation.template_output import renderer, validate_rows

    path = tmp_path / "인쇄 제외.lafx"
    raw = flagged_example(index, excluded=True)
    path.write_bytes(raw)
    assert not artist.read_label(path).items[index].printable
    draft = designer._load_editor_document(path)
    assert draft["elements"][index]["printable"] is False
    draft["elements"][1-index]["review_confirmed"] = True
    saved = tmp_path / "사본.cllabel"
    saved.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    reopened = designer.load_template_file(saved)
    assert reopened["elements"][index]["printable"] is False
    assert validate_rows(reopened, [{}], tmp_path) == []
    expected = deepcopy(reopened)
    del expected["elements"][index]
    with_guide = renderer(reopened, tmp_path)
    without_guide = renderer(expected, tmp_path)
    assert with_guide.render_preview_image().tobytes() == without_guide.render_preview_image().tobytes()
    cfg = load_config(Path(__file__).resolve().parents[1] / "config.example.ini")
    for lang, brand in (("slcs", "bixolon"), ("tspl", "tsc"), ("zpl", "zebra")):
        config = replace(cfg, printer=replace(cfg.printer, brand=brand, language=lang),
                         label=replace(cfg.label, width_mm=50, height_mm=30, dpi=203))
        payload = with_guide.render_designer_print_command(config, {}, 1)
        assert payload and payload == without_guide.render_designer_print_command(config, {}, 1)
    assert path.read_bytes() == raw


@pytest.mark.parametrize("index", [0, 1])
def test_lock_never_silently_changes_original_geometry_or_accepts_unknown_flags(index):
    document = artist.parse(flagged_example(index, locked=True))
    item = document.items[index]
    assert item.locked and document.editable_copy()["elements"][index]["locked"]
    with pytest.raises(ValueError, match="잠긴"):
        document.moved(item.name, 1, 0)
    for malformed in [flagged_example(index, locked=2), flagged_example(index, excluded=2)]:
        with pytest.raises(ValueError):
            artist.parse(malformed)


def test_nonprinting_unknown_barcode_does_not_block_print_or_bypass_validation_after_enabling(tmp_path):
    src = tmp_path / "숨은 개체.lafx"
    raw = flagged_example(0, excluded=True, known=False)
    src.write_bytes(raw)
    app = designer.LabelDesignerApp(tmp_path, initial_template_path=src, register_file_association=False)
    try:
        app.update()
        bar, text = app.elements
        assert app._recognition_review_candidates() == [text]
        app.confirm_recognized_values({str(text["id"]): text["text"]})
        app.open_print_dialog()
        dialog = app.grab_current()
        assert dialog.title() == "인쇄"
        dialog.destroy()
        app._validate_output_row({}, row_number=1)
        app.selected_id, app.selected_ids = bar["id"], set()
        app.toggle_selected_output()
        assert bar.get("printable", True) and not bar["review_confirmed"]
        with pytest.raises(ValueError, match="종류 미확인"):
            app._validate_output_row({}, row_number=1)
        app.undo()
        assert app.elements[0]["printable"] is False
        app.redo()
        assert app.elements[0].get("printable", True)
        assert src.read_bytes() == raw
    finally:
        app.destroy()


def test_locked_artist_text_can_be_checked_but_not_altered_via_print_review(tmp_path):
    src = tmp_path / "잠금.lafx"
    src.write_bytes(flagged_example(1, locked=True))
    app = designer.LabelDesignerApp(tmp_path, initial_template_path=src, register_file_association=False)
    try:
        app.update()
        text = app.elements[1]
        app.selected_id, app.selected_ids = text["id"], set()
        app.toggle_selected_output()
        assert text.get("printable", True)
        with pytest.raises(ValueError, match="잠긴"):
            app.confirm_recognized_values({text["id"]: "수정"})
        assert text["text"] == "샘플" and not text["review_confirmed"]
        app.confirm_recognized_values({text["id"]: "샘플"})
        assert text["review_confirmed"]
    finally:
        app.destroy()


@pytest.mark.parametrize("dpi", [203, 300, 600])
@pytest.mark.parametrize("symbol,group,kind,value", [
    (16, 1, "code128", "00123456"), (7, 0, "code39", "ABC-123"),
    (24, 4, "code93", "00765"), (13, 7, "ean13", "4006381333931"),
    (12, 8, "ean8", "96385074"), (30, 5, "upca", "036000291452"),
])
def test_artist_printed_symbol_decodes_from_each_protocol(tmp_path, dpi, symbol, group, kind, value):
    """Read the actual bitmap sent to each printer, preserving the source value."""
    from dataclasses import replace
    from pathlib import Path
    import zxingcpp
    from barcode_label_automation.config import load_config
    from barcode_label_automation.template_output import renderer
    from scripts.check_direct_barcodes import extract

    path = tmp_path / "상품.lafx"
    original = symbol_example(symbol, group, value)
    path.write_bytes(original)
    draft = designer._load_editor_document(path)
    for item in draft["elements"]:
        item["review_confirmed"] = True
    target = tmp_path / "고객용.cllabel"
    designer._atomic_write_json(target, draft)
    saved = designer.load_template_file(target)
    bar = saved["elements"][0]
    assert bar["text"] == value and bar["barcode_type"] == kind
    output = renderer(saved, tmp_path)
    output._validate_output_row({}, row_number=1)
    config = load_config(Path(__file__).resolve().parents[1] / "config.example.ini")
    frames = []
    for lang, brand in (("slcs", "bixolon"), ("tspl", "tsc"), ("zpl", "zebra")):
        cfg = replace(config, printer=replace(config.printer, brand=brand, language=lang),
                      label=replace(config.label, width_mm=50, height_mm=30, dpi=dpi))
        frame = extract(lang, output.render_designer_print_command(cfg, {}, 1))
        width = designer.mm_to_dots(bar["width"], dpi)
        assert width <= frame.width < width + 8
        frame = frame.crop((0, 0, width, frame.height)).convert("L")
        frames.append(frame.tobytes())
        hit, = zxingcpp.read_barcodes(frame)
        # An UPC-A can be reported as its EAN-13 representation. Only accept
        # that one specifically tagged representation, never trim leading zeros.
        if kind == "upca" and hit.format == zxingcpp.BarcodeFormat.EAN13:
            assert hit.text == "0" + value
        else:
            expected = {"code128": "Code128", "code39": "Code39", "code93": "Code93",
                        "ean13": "EAN13", "ean8": "EAN8", "upca": "UPCA"}
            assert hit.format == getattr(zxingcpp.BarcodeFormat, expected[kind])
            assert hit.text == value
    assert len(set(frames)) == 1
    assert path.read_bytes() == original
