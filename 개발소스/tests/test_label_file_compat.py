"""Synthetic .lafx/.btw compatibility tests (no customer sample files)."""

import struct

import pytest

from barcode_label_automation.label_file_compat import (
    BartenderUnavailable,
    CompatImportError,
    parse_btw_with_bartender,
    parse_lafx,
)
from barcode_label_automation.label_file_types import LABEL_OPEN_FILE_TYPES


def cstring(text: str) -> bytes:
    return b"\xff\xfe\xff" + bytes([len(text)]) + text.encode("utf-16le")


def entity(kind: str, name: str, value: str, rect, font: str = "Arial") -> bytes:
    # MFC class record: ff ff 01 00 <name len> CEntity<Kind>, then counters,
    # name/value CStrings, 9 pad bytes and the rectangle as four doubles
    # in points (see label_file_compat module docstring for the evidence).
    class_name = f"CEntity{kind}".encode()
    record = b"\xff\xff\x01\x00" + bytes([len(class_name), 0]) + class_name
    record += struct.pack("<3i", 7, 2, 7)
    record += cstring(name) + cstring(value)
    record += b"\x00" * 9 + struct.pack("<4d", *rect)
    record += cstring(font)
    return record


def lafx_bytes() -> bytes:
    header = struct.pack("<2i", 2, 7)
    header += cstring("BIXOLON SRP-770II") + b"\x01\x01\x00\x00\x00"
    header += cstring("") + cstring("50.00") + cstring("30.00")
    # Variable table repeats name/value for DB-linked objects.
    variables = cstring("text01") + cstring("") + cstring("00123")
    variables += cstring("data.xlsx")
    body = entity("Barcode", "barcode01", "00123", (47.0, 7.0, 142.0, 29.0))
    body += entity("Text", "text01", "1", (29.0, 50.0, 120.0, 80.0))
    body += entity("Picture", "logo01", "", (0.0, 0.0, 10.0, 10.0))
    return header + variables + body


def test_lafx_parses_objects_with_point_to_mm_conversion(tmp_path):
    source = tmp_path / "sample.lafx"
    source.write_bytes(lafx_bytes())
    result = parse_lafx(source)
    assert result.template["label"] == {"width_mm": 50.0, "height_mm": 30.0}
    barcode, text = result.template["elements"]
    assert barcode["type"] == "barcode"
    assert barcode["name"] == "barcode01"
    assert barcode["text"] == "00123"  # leading zeros preserved
    assert barcode["font_name"] == "Arial"
    # 47pt..142pt on a 50mm label: right edge lands on the label edge.
    assert barcode["x"] == pytest.approx(47 * 25.4 / 72, abs=0.01)
    assert barcode["x"] + barcode["width"] == pytest.approx(50.0, abs=0.2)
    assert barcode["y"] == pytest.approx(7 * 25.4 / 72, abs=0.01)
    assert barcode["height"] == pytest.approx(22 * 25.4 / 72, abs=0.01)
    assert text["type"] == "text"
    assert text["text"] == "00123"  # value recovered from the variable table
    joined = "\n".join(result.warnings)
    assert "logo01" in joined  # unread object is reported, not dropped
    assert "Code 128" in joined
    assert "데이터베이스" in joined


def test_lafx_rejects_garbage(tmp_path):
    source = tmp_path / "bad.lafx"
    source.write_bytes(b"\x00" * 128)
    with pytest.raises(CompatImportError):
        parse_lafx(source)


def test_open_dialog_offers_lafx_and_btw():
    patterns = " ".join(pattern for _, pattern in LABEL_OPEN_FILE_TYPES)
    assert "*.lafx" in patterns
    assert "*.btw" in patterns


class _FakeObject:
    def __init__(self, **props):
        self.__dict__.update(props)


class _FakeObjects:
    def __init__(self, objects):
        self._objects = objects
        self.Count = len(objects)

    def Item(self, index):
        return self._objects[index - 1]


class _FakePageSetup:
    def LabelWidth(self, units):
        assert units == 3  # btUnitsMillimeters
        return 100.0

    def LabelHeight(self, units):
        assert units == 3
        return 50.0


class _FakeFormat:
    MeasurementUnits = 0

    def __init__(self, objects):
        self.Objects = _FakeObjects(objects)
        self.PageSetup = _FakePageSetup()


class _FakeFormats:
    def __init__(self, fmt):
        self._fmt = fmt

    def Open(self, path, read_only, password):
        return self._fmt


class _FakeApp:
    Visible = True
    quit_with = None

    def __init__(self, objects):
        self.Formats = _FakeFormats(_FakeFormat(objects))

    def Quit(self, save_options):
        _FakeApp.quit_with = save_options


def test_btw_com_objects_convert_to_editable_elements(tmp_path):
    objects = [
        _FakeObject(Name="Barcode 1", Type="Barcode", Value="00123",
                    X=5.0, Y=5.0, Width=40.0, Height=15.0,
                    FontName="Arial", FontSize=10, FontBold=True,
                    HumanReadableValue="00123", RotationAngle=0),
        _FakeObject(Name="Text 1", Type="Text", Value="품명",
                    X=5.0, Y=25.0, Width=30.0, Height=8.0,
                    FontName="맑은 고딕", FontSize=12, RotationAngle=90),
        _FakeObject(Name="Encoder 1", Type="Encoder", Value="",
                    X=0.0, Y=0.0, Width=1.0, Height=1.0),
    ]
    result = parse_btw_with_bartender(
        tmp_path / "sample.btw", dispatch=lambda progid: _FakeApp(objects))
    assert result.template["label"] == {"width_mm": 100.0, "height_mm": 50.0}
    barcode, text = result.template["elements"]
    assert barcode["type"] == "barcode" and barcode["text"] == "00123"
    assert barcode["x"] == 5.0 and barcode["width"] == 40.0
    assert barcode.get("bold") is True
    assert text["type"] == "text" and text["rotation"] == 90
    assert any("Encoder 1" in warning for warning in result.warnings)
    assert _FakeApp.quit_with == 2  # btDoNotSaveChanges: original untouched


def test_btw_without_bartender_raises_unavailable(tmp_path):
    def dispatch(progid):
        raise OSError("class not registered")

    with pytest.raises(BartenderUnavailable):
        parse_btw_with_bartender(tmp_path / "sample.btw", dispatch=dispatch)
