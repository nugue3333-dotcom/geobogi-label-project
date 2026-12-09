"""Open Label Artist (.lafx) and BarTender (.btw) designs as editable elements.

Both formats are proprietary and undocumented, so this module is deliberately
conservative: it converts only what it can read with confidence and reports
everything else in ``warnings`` instead of silently dropping it.  Imported
designs are saved by the designer as ``.cllabel``; originals are never
overwritten.

.lafx layout (verified against a user-supplied 50x30mm sample, 2026-12-09):
MFC CArchive serialization.  Strings are CStringW records
(``FF FE FF <len> <utf-16le>``).  The header carries the printer name and the
label size as decimal strings ("50.00", "30.00").  Each object is a
``CEntity<Kind>`` class record whose first two strings are the object name and
its value/field marker, followed by 9 padding bytes and four little-endian
doubles forming the object rectangle.

Rectangle unit: points (1/72 inch).  Evidence: in the sample the barcode
rectangle is (47, 7, 142, 29) on a 50mm-wide label, and 142pt = 50.1mm,
i.e. its right edge sits exactly on the label edge.  Millimetres are
``value * 25.4 / 72``.  Rectangles are clamped to the label and clamping is
reported, because a single sample cannot prove the unit for every file.

.btw objects are only readable through BarTender's COM automation
(Automation/Enterprise editions) on Windows; without it the caller falls
back to the embedded preview picture (see bartender_preview.py).
"""

from __future__ import annotations

import math
import re
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

POINTS_PER_INCH = 72.0
MM_PER_INCH = 25.4

# BtUnits.btUnitsMillimeters; Format.MeasurementUnits accepts this value and
# DesignObject X/Y/Width/Height then report millimetres.
_BT_UNITS_MILLIMETERS = 3
# BtSaveOptions.btDoNotSaveChanges
_BT_DO_NOT_SAVE = 2


class CompatImportError(ValueError):
    """The file could not be converted into editable elements."""


class BartenderUnavailable(CompatImportError):
    """BarTender COM automation is not usable on this machine."""


@dataclass
class CompatImport:
    template: dict[str, object]
    warnings: list[str] = field(default_factory=list)
    source_format: str = ""


def _element(element_type: str, name: str, text: str, x: float, y: float,
             width: float, height: float, *, font_name: str = "",
             font_size: int = 10, barcode_type: str | None = None,
             rotation: int = 0) -> dict[str, object]:
    element: dict[str, object] = {
        "id": uuid4().hex,
        "type": element_type,
        "name": name,
        "text": text,
        "field": "",
        "x": round(x, 2),
        "y": round(y, 2),
        "width": round(max(1.0, width), 2),
        "height": round(max(1.0, height), 2),
        "font_size": font_size,
        "font_name": font_name,
        "align": "left",
        "rotation": rotation,
    }
    if element_type in {"barcode", "qr"}:
        element["barcode_type"] = barcode_type or ("qr" if element_type == "qr" else "code128")
    return element


def _clamp_rect(x: float, y: float, width: float, height: float,
                label_width: float, label_height: float) -> tuple[float, float, float, float, bool]:
    clamped = False
    if x < 0:
        width += x
        x = 0.0
        clamped = True
    if y < 0:
        height += y
        y = 0.0
        clamped = True
    # Sub-millimetre overflow is rounding in the source file, not a move.
    if x + width > label_width:
        clamped = clamped or x + width - label_width > 0.6
        width = label_width - x
    if y + height > label_height:
        clamped = clamped or y + height - label_height > 0.6
        height = label_height - y
    return x, y, max(1.0, width), max(1.0, height), clamped


# ---------------------------------------------------------------------------
# Label Artist .lafx
# ---------------------------------------------------------------------------

_CSTRING_MARKER = b"\xff\xfe\xff"
_ENTITY_RE = re.compile(rb"CEntity([A-Za-z]+)")
_KNOWN_FONTS = {"arial", "굴림", "돋움", "바탕", "맑은 고딕", "tahoma", "verdana"}


@dataclass
class _CString:
    offset: int
    end: int
    text: str


