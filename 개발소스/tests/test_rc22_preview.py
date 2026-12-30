"""Synthetic, read-only reference cases. No customer documents or values."""
from io import BytesIO
import struct
import zlib

from PIL import Image, ImageDraw
import pytest

from barcode_label_automation.bartender_document import _tag, read_document
from barcode_label_automation.bartender_preview import read_bartender_preview, has_alternate_preview
from barcode_label_automation.btw_snapshot import reference_available, editable_snapshot


def fixture(version=88411, compat="9.4", *, units=256, sample=True, padding=None, marker=1):
    line = f"Document: CompatibleVersion={compat}; ArchiveVersion={version}"
    if sample:
        line += "; Sample=Yes"
    data = b"\r\nBar Tender Format File\r\n" + line.encode() + b"\r\n\x1a"
    data += struct.pack("<6I", version, 2, 0, version, 100, 10002)
    data += b"\xff\xfe\xff" + (bytes([units]) if units < 255 else struct.pack("<BH", 255, units))
    data += b"A\0"*units + struct.pack("<I", marker)
    picture = Image.new("RGB", (256, 128), "white")
    ImageDraw.Draw(picture).rectangle((8, 12, 40, 60), fill="black")
    for image in (picture, Image.new("L", picture.size)):
        buf = BytesIO()
        image.save(buf, "PNG")
        data += struct.pack("<I", buf.tell()) + buf.getvalue()
    if padding is None:
        padding = bytes(4) if version == 88411 else b""
    body = _tag("BarTender") + _tag("idbtlf") + _tag("BackgroundPicturePage")
    return data + padding + b"\x00\x01" + zlib.compress(body)


@pytest.mark.parametrize("version,compat,units,marker", [
    (88411, "9.4", 0, 0), (88411, "9.4", 256, 1), (88624, "10.1", 271, 1),
    (88731, "11.0", 301, 1), (88732, "11.0", 122, 1),
    (88733, "11.0", 286, 0), (88734, "2016 R1", 249, 1),
])
def test_preview_only(tmp_path, version, compat, units, marker):
    path = tmp_path / "sample.BTW"
    raw = fixture(version, compat, units=units, sample=version < 88731, marker=marker)
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        read_document(path)
    with pytest.raises(ValueError):
        editable_snapshot(path)
    assert reference_available(path)
    image = read_bartender_preview(path)
    assert image.size == (256, 128) and image.getpixel((12, 20)) == (0, 0, 0)
    assert "sheet_cell_mm" not in image.info and path.read_bytes() == raw


@pytest.mark.parametrize("data", [
    fixture()[:-1], fixture()+b"!", fixture(units=4097), fixture(marker=2),
    fixture(padding=b""), fixture(padding=b"X"*4),
    fixture(88732, "11.0", sample=False)[:-4], fixture(88734, "2016 R1", sample=False)[:-8],
    fixture(113002, "2022 R1", sample=False), fixture(sample=False),
    fixture().replace(b"=88411", b"=88624"), fixture().replace(b"Sample=Yes", b"Sample=No"),
    fixture().replace(b"IDAT", b"IdXT", 1),
], ids=["cut", "trailing", "long", "marker", "missing-pad", "invalid-pad",
        "cut-11", "cut-2016", "named", "sample-missing", "version", "sample", "png"])
def test_reject_unknown_and_corrupt(tmp_path, data):
    f = tmp_path / "test.btw"
    f.write_bytes(data)
    assert not reference_available(f)
    assert not has_alternate_preview(f)
