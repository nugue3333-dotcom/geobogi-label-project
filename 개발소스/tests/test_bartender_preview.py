from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from barcode_label_automation.bartender_preview import read_bartender_preview
from barcode_label_automation import label_designer_app as designer


def png_record(image):
    out = BytesIO()
    image.save(out, "PNG")
    data = out.getvalue()
    return len(data).to_bytes(4, "little") + data


def records():
    prefix = bytearray(33)
    prefix[0] = 26
    prefix[5] = 2
    prefix[25:29] = b"\xff\xfe\xff\x00"
    return b"\r\nBar Tender Format File\r\n" + prefix


def example():
    picture = Image.new("RGB", (11, 13), "red")
    mask = Image.new("L", picture.size, "white")
    ImageDraw.Draw(mask).rectangle((1, 2, 9, 7), fill="black")
    mask.putpixel((1, 2), 255)
    return records() + png_record(picture) + png_record(mask)


def test_import_keeps_original_extracts_only_paper_and_sets_nonprinting_reference(tmp_path):
    source = tmp_path / "customer.BTW"
    source.write_bytes(example())
    app = designer.LabelDesignerApp.__new__(designer.LabelDesignerApp)
    app.base_dir = tmp_path
    app.template = {"label": {"width_mm": 50, "height_mm": 30}}
    reference, = app._editable_template_elements_from_source(source)
    assert reference["printable"] is False
    assert reference["source_image_size"] == [9, 6]
    with Image.open(tmp_path / reference["image_path"]) as image:
        assert image.getpixel((0, 0)) == (255, 255, 255)
        assert image.getpixel((3, 3)) == (255, 0, 0)
    assert source.read_bytes() == example()


@pytest.mark.parametrize("bad", [
    b"not a BTW", records() + b"\xff" * 4, example()[:-8],
    records() + png_record(Image.new("RGB", (4, 4))) + png_record(Image.new("L", (3, 4))),
    records() + png_record(Image.new("RGB", (4, 4))) + png_record(Image.new("L", (4, 4), 255)),
])
def test_bad_or_missing_preview_fails_cleanly(tmp_path, bad):
    path = tmp_path / "bad.btw"
    path.write_bytes(bad)
    with pytest.raises(ValueError, match="BarTender"):
        read_bartender_preview(path)
    assert path.read_bytes() == bad
