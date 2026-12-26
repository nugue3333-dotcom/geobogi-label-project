"""Offline measures from generated symbols. No customer data or printer runtime."""
from __future__ import annotations

import copy

import cv2
import numpy as np
import pytest
import zxingcpp
from PIL import Image, ImageDraw

from barcode_label_automation.ai_vision import reconcile, rectify
from barcode_label_automation.barcode_engine import normalize_options


def symbol(text, fmt="Code128", **kwargs):
    bar = zxingcpp.create_barcode(text, getattr(zxingcpp.BarcodeFormat, fmt), **kwargs)
    return Image.fromarray(np.asarray(zxingcpp.write_barcode_to_image(bar, scale=4))).convert("RGB")


def claim(text="000194", key="code128", **box):
    return {"id": "test", "type": "barcode", "text": text, "barcode_type": key,
            "group_id": "serial", "ai_role": "serial_number", "review_confirmed": True,
            "x": 0, "y": 0, "width": 60, "height": 40, **box}


def test_disabled_and_missing_edge_keep_original():
    image = Image.new("RGB", (100, 80), "white")
    assert rectify(image, 50, 40, auto=False) == (image, [])
    unchanged, notes = rectify(image, 50, 40)
    assert unchanged is image and notes


@pytest.mark.parametrize("corners", [
    [(0, 0), (99, 0), (0, 79), (99, 79)],   # crossed
    [(0, 0), (0, 79), (99, 79), (99, 0)],   # reflected
    [(0, 0), (100, 0), (99, 79), (0, 79)],  # beyond right
    [(0, 0), (99, 0), (5, 5), (0, 79)],     # concave
    [(0, 0), (99, 0), (99, float("nan")), (0, 79)],
    [(0, 0), (99, 0), (99, 79)],
])
def test_bad_manual_quad_rejected(corners):
    with pytest.raises(ValueError):
        rectify(Image.new("RGB", (100, 80)), 50, 40, corners)


def test_automatic_requires_a_unique_plausible_border():
    image = Image.new("RGB", (1000, 700), "#303030")
    draw = ImageDraw.Draw(image)
    draw.polygon([(65, 55), (640, 76), (630, 615), (55, 635)], fill="white")
    corrected, notes = rectify(image, 100, 100)
    assert corrected.width == corrected.height and corrected.width < 630 and notes
    assert rectify(image, 100, 20)[0] is image  # wrong proportions
    draw.rectangle((715, 70, 955, 620), fill="white")
    assert rectify(image, 100, 100)[0] is image  # two candidates