def _scan_cstrings(data: bytes) -> list[_CString]:
    strings: list[_CString] = []
    index = 0
    while True:
        start = data.find(_CSTRING_MARKER, index)
        if start < 0 or start + 4 > len(data):
            return strings
        length = data[start + 3]
        end = start + 4 + length * 2
        if length == 0xFF or end > len(data):
            index = start + 3
            continue
        try:
            text = data[start + 4:end].decode("utf-16le")
        except UnicodeDecodeError:
            index = start + 3
            continue
        strings.append(_CString(start, end, text))
        index = end


def _header_label_size(strings: list[_CString]) -> tuple[float, float] | None:
    """First two decimal strings in the header are label width/height in mm."""
    numbers: list[float] = []
    for item in strings[:12]:
        if re.fullmatch(r"\d+\.\d+", item.text):
            numbers.append(float(item.text))
            if len(numbers) == 2:
                width, height = numbers
                if 5 <= width <= 500 and 5 <= height <= 500:
                    return width, height
                return None
    return None


def _associated_value(name: str, strings: list[_CString]) -> str:
    """Value stored next to a variable definition of ``name``.

    In the sample the variable table repeats ``name, [empty], value``; the
    entity record itself may hold only a field marker instead of the value.
    """
    for index, item in enumerate(strings):
        if item.text != name:
            continue
        for candidate in strings[index + 1:index + 3]:
            text = candidate.text.strip()
            # A lone digit is a field marker; longer digit strings are
            # values (leading zeros must survive).
            if text and text != name and not (len(text) == 1 and text.isdigit()) \
                    and text.casefold() not in _KNOWN_FONTS:
                return candidate.text
    return ""


def parse_lafx(path: str | Path) -> CompatImport:
    data = Path(path).read_bytes()
    if len(data) < 64:
        raise CompatImportError("Label Artist 파일이 너무 작아 읽을 수 없습니다.")
    strings = _scan_cstrings(data)
    size = _header_label_size(strings)
    if size is None:
        raise CompatImportError(
            "Label Artist 파일에서 라벨 크기를 찾지 못했습니다. "
            "지원되지 않는 버전의 파일일 수 있습니다.")
    label_width, label_height = size
    warnings: list[str] = []

    entities = list(_ENTITY_RE.finditer(data))
    if not entities:
        raise CompatImportError(
            "Label Artist 파일에서 개체(CEntity)를 찾지 못했습니다. "
            "지원되지 않는 버전의 파일일 수 있습니다.")

    elements: list[dict[str, object]] = []
    for position, match in enumerate(entities):
        kind = match.group(1).decode("ascii", "replace")
        segment_end = entities[position + 1].start() if position + 1 < len(entities) else len(data)
        segment = [s for s in strings if match.end() <= s.offset < segment_end]
        if kind not in {"Barcode", "Text"}:
            label = segment[0].text if segment else kind
            warnings.append(f"읽지 못한 개체: {label} (CEntity{kind}) — 변환에서 제외했습니다.")
            continue
        if len(segment) < 2:
            warnings.append(f"읽지 못한 개체: CEntity{kind} — 이름/값을 찾지 못해 제외했습니다.")
            continue
        name = segment[0].text or f"{kind.lower()}{position + 1}"
        value = segment[1].text
        if not value or value.isdigit():
            value = _associated_value(name, strings) or value
        font_name = next((s.text for s in segment
                          if s.text.casefold() in _KNOWN_FONTS), "")

        # Rectangle: four doubles after the first two strings + 9 pad bytes.
        rect_offset = segment[1].end + 9
        if rect_offset + 32 > len(data):
            warnings.append(f"읽지 못한 개체: {name} — 위치 정보를 찾지 못해 제외했습니다.")
            continue
        left, top, right, bottom = struct.unpack_from("<4d", data, rect_offset)
        if not all(math.isfinite(v) for v in (left, top, right, bottom)) \
                or right <= left or bottom <= top:
            warnings.append(f"읽지 못한 개체: {name} — 위치 값이 올바르지 않아 제외했습니다.")
            continue
        scale = MM_PER_INCH / POINTS_PER_INCH
        x, y = left * scale, top * scale
        width, height = (right - left) * scale, (bottom - top) * scale
        x, y, width, height, clamped = _clamp_rect(
            x, y, width, height, label_width, label_height)
        if clamped:
            warnings.append(
                f"{name}: 위치가 라벨 범위를 벗어나 안쪽으로 맞췄습니다. 위치를 확인하세요.")

        if kind == "Barcode":
            # The symbology code in the record is not identified yet; default
            # to Code 128 and say so rather than guessing silently.
            warnings.append(
                f"{name}: 바코드 종류를 확정하지 못해 Code 128로 열었습니다. 종류를 확인하세요.")
            elements.append(_element(
                "barcode", name, value, x, y, width, height,
                font_name=font_name, barcode_type="code128"))
        else:
            font_size = max(6, min(48, round(height / MM_PER_INCH * POINTS_PER_INCH * 0.7)))
            elements.append(_element(
                "text", name, value, x, y, width, height,
                font_name=font_name, font_size=font_size))

    if not elements:
        raise CompatImportError(
            "Label Artist 파일에서 변환할 수 있는 개체를 찾지 못했습니다.\n"
            + "\n".join(warnings))
    if any(s.text.casefold().endswith((".xlsx", ".xls", ".csv")) for s in strings):
        warnings.append("원본의 데이터베이스(엑셀) 연결은 자동 이전되지 않았습니다. 다시 연결하세요.")
    template: dict[str, object] = {
        "version": 1,
        "label": {"width_mm": label_width, "height_mm": label_height},
        "elements": elements,
    }
    return CompatImport(template=template, warnings=warnings, source_format="lafx")


