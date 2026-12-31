"""Synthetic regression fixtures. No customer data."""
import numpy as np
from PIL import Image
import pytest

from barcode_label_automation import (
    btw_recovery as br, btw_matrix as matrix, btw_pdf_grid as pdf,
    label_designer_app as ui,
)


def test_code128_evidence_keeps_zeroes():
    value = "0012345678123456"
    runs = next(br._patterns128(value, False))
    ink = np.repeat(np.arange(len(runs)) % 2 == 0, runs)
    hint = dict(barcode_type="code128", candidate=value)
    hit, error = br._linear(hint, ink, [])
    assert hit.bytes == value.encode() and error == 0
    assert br._linear(hint, ~ink, []) is None


def test_code39_does_not_trust_unrelated_field():
    runs = ui._code39_module_widths("ZZ12345", 3)
    ink = np.repeat(np.arange(len(runs)) % 2 == 0, runs)
    assert br._linear(dict(barcode_type="code39", shared=("ZY98765",)), ink, []) is None


def test_postnet_check_digit():
    table = ("11000", "00011", "00101", "00110", "01001", "01010", "01100", "10001", "10010", "10100")
    def draw(s):
        data = "1" + "".join(table[int(c)] for c in s) + "1"
        img = np.full((18, len(data)*4-2), 255, np.uint8)
        for k, c in enumerate(data):
            img[2 if c == '1' else 10:16, 4*k:4*k+2] = 0
        return br.postal(img, img.shape[1], 16)
    assert draw("0001234505")[0] == "000123450"
    assert draw("0001234501") is None


def test_pdf417_parity_enforces_observed_options():
    # Valid all-zero polynomial, ambiguous input and deliberately damaged data.
    sets = [[0] for _ in range(90)]
    sets[13] = [8, 0]
    assert np.all(pdf.complete(sets) == 0)
    sets[13] = [1, 2]
    assert pdf.complete(sets) is None
    assert pdf.complete([[0, 1]] * 100) is None


def test_micro_rejects_invalid_link_data():
    assert not matrix._linked_data([918, 900] + [0]*30)
    with pytest.raises(ValueError):
        matrix.linked_render({"words": [918, 900] + [0]*30}, "WRONG", 300, 90)
    with pytest.raises(ValueError):
        br.marker_render("A", 40, 60)


def test_no_auto_fill_on_blank_image():
    image = Image.new("L", (400, 200), 255)
    hint = dict(barcode_type="code128", rotation=0, anchor=0,
                x_mm=5, y_mm=5, candidate="0012345678")
    assert br.recover(image, [hint], [], dict(width_mm=100, height_mm=50), []) == []


def test_no_shared_sscc_without_independent_evidence():
    assert not br._sscc_reference(dict(shared_name=True, candidate="00", anchor=1),
                                  [], {}, [], Image.new("L", (400, 200)), 0, 0)


def test_empty_maxi_region_is_not_data():
    assert matrix._maxi(np.full((88, 90), 255, np.uint8)) is None