def test_warped_photo_can_be_rectified_and_decoded():
    original = Image.new("RGB", (1000, 600), "white")
    code = symbol("000194")
    original.paste(code, (500 - code.width // 2, 300 - code.height // 2))
    corners = [(81, 16), (1050, 86), (1110, 736), (14, 720)]
    matrix = cv2.getPerspectiveTransform(np.float32([(0, 0), (999, 0), (999, 599), (0, 599)]),
                                         np.float32(corners))
    photo = Image.fromarray(cv2.warpPerspective(np.asarray(original), matrix, (1200, 790)))
    for quad in [corners, None]:
        corrected, _ = rectify(photo, 100, 60, quad)
        assert abs(corrected.width / corrected.height - 100 / 60) < .01
        items, _ = reconcile(corrected, [], 100, 60)
        assert len(items) == 1
        e = items[0]
        assert e["text"] == "000194"
        assert e["x"] + e["width"] / 2 == pytest.approx(50, abs=.5)
        assert e["y"] + e["height"] / 2 == pytest.approx(30, abs=.5)


@pytest.mark.parametrize("fmt,key,text", [
    ("Code128", "code128", "000 123"),
    ("Code39", "code39", "AB001"),
    ("EAN13", "ean13", "4006381333931"),
    ("DataMatrix", "datamatrix", "00XYZ"),
    ("QRCode", "qr", "ABC000431"),
])
def test_decodes_without_assuming_type_from_text(fmt, key, text):
    c = claim(text, key)
    before = copy.deepcopy(c)
    items, notes = reconcile(symbol(text, fmt), [c], 60, 40)
    assert c == before and not notes and len(items) == 1
    e = items[0]
    assert e["ai_code_status"] == "matched"
    assert not e["review_confirmed"] and e["review_source"] == "code_read"
    assert e["text"] == text and e["barcode_recognition"]["raw_hex"] == text.encode().hex()
    assert e["group_id"] == c["group_id"] and e["ai_role"] == c["ai_role"]
    assert e["width"] < 60 and e["x"] > 0
    assert e["barcode_options"]["quiet_zone"] == (0 if key in {"qr", "datamatrix"} else 10)
    normalize_options(key, e["barcode_options"])


def test_thirteen_digits_keep_real_symbology_and_record_claim():
    text = "4006381333931"
    items, notes = reconcile(symbol(text), [claim(text, "ean13")], 60, 40)
    e = items[0]
    assert e["ai_code_status"] == "corrected" and e["barcode_type"] == "code128"
    assert e["ai_claim"] == {"barcode_type": "ean13", "text": text}
    assert e["barcode_recognition"]["aim"] == "]C0"
    assert notes and text not in "".join(notes)


def test_matching_by_position_not_value_or_order():
    image = Image.new("RGB", (800, 700), "white")
    for y, txt in [(50, "000001"), (410, "000002")]:
        image.paste(symbol(txt), (100, y))
    rows = [claim("000001", y=40, x=10, height=23, width=40, id="bottom"),
            claim("000002", y=5, x=10, height=23, width=40, id="top")]
    found, _ = reconcile(image, rows, 80, 70)
    assert [(e["id"], e["text"]) for e in found] == [("bottom", "000002"), ("top", "000001")]
    assert all(e["ai_code_status"] == "corrected" for e in found)
    ambiguous, _ = reconcile(image, [claim(width=80, height=70)], 80, 70)
    assert ambiguous[0]["ai_code_status"] == "ambiguous"


def test_duplicate_claims_never_share_a_single_reading():
    found, _ = reconcile(symbol("000194"), [claim(), claim(id="double")], 60, 40)
    assert len(found) == 2
    assert all(e["ai_code_status"] == "ambiguous" and not e["review_confirmed"] for e in found)


def test_no_intersection_does_not_confirm_a_claim():
    image = Image.new("RGB", (800, 700), "white")
    image.paste(symbol("000194"), (100, 410))
    found, _ = reconcile(image, [claim(height=15)], 80, 70)
    assert [e["ai_code_status"] for e in found] == ["unread", "local_only"]
    assert all(not e["review_confirmed"] for e in found)


@pytest.mark.parametrize("fmt,key,aim", [
    ("Code128", "gs1_128", "]C1"),
    ("DataMatrix", "gs1_datamatrix", "]d2"),
    ("QRCode", "gs1_qr", "]Q3"),
])
def test_gs1_preserves_separator_raw_bytes_and_ais(fmt, key, aim):
    hri = "(01)09506000134376(10)A001(21)000019"
    items, _ = reconcile(symbol(hri, fmt, gs1=True), [], 60, 40)
    e = items[0]
    assert e["barcode_recognition"]["aim"] == aim
    assert bytes.fromhex(e["barcode_recognition"]["raw_hex"]) == b"010950600013437610A001\x1d21000019"
    assert e["text"] == hri and e["barcode_type"] == key
    assert e["gs1_elements"][-1]["value"] == "000019"
    normalize_options(key, e["barcode_options"])


def test_rotated_barcode():
    image = symbol("000194").transpose(Image.Transpose.ROTATE_90)
    items, _ = reconcile(image, [], 20, 40)
    assert items[0]["rotation"] == 270


@pytest.mark.parametrize("fmt,txt", [("EAN13", "4006381333931"), ("EAN8", "96385074")])
@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_guard_bars_are_measured_in_all_directions(fmt, txt, angle):
    bar = symbol(txt, fmt).rotate(angle, expand=True)
    page = Image.new("L", (bar.width + 40, bar.height + 40), 255)
    page.paste(bar, (20, 20))
    elements, _ = reconcile(page, [], page.width / 10, page.height / 10)
    ys, xs = np.nonzero(np.asarray(page) < 128)
    expected = (xs.min() / 10, ys.min() / 10, (np.ptp(xs) + 1) / 10, (np.ptp(ys) + 1) / 10)
    assert tuple(elements[0][k] for k in ("x", "y", "width", "height")) == pytest.approx(expected, abs=.1)


def test_no_artificial_guard_extension_into_blank_or_dark_band():
    bar = symbol("4006381333931", "EAN13")
    bar = bar.crop((0, 0, bar.width, bar.height - 20))
    page = Image.new("L", (bar.width, bar.height + 40), 255)
    page.paste(bar, (0, 0))
    ImageDraw.Draw(page).rectangle((0, bar.height, page.width, bar.height + 8), fill=0)
    items, _ = reconcile(page, [], page.width / 10, page.height / 10)
    assert items[0]["height"] == pytest.approx(bar.height / 10, abs=.1)


def test_placeholders_and_binary_data_not_accepted():
    for unsafe in ["{{item_code}}", b"\x00\x01\x02\xe8"]:
        image = symbol(unsafe, "QRCode")
        items, _ = reconcile(image, [claim("test", "qr")], 60, 40)
        assert items[0]["ai_code_status"] == "unsupported"
        with pytest.raises(ValueError):
            reconcile(image, [], 60, 40)


def test_upca_and_leading_zero_ean_are_not_auto_confirmed():
    image = symbol("012345678905", "UPCA")
    # Default ZXing can read the same pattern as an EAN-13 with a leading 0.
    decoded = zxingcpp.read_barcodes(image)[0]
    conflicting = "upca" if decoded.format.name == "EAN13" else "ean13"
    items, _ = reconcile(image, [claim("012345678905", conflicting)], 60, 40)
    assert items[0]["ai_code_status"] == "ambiguous"


def test_decoder_failure_never_reports_a_success(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("mock")
    monkeypatch.setattr(zxingcpp, "read_barcodes", fail)
    with pytest.raises(ValueError, match="해독"):
        reconcile(Image.new("RGB", (100, 100)), [claim()], 60, 40)
