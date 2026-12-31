import pytest
import zxingcpp as zx
from PIL import Image

from barcode_label_automation.label_scan import scan_page


def symbol(fmt, value):
    return Image.fromarray(zx.write_barcode_to_image(zx.create_barcode(value, fmt), scale=2))


def test_stacked_identical_payloads_are_separate():
    image = Image.new("L", (400, 470), 255)
    bars = symbol(zx.BarcodeFormat.Code128, "00012345")
    for x, y in [(42, 20), (35, 170), (42, 320)]:
        image.paste(bars, (x, y))
    hits = scan_page(image)
    assert [h.bytes for h, _ in hits] == [b"00012345"] * 3
    assert all(a[1][3] <= b[1][1] for a, b in zip(hits, hits[1:]))


@pytest.mark.parametrize("fmt,value", [(zx.BarcodeFormat.ITF, "0022"),
                                        (zx.BarcodeFormat.MaxiCode, "TEST1234")])
def test_special_passes_are_independent_and_deduplicated(monkeypatch, fmt, value):
    image = symbol(fmt, value)
    assert [z.bytes for z, _ in scan_page(image)] == [value.encode()]
    reader = zx.read_barcodes
    monkeypatch.setattr(zx, "read_barcodes", lambda im, **kw: reader(im, **kw) if kw.get("formats") == fmt else [])
    assert [z.bytes for z, _ in scan_page(image)] == [value.encode()]


def test_no_data_or_excessive_area():
    assert scan_page(Image.new("L", (800, 600), 255)) == []
    with pytest.raises(ValueError):
        scan_page(Image.new("1", (4000, 3001)))


def test_dialog_uses_preview_and_leaves_state_alone(tmp_path):
    from barcode_label_automation import label_designer_app as ui
    app = ui.LabelDesignerApp(tmp_path, register_file_association=False)
    try:
        app.withdraw()
        original = repr(app.template)
        app.render_preview_image = lambda: symbol(zx.BarcodeFormat.Code128, "00012345")
        app.inspect_page_barcodes()
        dialog = next(w for w in app.winfo_children() if isinstance(w, ui.tk.Toplevel)
                      and w.title() == "바코드 자동 판독 검사")
        view = next(w for w in dialog.winfo_children() if isinstance(w, ui.tk.Text))
        assert "00012345" in view.get("1.0", "end")
        assert repr(app.template) == original
    finally:
        app.destroy()
