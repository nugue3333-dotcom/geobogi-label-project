"""Raster reconstruction only. No print queue, network, or device calls."""
import io
from pathlib import Path
import re
import struct

from PIL import Image
import pytest
import zxingcpp

from barcode_label_automation.config import load_config
from barcode_label_automation.label_designer_app import normalize_template
from barcode_label_automation.template_output import render_command


@pytest.mark.parametrize("dpi", [203, 300])
@pytest.mark.parametrize("brand", ["bixolon", "tsc"])
def test_thermal_transfer_code128_recovery(tmp_path, dpi, brand):
    path = tmp_path / "config.ini"
    path.write_text(
        f"[printer]\nbrand = {brand}\nmode = network\nip = 127.0.0.1\n"
        f"print_method = thermal_transfer\n[label]\nwidth_mm = 100\nheight_mm = 100\ndpi = {dpi}\n",
        encoding="utf-8",
    )
    values = ["000482910", "001204500089", "000123", "000456", "000789", "000012", "007008"]
    template = normalize_template(dict(version=1, label=dict(width_mm=100, height_mm=100),
        elements=[dict(type="barcode", id=f"BC{i}", text=value, barcode_type="code128",
                       x=32, y=9 + 12*i, width=57, height=7, barcode_options={"human_readable":False})
                  for i,value in enumerate(values)]))
    payload = render_command(template, {}, load_config(path), tmp_path, 1)
    side = round(100 * dpi / 25.4)
    canvas = Image.new("1", (side, side), 1)
    offset = 0
    if brand == "bixolon":
        assert b"STt\r\n" in payload and b"STd\r\n" not in payload
        pattern = re.compile(rb"BMP(\d+),(\d+)\r\n")
    else:
        assert b"SET RIBBON ON" in payload and b"SET RIBBON OFF" not in payload
        pattern = re.compile(rb"BITMAP (\d+),(\d+),(\d+),(\d+),0,")
    while match := pattern.search(payload, offset):
        x, y, *dims = map(int, match.groups())
        start = match.end()
        if brand == "bixolon":
            size, = struct.unpack_from("<I", payload, start+2)
            tile = Image.open(io.BytesIO(payload[start:start+size]),formats=["BMP"]).copy()
        else:
            width, height = dims
            size = width*height
            tile = Image.frombytes("1",(width*8,height),payload[start:start+size])
        canvas.paste(tile, (x,y))
        offset = start+size
    reads = sorted(zxingcpp.read_barcodes(canvas.convert("L")), key=lambda r:r.position.top_left.y)
    assert [r.bytes for r in reads] == [v.encode("ascii") for v in values]
    for i, read in enumerate(reads):
        assert read.symbology_identifier == "]C0"
        a,b = read.position.top_left, read.position.bottom_right
        assert abs((a.x+b.x)*12.7/dpi - 60.5) <= .6
        assert abs((a.y+b.y)*12.7/dpi - (12.5+i*12)) <= .6