# ---------------------------------------------------------------------------
# BarTender .btw via COM automation
# ---------------------------------------------------------------------------

# DesignObject.Type names reported by BarTender automation; numeric enum
# values are not documented, so unknown types fall back to property probing.
_BT_TYPE_MAP = {
    "barcode": "barcode",
    "text": "text",
    "richtext": "multiline_text",
    "box": "box",
    "ellipse": "box",
    "line": "line",
    "picture": "image",
}


def _com_get(obj: object, name: str, default: object = None) -> object:
    try:
        return getattr(obj, name)
    except Exception:
        return default


def _bt_element(obj: object, warnings: list[str],
                label_width: float, label_height: float) -> dict[str, object] | None:
    name = str(_com_get(obj, "Name", "") or "")
    raw_type = _com_get(obj, "Type", "")
    type_key = re.sub(r"[^a-z]", "", str(raw_type).casefold())
    type_key = type_key.removeprefix("btobject").removeprefix("object")
    element_type = _BT_TYPE_MAP.get(type_key)
    if element_type is None:
        # Probe: only barcode objects expose HumanReadableValue.
        if _com_get(obj, "HumanReadableValue") is not None:
            element_type = "barcode"
        elif _com_get(obj, "FontName"):
            element_type = "text"
        else:
            warnings.append(
                f"읽지 못한 개체: {name or raw_type} (종류 {raw_type}) — 변환에서 제외했습니다.")
            return None
    value = str(_com_get(obj, "Value", "") or "")
    try:
        x = float(_com_get(obj, "X", 0) or 0)
        y = float(_com_get(obj, "Y", 0) or 0)
        width = float(_com_get(obj, "Width", 0) or 0)
        height = float(_com_get(obj, "Height", 0) or 0)
    except (TypeError, ValueError):
        warnings.append(f"읽지 못한 개체: {name} — 위치 값을 읽지 못해 제외했습니다.")
        return None
    # X/Y are the object's reference point, top-left by default in BarTender.
    x, y, width, height, clamped = _clamp_rect(x, y, width, height,
                                               label_width, label_height)
    if clamped:
        warnings.append(f"{name}: 위치가 라벨 범위를 벗어나 안쪽으로 맞췄습니다. 위치를 확인하세요.")
    font_name = str(_com_get(obj, "FontName", "") or "")
    try:
        font_size = max(6, min(48, round(float(_com_get(obj, "FontSize", 10) or 10))))
    except (TypeError, ValueError):
        font_size = 10
    try:
        rotation = int(round(float(_com_get(obj, "RotationAngle", 0) or 0))) % 360
    except (TypeError, ValueError):
        rotation = 0
    if rotation not in (0, 90, 180, 270):
        warnings.append(f"{name}: 회전 {rotation}도는 지원 범위(90도 단위)로 맞췄습니다.")
        rotation = round(rotation / 90) * 90 % 360
    if element_type == "image":
        warnings.append(f"{name}: 그림 개체는 위치만 가져왔고 그림 파일은 이전되지 않았습니다.")
        return _element("box", name, "", x, y, width, height, rotation=rotation)
    if element_type == "barcode":
        warnings.append(
            f"{name}: 바코드 종류를 확정하지 못해 Code 128로 열었습니다. 종류를 확인하세요.")
    element = _element(element_type, name, value, x, y, width, height,
                       font_name=font_name, font_size=font_size, rotation=rotation)
    if _com_get(obj, "FontBold"):
        element["bold"] = True
    if _com_get(obj, "FontItalic"):
        element["italic"] = True
    return element


