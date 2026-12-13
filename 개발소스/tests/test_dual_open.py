"""Direct-open regression cases built entirely from artificial records."""
from io import BytesIO
from pathlib import Path
import runpy
import struct
from tkinter import ttk
import zlib

from PIL import Image
import pytest

from barcode_label_automation import label_designer_app as designer
from barcode_label_automation import bartender_named as named
from barcode_label_automation.barcode_catalog import BARCODE_TYPES, SAMPLE_VALUES, sample_options
from barcode_label_automation.barcode_engine import render_barcode
from barcode_label_automation.foreign_barcode import resolved_symbol


def artist_example():
    return runpy.run_path(str(Path(__file__).with_name("test_label_artist.py")))["example"]()


def named_example(value="001234", cls=b"BcC128Data"):
    """A single named source and one barcode, including a separately encoded preview."""
    tag, definition = named._tag, named._definition
    page = struct.pack("<11i", 4000, 2000, 0, 0, 0, 0, 0, 4000, 2000, 1, 1)
    data = (tag("BarTender") + tag("idbtlf") + page + bytes(47) + tag("BackgroundPicturePage")
            + tag("item") + b"\x03\x80" + tag("item") + tag("(???) ???-????") + tag("")
            + b"\xff" * 4 + tag(value) + bytes(4) + named._SINGLE + b"\x01\0"
            + definition(cls) + struct.pack("<5i", 2000, 500, 0, 0, 0) + tag(named._FIELD)
            + bytes(41) + tag("Code") + bytes(16) + b"\0\xff\xff\0" + tag("sample")
            + bytes(4) + b"\x01\0\0\0" + tag("item") + b"\0\0\xff\xff\xff\xff"
            + definition(b"BackgroundData"))
    prefix = (b"\r\nBar Tender Format File\r\nDocument: CompatibleVersion=2022 R1; ArchiveVersion=113002\r\n\x1a"
              + struct.pack("<6I", 113002, 2, 0, 113002, 100, 10002) + tag("") + bytes(4))
    image = Image.new("RGB", (800, 400), "white")
    bars = render_barcode("code128", "001234").resize((348, 96), Image.Resampling.NEAREST)
    image.paste(bars, (226, 100))
    for part in (image, Image.new("L", image.size)):
        image_bytes = BytesIO()
        part.save(image_bytes, "PNG")
        png = image_bytes.getvalue()
        prefix += struct.pack("<I", len(png)) + png
    return prefix + b"\0\1" + zlib.compress(data)


def widgets(w):
    for item in w.winfo_children():
        yield item
        yield from widgets(item)


def button(w, label):
    return next(control for control in widgets(w) if isinstance(control, (ttk.Button, ttk.Checkbutton))
                and control.cget("text") == label)


def test_named_value_and_preview_must_agree(tmp_path):
    path = tmp_path / "named.BTW"
    path.write_bytes(named_example())
    doc = designer._load_editor_document(path)
    e, = doc["elements"]
    assert e["text"] == "001234" and e["barcode_type"] == "code128"
    assert not e["review_confirmed"] and e["field"] == ""
    path.write_bytes(named_example(value="001235"))
    with pytest.raises(ValueError, match="btw"):
        designer._load_editor_document(path)
    path.write_bytes(named_example(cls=b"BcCustomData"))
    assert designer._load_editor_document(path)["elements"][0]["barcode_type"] == "unconfirmed"


