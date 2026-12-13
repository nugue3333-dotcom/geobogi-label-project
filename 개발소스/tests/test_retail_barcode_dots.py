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