def parse_btw_with_bartender(path: str | Path, *, dispatch=None) -> CompatImport:
    """Read .btw objects through BarTender COM automation (Windows only).

    ``dispatch`` is injectable for tests; by default win32com is used.
    Raises BartenderUnavailable when BarTender automation cannot be used.
    """
    if dispatch is None:
        if sys.platform != "win32":
            raise BartenderUnavailable(
                "BarTender 개체 읽기는 Windows에서 BarTender가 설치된 경우에만 됩니다.")
        try:
            import win32com.client  # type: ignore[import-not-found]
        except ImportError as exc:
            raise BartenderUnavailable(
                "BarTender 자동화 구성 요소를 찾지 못했습니다.") from exc
        dispatch = win32com.client.Dispatch
    try:
        app = dispatch("BarTender.Application")
    except Exception as exc:
        raise BartenderUnavailable(
            "BarTender가 설치되어 있지 않거나 자동화(Automation 이상) 에디션이 아닙니다."
        ) from exc
    warnings: list[str] = []
    try:
        try:
            app.Visible = False
        except Exception:
            pass
        fmt = app.Formats.Open(str(Path(path).resolve()), False, "")
        try:
            fmt.MeasurementUnits = _BT_UNITS_MILLIMETERS
        except Exception:
            warnings.append("BarTender 측정 단위를 mm로 바꾸지 못했습니다. 위치를 확인하세요.")
        label_width = label_height = 0.0
        page_setup = _com_get(fmt, "PageSetup")
        if page_setup is not None:
            for attr, target in (("LabelWidth", "width"), ("LabelHeight", "height")):
                try:
                    value = float(getattr(page_setup, attr)(_BT_UNITS_MILLIMETERS))
                except Exception:
                    value = 0.0
                if target == "width":
                    label_width = value
                else:
                    label_height = value
        if not (5 <= label_width <= 500 and 5 <= label_height <= 500):
            label_width, label_height = 100.0, 50.0
            warnings.append("라벨 크기를 읽지 못해 100x50mm로 열었습니다. 용지 설정을 확인하세요.")
        elements: list[dict[str, object]] = []
        objects = fmt.Objects
        count = int(_com_get(objects, "Count", 0) or 0)
        design_objects: list[object] = []
        try:
            design_objects = list(objects)
        except Exception:
            design_objects = []
        if not design_objects:
            for index in range(1, count + 1):
                obj = None
                last_exc: Exception | None = None
                for getter in (
                    lambda: objects.Item(index),
                    lambda: objects(index),
                    lambda: objects.Item[str(index)],
                ):
                    try:
                        obj = getter()
                        break
                    except Exception as exc:
                        last_exc = exc
                if obj is None:
                    warnings.append(
                        f"읽지 못한 개체: {index}번째 개체를 열지 못해 제외했습니다. ({last_exc})")
                    continue
                design_objects.append(obj)
        for obj in design_objects:
            element = _bt_element(obj, warnings, label_width, label_height)
            if element is not None:
                elements.append(element)
        if not elements:
            raise CompatImportError(
                "BarTender 파일에서 변환할 수 있는 개체를 찾지 못했습니다.\n"
                + "\n".join(warnings))
        warnings.append("원본의 수식·데이터베이스 연결은 자동 이전되지 않았습니다. 다시 연결하세요.")
        template: dict[str, object] = {
            "version": 1,
            "label": {"width_mm": label_width, "height_mm": label_height},
            "elements": elements,
        }
        return CompatImport(template=template, warnings=warnings, source_format="btw")
    except CompatImportError:
        raise
    except Exception as exc:
        raise BartenderUnavailable(
            f"BarTender로 파일을 열지 못했습니다: {exc}") from exc
    finally:
        try:
            app.Quit(_BT_DO_NOT_SAVE)
        except Exception:
            pass