def test_artist_requires_explicit_symbol_before_print_or_save_copy(tmp_path, monkeypatch):
    path = tmp_path / "도안.LAFX"
    original = artist_example()
    path.write_bytes(original)
    with pytest.raises(ValueError, match="확인"):
        designer._resolve_initial_document(path, tmp_path, print_requested=True)
    app = designer.LabelDesignerApp(tmp_path, initial_template_path=path, register_file_association=False)
    try:
        app.update()
        e = app.elements[0]
        assert e["source_field_hint"] == "SKU" and not e["field"] and app.data_source_path is None
        assert e["barcode_type"] == "unconfirmed"
        with pytest.raises(ValueError):
            app.confirm_recognized_values({"code": "00123"})
        with pytest.raises(ValueError, match="미확인"):
            app._validate_output_row({}, row_number=1)
        app.open_element_editor(e)
        w = app.grab_current()
        assert next(x for x in widgets(w) if isinstance(x, ttk.Combobox)).get() == ""
        button(w, "확인").invoke()
        assert app.grab_current() == w
        button(w, "취소").invoke()
        assert app.elements[0] == designer._load_editor_document(path)["elements"][0]
        app.open_print_dialog()
        w = app.grab_current()
        box = next(x for x in widgets(w) if isinstance(x, ttk.Combobox))
        assert tuple(box.cget("values")) == tuple(BARCODE_TYPES.values())
        box.set(BARCODE_TYPES["code128"])
        button(w, "표시된 값을 고정값으로 사용합니다.").invoke()
        button(w, "확인").invoke()
        assert e["text"] == "00123" and e["barcode_type"] == "code128" and not e["review_confirmed"]
        review = app.grab_current()
        assert review.title() == "Label Artist-II · 인쇄 전 확인"
        button(review, "전체 확인 후 인쇄 설정").invoke()
        printing = app.grab_current()
        assert printing.title() == "인쇄"
        button(printing, "취소").invoke()
        assert not list(tmp_path.rglob("*.cllabel"))
        dest = tmp_path / "copy.cllabel"
        monkeypatch.setattr(designer.filedialog, "asksaveasfilename", lambda **kw: str(dest))
        assert app.save_template()
        saved = designer.load_template_file(dest)["elements"][0]
        assert (saved["text"], saved["barcode_type"]) == ("00123", "code128")
        assert path.read_bytes() == original
    finally:
        app.destroy()


@pytest.mark.parametrize("kind", BARCODE_TYPES)
def test_resolve_and_normalize_all_symbols(kind):
    pending = dict(id="item", type="barcode", text="unchanged", barcode_type="unconfirmed",
                   x=2, y=2, width=92, height=50, field="", review_source="lafx")
    item = resolved_symbol(pending, kind, SAMPLE_VALUES[kind], **sample_options(kind))
    normalized = designer.normalize_template(dict(version=1, label=dict(width_mm=100, height_mm=60),
                                                   elements=[item]))["elements"][0]
    assert normalized["barcode_type"] == kind and not normalized["review_confirmed"]
    assert (normalized["type"] == "qr") == (kind == "qr")
    assert designer._designer_code_value(normalized, {}) == SAMPLE_VALUES[kind]
    assert pending["barcode_type"] == "unconfirmed"
    for key, value in sample_options(kind).items():
        assert normalized["barcode_options"][key] == value


def test_stale_confirmation_cannot_choose_default():
    with pytest.raises(ValueError, match="미확인"):
        designer._designer_code_value(dict(barcode_type="unconfirmed", review_confirmed=True, text="001"), {})
    for key, value in (("ean13", "001"), ("unknown", "123"), ("qr", "{{sku}}")):
        with pytest.raises(ValueError):
            resolved_symbol({}, key, value)


def test_fit_long_value_requires_clear_space_and_respects_dpi():
    from barcode_label_automation.foreign_barcode import fit_imported_symbol
    label = dict(width_mm=50, height_mm=30)
    original = dict(x=12.5, y=1.8, width=25, height=6)
    value = "ABCDE-TEST ABCD"
    item = resolved_symbol(original, "code128", value)
    fitted = fit_imported_symbol(item, label, [], 203)
    assert fitted["width"] > item["width"] and fitted["text"] == value
    assert fitted["x"] + fitted["width"]/2 == pytest.approx(25)
    assert fit_imported_symbol(item, label, [], 300) == item
    with pytest.raises(ValueError, match="공간"):
        fit_imported_symbol(item, label, [dict(x=8, y=2, width=4, height=2)], 203)
    with pytest.raises(ValueError, match="공간"):
        fit_imported_symbol(item, dict(label, width_mm=20), [], 203)
    assert item["width"] == 25


def test_named_barcode_properties_keep_non_qr_type(tmp_path):
    src = tmp_path / "test.btw"
    original = named_example()
    src.write_bytes(original)
    app = designer.LabelDesignerApp(tmp_path, initial_template_path=src, register_file_association=False)
    try:
        e, = app.elements
        app.open_element_editor(e)
        w = app.grab_current()
        next(x for x in widgets(w) if isinstance(x, ttk.Combobox)
             and x.get() == BARCODE_TYPES["code128"]).set(BARCODE_TYPES["datamatrix"])
        entry = next(x for x in widgets(w) if isinstance(x, ttk.Entry) and x.get() == "001234")
        entry.delete(0, "end")
        entry.insert(0, "000007")
        button(w, "확인").invoke()
        assert e["type"] == "barcode" and e["barcode_type"] == "datamatrix"
        assert e["text"] == "000007" and not e["review_confirmed"]
        app.confirm_recognized_values({str(e["id"]): e["text"]})
        app._validate_output_row({}, row_number=1)
        assert src.read_bytes() == original
    finally:
        app.destroy()


