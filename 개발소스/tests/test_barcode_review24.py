"""Barcode edits have to survive display, storage, and the final render path."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from PIL import Image

from barcode_label_automation import label_designer_app as ui


GTIN = "(01)09506000134376"


def _app(*items):
    app = ui.LabelDesignerApp.__new__(ui.LabelDesignerApp)
    app.elements = list(items)
    app.redraw = app.load_selected_properties = lambda: None
    return app


def _code(value, kind="code128"):
    item = ui._element("barcode", value, 4, 4, 60, 12, barcode_type=kind)
    item.update(review_source="code_read", review_confirmed=False)
    return item


def _gs1():
    item = _code(GTIN + "(21)000123", "gs1_128")
    item["gs1_elements"] = [dict(ai=e.ai, value=e.value, source_field="") for e in ui.parse_gs1(item["text"])]
    return item


@pytest.mark.parametrize("value", [" 00009 ", "00123\x1d", "\x1e00002\x1e", "[)>\x1e06\x1d1P00007\x1e\x04"])
def test_fixed_payload_survives_review_and_reopen(value):
    item = _code(value)
    app = _app(item)
    assert app.confirm_recognized_values({item["id"]: value}) == 1
    reopened = ui.normalize_template({"label": {}, "elements": app.elements})["elements"][0]
    assert reopened["review_confirmed"] and ui.ocr_layout.confirmed(reopened)
    assert ui._designer_code_value(reopened, {}) == value


@pytest.mark.parametrize("kind", ["gs1_128", "gs1_datamatrix", "gs1_qr"])
def test_gs1_review_updates_render_payload(kind):
    item = _gs1()
    item["barcode_type"] = kind
    app = _app(item)
    value = GTIN + "(10)00012(21)000700"
    app.confirm_recognized_values({item["id"]: value})
    reopened = ui.normalize_template({"label": {}, "elements": app.elements})["elements"][0]
    assert reopened["text"] == ui._designer_code_value(reopened, {}) == value
    assert [part["value"] for part in reopened["gs1_elements"]][1:] == ["00012", "000700"]


def test_initial_parse_failure_can_be_corrected_from_scanner():
    item = _code("(01)short", "gs1_128")
    item["recognition_error"] = "invalid AI"
    app = _app(item)
    app.confirm_recognized_values({item["id"]: "]C10109506000134376100012\x1d210003"})
    assert "recognition_error" not in item
    assert item["text"] == ui._designer_code_value(item, {}) == GTIN + "(10)0012(21)0003"


@pytest.mark.parametrize("bad", ["(01)123", GTIN + "(21)", "(01)09506000134375", "001\x00", "{{qty}}"])
def test_invalid_gs1_keeps_batch_unchanged(bad):
    first, second = _gs1(), _gs1()
    app = _app(first, second)
    original = deepcopy(app.elements)
    with pytest.raises(ValueError):
        app.confirm_recognized_values({first["id"]: GTIN + "(21)000008", second["id"]: bad})
    assert app.elements == original


def test_stale_gs1_cannot_be_confirmed_as_displayed():
    item = _gs1()
    item["text"] = GTIN + "(21)WRONG"
    with pytest.raises(ValueError, match="표시 값"):
        _app(item).confirm_recognized_values({item["id"]: item["text"]})
    assert not item["review_confirmed"]


def test_linked_gs1_must_not_be_flattened():
    item = _gs1()
    item["gs1_elements"][1].update(source_field="serial")
    app = _app(item)
    before = deepcopy(app.elements)
    with pytest.raises(ValueError, match="개체 속성"):
        app.confirm_recognized_values({item["id"]: GTIN + "(21)999"})
    assert app.elements == before
    assert ui._designer_code_value(item, {"serial": "0001234"}) == GTIN + "(21)0001234"


def test_image_import_preserves_iso15434_separators(monkeypatch):
    raw = b"[)>\x1e06\x1d1P00007\x1e\x04"
    decoded = SimpleNamespace(text="[)><RS>06<GS>1P00007<RS><EOT>", format="PDF417",
                              bytes=raw, symbology_identifier="]L2")
    monkeypatch.setattr(ui.zxingcpp, "read_barcodes", lambda im: [decoded])
    monkeypatch.setattr(ui, "_zxing_position_box", lambda item, size: (10, 20, 100, 60))
    items, _ = ui._decoded_barcode_elements_from_image(Image.new("L", (128, 80)), {})
    assert ui._designer_code_value(items[0], {}).encode("ascii") == raw
