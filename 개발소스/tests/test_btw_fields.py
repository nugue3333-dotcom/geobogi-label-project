"""Synthetic cache layout tests. No vendor documents or private data."""
from pathlib import Path
import runpy
import zlib

import pytest

from barcode_label_automation.bartender_document import EMPTY, _definition, _tag
from barcode_label_automation.btw_fields import saved_fields
from barcode_label_automation.btw_snapshot import VALUE


_fixture = runpy.run_path(str(Path(__file__).with_name("test_rc22_preview.py")))["fixture"]


def document(tmp_path, records, version=88734, after=b""):
    compat = {88411: "9.4", 88624: "10.1", 88634: "10.1", 88734: "2016 R1"}[version]
    raw = _fixture(version, compat, units=0, sample=version < 88634)
    start = _tag("BarTender") + _tag("idbtlf") + _tag("BackgroundPicturePage")
    prefix = raw.removesuffix(zlib.compress(start))
    assert len(prefix) < len(raw)
    path = tmp_path / "sample.BTW"
    path.write_bytes(prefix + zlib.compress(start + records + _definition(b"BackgroundData") + after))
    return path


def test_only_active_unique_saved_values(tmp_path):
    literal = VALUE + _tag("00009") + b"\1" + EMPTY
    bound = VALUE + _tag("Items.Code") + b"\1" + _tag("00002")
    inactive = VALUE + _tag("old") + b"\0" + EMPTY
    placeholder = VALUE + _tag("Sample Text") + b"\1" + EMPTY
    background = VALUE + _tag("unrelated") + b"\1" + EMPTY
    path = document(tmp_path, literal + bound + literal + inactive + placeholder, after=background)
    before = path.read_bytes()
    assert saved_fields(path) == [{"type": "text", "text": "00009"}, {"type": "text", "text": "00002"}]
    assert path.read_bytes() == before


def test_named_value_excludes_identifiers(tmp_path):
    named = VALUE + _tag("field1") + _tag("field2") + _tag("00123") + EMPTY * 4 + b"\xff"
    assert saved_fields(document(tmp_path, named)) == [{"type": "text", "text": "00123"}]
    assert saved_fields(document(tmp_path, named[:-1])) == []


@pytest.mark.parametrize("version,marker", [
    (88411, EMPTY + b"\1\0\0\0\1" + b"\xff" * 4 + EMPTY * 2 + bytes(16) + b"\xff" * 4),
    (88624, _tag("(???) ???-????") + b"\xff" * 4),
    (88634, VALUE),
])
def test_legacy_cached_text(tmp_path, version, marker):
    value = marker + _tag("항목") + b"\1" + _tag("00000")
    assert saved_fields(document(tmp_path, value, version)) == [{"type": "text", "text": "00000"}]


@pytest.mark.parametrize("corruption", ["truncated", "checksum", "version", "trailing"])
def test_reject_invalid_envelope(tmp_path, corruption):
    path = document(tmp_path, VALUE + _tag("00005") + b"\1" + EMPTY)
    raw = path.read_bytes()
    path.write_bytes({
        "truncated": raw[:-1],
        "checksum": raw[:-1] + bytes([raw[-1] ^ 1]),
        "version": raw.replace(b"=88734", b"=88732"),
        "trailing": raw + b"x",
    }[corruption])
    assert saved_fields(path) == []


def test_no_template_tokens_or_invalid_lengths(tmp_path):
    malicious = VALUE + _tag("{{UNTRUSTED}}") + b"\1" + EMPTY
    assert saved_fields(document(tmp_path, malicious + VALUE + EMPTY[:3] + b"\xff")) == []
