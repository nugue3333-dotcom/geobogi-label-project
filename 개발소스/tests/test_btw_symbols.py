"""Only synthetic archive fragments. No production labels or external data."""
import struct

import pytest

from barcode_label_automation import btw_symbols as symbols
from barcode_label_automation.bartender_document import EMPTY, _definition, _tag
from barcode_label_automation.btw_fields import _94


def record(kind=b'BcC128Data', *, x=200, y=400, horizontal=0, vertical=0,
           rotation=0, anchor=0, legacy=False, name="Barcode 1", note=""):
    start = struct.pack("<5i", x, y, horizontal, vertical, rotation)
    start += _tag("DataSource")
    suffix = bytearray(28 if legacy else 36)
    suffix[5 if legacy else 14] = anchor
    start += _tag(note) + bytes(suffix) + _tag(name)
    if not legacy:
        start += bytes(16)
    return (_definition(kind) if kind else b'\x10\x80') + start + b'\xff\xff' + bytes(512)


def body(*entries, legacy=False):
    return ((symbols._ROOT94 if legacy else symbols.ROOT)
            + struct.pack("<H", len(entries)) + b''.join(entries))


def test_absolute_anchor_and_rotation():
    data = body(record(x=100, y=-100, horizontal=2, vertical=1, rotation=1, anchor=5))
    row, = symbols._records(88634, data, (100, 50))
    assert row == dict(barcode_type="code128", x_mm=97.46, y_mm=22.46,
                       rotation=270, anchor=5, text="", candidate="")


def test_nonprinting_prototype_and_cached_suggestion():
    prototype = record(b'BcC39FullAsciiData', legacy=True)
    value = _94 + bytes(16) + b'\xff'*4 + _tag("000123") + b'\x01' + EMPTY
    item = record(None, name="Bar Code 1", legacy=True) + value
    data = prototype + body(item, legacy=True)
    row, = symbols._records(88411, data, (100, 50))
    assert row["barcode_type"] == "code39extended"
    assert row["text"] == "" and row["candidate"] == "000123"
    assert symbols._records(88411, prototype + body(record(b'TextData', legacy=True), legacy=True),
                            (100, 50)) == []


def test_no_class_inference_from_visible_name():
    data = body(record(b'TextData', name="Barcode 1"), record(None, name="Barcode 2"))
    assert symbols._records(88634, data, (100, 50)) == []


def test_custom_name_and_repeated_frame():
    frame = _tag('Box Options')
    duplicate = record(None, name="Custom") + frame + bytes(159-len(frame)) + frame
    data = body(record(name="Original", note="notes"), duplicate)
    assert [r["barcode_type"] for r in symbols._records(88634, data, (100, 50))] == ["code128"]*2


@pytest.mark.parametrize("item", [record(anchor=9), record(y=-1000), record(rotation=4),
                                   record(x=99999), record()[:-500]])
def test_invalid_header_or_geometry(item):
    assert symbols._records(88634, body(item), (100, 50)) == []


def test_inconsistent_count():
    assert symbols._records(88634, body(record()) + record(), (100, 50)) == []


def test_ambiguous_repeat():
    frame = _tag('Box Options')
    duplicate = record(None) + frame + bytes(159-len(frame)) + frame
    data = body(record(), record(b'BcI25Data'), duplicate)
    assert [r["barcode_type"] for r in symbols._records(88634, data, (100, 50))] == ["code128","itf"]


def test_reject_unvalidated_archive(tmp_path):
    path = tmp_path / "x.btw"
    path.write_bytes(body(record()))
    assert symbols.symbol_hints(path) == []
    assert symbols.symbol_hints(tmp_path / "missing.btw") == []
