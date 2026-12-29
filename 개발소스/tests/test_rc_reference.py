from pathlib import Path
import runpy
import struct
import zlib

import pytest
from barcode_label_automation import bartender_document as doc, bartender_preview as preview


def legacy(n=770):
    tests = runpy.run_path(str(Path(__file__).with_name("test_bartender_preview.py")))
    data = tests["alternate"](88634).replace(b"=Example;", b"=10.1;")
    length = bytes([n]) if n < 255 else b"\xff" + struct.pack("<H", n)
    prefix = b"\xff\xfe\xff"
    data = data.replace(prefix + bytes(5), prefix + length + b"X\0"*n + struct.pack("<I", 1), 1)
    return data[:-5] + zlib.compress(doc._tag("BarTender")+doc._tag("idbtlf")+doc._tag("BackgroundPicturePage"))


@pytest.mark.parametrize("n", [1, 254, 255, 770, 4096])
def test_only_reference(tmp_path, n):
    f = tmp_path / "old.btw"
    data = legacy(n)
    f.write_bytes(data)
    assert preview.has_alternate_preview(f)
    assert preview.read_bartender_preview(f).size == (260, 130)
    with pytest.raises(ValueError, match="10.1"):
        doc.read_document(f)
    assert f.read_bytes() == data


@pytest.mark.parametrize("data", [legacy(4097), legacy()[:-2], legacy()+b"!", legacy().replace(b"88634", b"88734")], ids=["limit","short","tail","version"])
def test_bad_preview(tmp_path, data):
    f = tmp_path / "bad.btw"
    f.write_bytes(data)
    assert not preview.has_alternate_preview(f)
