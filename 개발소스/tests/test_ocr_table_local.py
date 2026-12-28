"""No printer, customer fixture or external model required."""
import pytest
from PIL import Image, ImageDraw

from barcode_label_automation import label_designer_app as host
from barcode_label_automation import glyph, multilingual, ocr_rules, ocr_table


@pytest.fixture
def pixels():
    image = Image.new("RGB", (601, 241), "white")
    draw = ImageDraw.Draw(image)
    for x in range(0, 601, 200):
        draw.line((x, 0, x, 240), fill="black")
    for y in range(0, 241, 60):
        draw.line((0, y, 600, y), fill="black")
    for y in range(10, 240, 60):
        for x in range(20, 600, 200):
            draw.rectangle((x, y, x + 20, y + 20), fill="black")
    return image


def test_preserve_cell_source_and_leading_zero(pixels, monkeypatch):
    monkeypatch.setattr(ocr_table, "read_cell", lambda *_: "00189")
    monkeypatch.setattr(glyph, "decode", lambda *_: "00188")
    from barcode_label_automation import table_retry
    monkeypatch.setattr(table_retry, "retry", lambda *_: "00180")
    with multilingual.session(pixels, None, "eng"):
        items = ocr_table.try_table(pixels, {"width_mm":100, "height_mm":40}, None)
    cells = [e for e in items if "_retry" in e]
    assert len(cells) == 12 and len(items) == 21
    for cell in cells:
        assert cell["text"] == "00189" and not cell["review_confirmed"]
        assert cell["_retry"][2:4] == ("00180", "00188")
        assert cell["ocr_language"] == "eng"
        assert cell["review_source"] == "ocr_estimate"
    assert cells[0]["ocr_source_region"] == [2/601, 2/241, 199/601, 59/241]


def test_resolve_language_per_cell(pixels, monkeypatch):
    monkeypatch.setattr(multilingual, "detect", lambda *_: "eng")
    monkeypatch.setattr(multilingual, "select_region", lambda *_: "jpn")
    monkeypatch.setattr(ocr_table, "read_cell", lambda *_: "製品")
    with multilingual.session(pixels, None, "auto"):
        items = ocr_table.try_table(pixels, {"width_mm":100, "height_mm":40}, None)
        assert host._OCR_LANGUAGE.get() == "eng"
    cells = [e for e in items if "_retry" in e]
    assert len(cells) == 12
    assert all(e["ocr_language"] == "jpn" and e["text"] == "製品" for e in cells)


def test_grid_limits_and_rules(pixels):
    with pytest.raises(ValueError, match="한도"):
        ocr_table.try_table(pixels, {}, None, max_elements=20)
    with pytest.raises(ValueError, match="열"):
        ocr_table.try_table(pixels, {}, None, rule=ocr_rules.parse("4/5/0"))
    rule = ocr_rules.parse("2/5/0")
    assert ocr_rules.mismatches(rule, "r1c2", "12345")
    assert not ocr_rules.mismatches(rule, "r1c2", "02345")
    assert ocr_table.try_table(Image.new("L", (40, 40)), {}, None) is None
