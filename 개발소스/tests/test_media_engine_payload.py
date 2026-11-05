"""Decode the actual RAW bitmap bytes, rather than asserting command strings only."""
import io
import re
from dataclasses import replace

import pytest
import zxingcpp
from PIL import Image, ImageChops

from barcode_label_automation.excel_reader import LabelRow
from barcode_label_automation.templates import default_barcode_config, render_label, render_auto_page, mm_to_dots
from barcode_label_automation.media_geometry import transform_page


def decode_page(command, language, width, height):
    if language == 'tspl':
        match = re.search(rb'BITMAP 0,0,(\d+),(\d+),0,', command)
        stride, rows = map(int, match.groups())
        payload = command[match.end():match.end()+stride*rows]
        image = Image.frombytes('1', (stride*8, rows), payload)
    elif language == 'slcs':
        start = command.index(b'BMP0,0\r\n') + len(b'BMP0,0\r\n')
        image = Image.open(io.BytesIO(command[start:])).copy()
    else:
        match = re.search(rb'\^GFA,(\d+),(\d+),(\d+),([0-9A-F]+)\^FS', command)
        total, actual, stride = map(int, match.groups()[:3])
        data = bytes.fromhex(match.group(4).decode())
        assert total == actual == len(data)
        image = Image.frombytes('1', (stride*8, height), bytes(v ^ 255 for v in data))
    if image.width > width:
        padding = image.crop((width, 0, image.width, height)).convert('L')
        assert padding.getextrema() == (255, 255), 'Byte padding must never print black'
    return image.crop((0, 0, width, height)).convert('RGB')


@pytest.mark.parametrize('language', ['tspl', 'slcs', 'zpl'])
@pytest.mark.parametrize('dpi', [203, 300, 600])
@pytest.mark.parametrize('orientation', ['normal', 'landscape', 'rotate_180', 'landscape_180'])
@pytest.mark.parametrize('kind', ['code128', 'qr'])
def test_auto_label_raw_payload_matches_preview_and_decodes(language, dpi, orientation, kind):
    row = LabelRow('001', 'TEST', '001234567890', 'LOT01', 1, 137)
    barcode = replace(default_barcode_config(), barcode_type=kind)
    width, height = 60.25, 50.75
    dx, dy = .25, .25  # force the shared physical transform also for 0/180
    command = render_label(language, row, width, height, dpi, barcode_config=barcode,
                           print_orientation=orientation, offset_x_mm=dx, offset_y_mm=dy)
    physical = mm_to_dots(width, dpi), mm_to_dots(height, dpi)
    actual = decode_page(command, language, *physical)
    logical = render_auto_page(row, width, height, dpi, barcode, orientation, language)
    expected = transform_page(logical, physical, orientation, mm_to_dots(dx, dpi), mm_to_dots(dy, dpi))
    expected = expected.convert('1', dither=Image.Dither.NONE).convert('RGB')
    assert ImageChops.difference(actual, expected).getbbox() is None
    assert any(item.text == row.barcode for item in zxingcpp.read_barcodes(actual))
    marker = {'tspl': b'PRINT 1,137', 'slcs': b'P137', 'zpl': b'^PQ137'}[language]
    assert marker in command