def test_barcode_temp_folder_is_not_child_cwd(tmp_path, monkeypatch):
    import subprocess
    import tempfile
    from barcode_label_automation import barcode_engine as engine

    root = tmp_path / "한글 경로"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    original = subprocess.run
    observed = []

    def checked(command, **kwargs):
        assert not kwargs.get("capture_output")
        assert kwargs["stdout"] == subprocess.DEVNULL
        assert kwargs["stderr"].fileno() >= 0
        cwd = Path(kwargs["cwd"])
        assert cwd == root
        args = [arg.partition("=")[2] for arg in command if arg.startswith(("--input=", "--output="))]
        assert len(args) == 2 and all(arg.isascii() and not Path(arg).is_absolute() for arg in args)
        src, out = [cwd / arg for arg in args]
        assert src.parent == out.parent and src.parent.parent == root
        assert src.read_bytes() == b"000007654312"
        assert "000007654312" not in " ".join(command)
        observed.append(src.parent)
        return original(command, **kwargs)

    monkeypatch.setattr(engine.subprocess, "run", checked)
    assert render_barcode("code128", "000007654312").getextrema() == (0, 255)
    assert observed and all(not folder.exists() for folder in observed)


def test_encoder_diagnostics_propagate_without_tk_reader_threads(tmp_path, monkeypatch):
    import subprocess
    import tempfile
    from barcode_label_automation import barcode_engine as engine
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    value = "EXAMPLE-PRIVATE-00123"

    def error(command, **kwargs):
        assert kwargs["timeout"] == 10 and kwargs["stdout"] == subprocess.DEVNULL
        kwargs["stderr"].write(f"Invalid check digit for {value}".encode("utf8"))
        return subprocess.CompletedProcess(command, 7)

    monkeypatch.setattr(engine.subprocess, "run", error)
    with pytest.raises(engine.BarcodeEncodingError, match="체크디지트") as caught:
        engine.render_barcode("code128", value)
    assert value not in str(caught.value)
    assert "Invalid check digit" in str(caught.value)
    assert not list(tmp_path.iterdir())


def test_verified_artist_can_edit_in_normal_dialog_but_not_skip_print_review(tmp_path, monkeypatch):
    path = tmp_path / "코드 128.LAFX"
    sample = runpy.run_path(str(Path(__file__).with_name("test_label_artist.py")))["symbol_example"]
    original = sample(value="WIDGET 00000015")
    path.write_bytes(original)
    with pytest.raises(ValueError, match="확인"):
        designer._resolve_initial_document(path, tmp_path, print_requested=True)
    app = designer.LabelDesignerApp(tmp_path, initial_template_path=path, register_file_association=False)
    try:
        app.update()
        e = app.elements[0]
        assert e["barcode_type"] == e["source_symbol"] == "code128"
        assert not e["review_confirmed"] and not e["field"] and not app.data_source_path
        app.open_element_editor(e)
        dialog = app.grab_current()
        assert dialog.title() == "바코드 속성"
        button(dialog, "취소").invoke()
        app.open_print_dialog()
        review = app.grab_current()
        app.update()
        assert review.title() == "Label Artist-II · 인쇄 전 확인"
        notices = " ".join(str(w.cget("text")) for w in widgets(review) if isinstance(w, ttk.Label))
        assert "원본 규격" in notices and "바코드 여백 포함 폭" in notices and "SKU 미연결" in notices
        button(review, "닫기").invoke()
        assert not e["review_confirmed"] and app.grab_current() is None
        dest = tmp_path / "편집본.cllabel"
        monkeypatch.setattr(designer.filedialog, "asksaveasfilename", lambda **kw: str(dest))
        assert app.save_template_as()
        saved = designer._load_editor_document(dest)["elements"][0]
        for key in ("text", "source_symbol", "source_width_mm", "source_field_hint", "review_confirmed"):
            assert e[key] == saved[key]
        assert path.read_bytes() == original
    finally:
        app.destroy()
