"""Compare the rendered module grid and independently decode odd/even frame widths."""
import pytest
import zxingcpp

from barcode_label_automation import label_designer_app as editor


@pytest.mark.parametrize("kind,code,bits", [
    ("ean13", "4006381333931", editor._ean13_bits),
    ("ean8", "96385074", editor._ean8_bits),
    ("upca", "036000291452", editor._upca_bits),
])
@pytest.mark.parametrize("scale", [1, 2, 3, 4])
@pytest.mark.parametrize("spare", [0, 1, 2, 3])
def test_each_retail_bar_keeps_its_exact_dot_grid(kind, code, bits, scale, spare):
    value_bits = bits(code)
    height = 60
    padding = 2
    width = (len(value_bits) + 20) * scale + 2 * padding + spare
    element = editor._element("barcode", code, 1, 1, 30, 10, barcode_type=kind)
    symbol = editor._render_1d_barcode_image(kind, code, width, height, element).convert("L")
    assert symbol.size == (width, height)
    line = "".join("1" if symbol.getpixel((x, 10)) == 0 else "0" for x in range(width))
    rendered = line.strip("0")
    assert rendered == "".join(bit * scale for bit in value_bits)
    left = len(line) - len(line.lstrip("0"))
    right = len(line) - len(line.rstrip("0"))
    assert abs(left - right) <= 1 and min(left, right) >= scale * 10
    hit, = zxingcpp.read_barcodes(symbol)
    if kind == "upca" and hit.format == zxingcpp.BarcodeFormat.EAN13:
        assert hit.text == "0" + code
    else:
        assert hit.text == code


@pytest.mark.parametrize("kind,code", [
    ("qr", "https://example.com/p?id=001"), ("code128", "00123456"),
    ("ean8", "96385074"), ("ean13", "4006381333931"), ("upca", "036000291452"),
])
def test_hidden_caption_needs_no_font_but_visible_caption_does(tmp_path, kind, code):
    from barcode_label_automation.template_output import renderer

    element = editor._element("qr" if kind == "qr" else "barcode", code, 3, 3, 52, 24,
                              barcode_type=kind, font_name="Missing-family-92842")
    element["barcode_options"] = {"human_readable": False, "quiet_zone": 10}
    render = editor._render_2d_barcode_image if kind == "qr" else editor._render_1d_barcode_image
    symbol = render(kind, code, 416, 192, element)
    hit, = zxingcpp.read_barcodes(symbol.convert("L"))
    expected = "0" + code if kind == "upca" and hit.format == zxingcpp.BarcodeFormat.EAN13 else code
    assert hit.text == expected
    draft = {"label": {"width_mm": 60, "height_mm": 30}, "elements": [element]}
    renderer(draft, tmp_path)._validate_output_row({}, row_number=1)
    element["barcode_options"]["human_readable"] = True
    with pytest.raises(ValueError, match="Missing-family-92842"):
        render(kind, code, 416, 192, element)
