"""Regression tests for recovering bars and preserving encoded data."""
from types import SimpleNamespace

import numpy as np
from PIL import Image
import zxingcpp as zx

from barcode_label_automation import btw_codes as bc, btw_edit, label_designer_app as ui

LABEL = dict(width_mm=100, height_mm=50)


def test_code128_fractional_grid():
    symbol = zx.create_barcode("0012345", zx.BarcodeFormat.Code128)
    row = np.asarray(zx.write_barcode_to_image(symbol, add_quiet_zones=False))[0] < 128
    edges = np.flatnonzero(np.diff(np.pad(row, 1)))
    runs = np.diff(np.rint(edges * 1.84).astype(int))
    assert {s.bytes for s in bc._code128(runs)} == {b"0012345"}
    runs[-7:] = 1
    assert not list(bc._code128(runs))


def test_code39_rejects_uncertain_width():
    runs = np.array(ui._code39_module_widths("001234", 3))
    assert [s.bytes for s in bc._code39(runs)] == [b"001234"]
    runs[10:19] = 2
    assert not list(bc._code39(runs))


def test_no_symbols_in_blank():
    assert not list(bc.read_symbols(Image.new("L", (600, 400), 255)))


def test_control_characters_survive_import(monkeypatch):
    raw = b"[)>\x1e06\x1dP000072\x1e\x04"
    hit = SimpleNamespace(format="PDF417", symbology_identifier="]L2",
                          bytes=raw, text="[)><RS>06<GS>P000072<RS><EOT>", content_type="ISO15434")
    monkeypatch.setattr(bc, "read_symbols", lambda im: [(hit, (1, 1, 70, 40), 0, "direct")])
    (el, _), = btw_edit._symbols(Image.new("L", (200, 100)), LABEL)
    assert el["text"].encode("ascii") == raw
    assert el["barcode_recognition"]["raw_hex"] == raw.hex()
    assert not el["review_confirmed"]


def test_unread_code_never_uses_cache():
    hint = dict(x_mm=99, y_mm=49, anchor=0, rotation=0, barcode_type="code128", candidate="00120")
    el, = bc.missing_symbols([hint], [], LABEL)
    assert not el["text"] and el["barcode_type"] == "unconfirmed"
    assert el["barcode_recognition"] == dict(method="unread", family="code128")
    assert not el["review_confirmed"]
    assert el["x"] + el["width"] <= LABEL["width_mm"]
    assert el["y"] + el["height"] <= LABEL["height_mm"]
