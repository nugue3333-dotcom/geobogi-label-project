"""Read-only import of the observed BTW 2022 R1 named-source layout.

The archive supplies the values. The embedded preview supplies approximate
bounds and a second check on the symbol. Never resolve an external link or
execute a BarTender expression. Reject partial or ambiguous layouts.
"""
from pathlib import Path
import re
import struct
import zlib

from PIL import ImageOps
import zxingcpp

from .bartender_document import EMPTY, MAX_FILE, MM, _definition, _string, _tag, _unpack
from .bartender_preview import read_bartender_preview

ERROR = "이 .btw 도안의 개체와 저장값을 안전하게 대조할 수 없습니다. 원본 프로그램에서 확인하세요."
_OBJECT = re.compile(rb"\xff\xff\x01\x00(..)(TextData|Bc[A-Za-z0-9_]{1,48}Data)", re.S)
_FIELD = "Root.MasterSelectedObject.DataSourceGeneral.DataSource"
_SINGLE = b"\x01\0\0\0" + EMPTY + bytes(4) + b"\x01\x02\0\0\0"


def _require(valid):
    if not valid:
        raise ValueError(ERROR)


def _named_value(data, name, boundary):
    # The displayed string follows the short input mask in the unique
    # named data source, *not* the object's sample/placeholder string.
    pair = _tag(name) + b"\x03\x80" + _tag(name)
    _require(data.count(pair, 0, boundary) == 1)
    start = data.index(pair, 0, boundary) + len(pair)
    mask = _tag("(???) ???-????") + EMPTY + b"\xff" * 4
    end = data.index(mask, start, min(start + 4096, boundary)) + len(mask)
    value, after = _string(data, end)
    _require(after < boundary and data[after] == 0 and value.strip()
             and "{{" not in value and "}}" not in value)
    return value


def _objects(data):
    limit = data.index(_definition(b"BackgroundData"))
    _require(data.count(_definition(b"BackgroundData")) == 1)
    matches = list(_OBJECT.finditer(data, 0, limit))
    _require(1 <= len(matches) <= 64)
    start = matches[0].start()
    _require(start >= 19 and data[start-19:start-2] == _SINGLE
             and struct.unpack_from("<H", data, start-2)[0] == len(matches))
    entries = []
    for match in matches:
        cls = match[2]
        _require(int.from_bytes(match[1], "little") == len(cls))
        x, y, _, _, mode = struct.unpack_from("<5i", data, match.end())
        page, pos = _string(data, match.end() + 20)
        _require(mode == 0 and page == _FIELD)
        name, pos = _string(data, pos + 41)
        _require(name.strip() and data[pos+16:pos+20] == b"\0\xff\xff\0")
        _, pos = _string(data, pos + 20)
        _require(data[pos:pos+6] == bytes(4) + b"\x01\0")
        link, pos = _string(data, pos + 8)
        _require(link.strip() and data[pos:pos+6] == b"\0\0\xff\xff\xff\xff")
        entries.append((y, x, cls, name, _named_value(data, link, start)))
    _require(len(set(row[3] for row in entries)) == len(entries))
    return sorted(entries)


def _template(data, image):
    marker = _tag("BackgroundPicturePage")
    _require(data.count(marker) == 1 and data.index(marker) >= 91)
    page = struct.unpack_from("<11i", data, data.index(marker) - 91)
    pw, ph, _, _, _, left, right, w, h, cols, rows = page
    _require(400 <= w <= 38000 and 400 <= h <= 38000 and rows == cols == 1
             and min(left, right) >= 0 and left + right + w == pw and h == ph)
    iw, ih = image.size
    _require(min(iw, ih) >= 40 and abs(iw * h / (ih * w) - 1) < .03)
    entries = _objects(data)
    codes = list(zxingcpp.read_barcodes(image))
    # Only separate, horizontal bands are supported for this archive layout.
    # Exclude the paper outline from measurements.
    ink = ImageOps.invert(image.convert("L")).point(lambda p: 255 if p > 100 else 0)
    elements = []
    for index, (y, x, cls, name, value) in enumerate(entries):
        _require(0 <= x < w and 0 <= y < h)
        top = max(3, round(y * ih / h) - 2)
        bottom = round(entries[index+1][0] * ih / h) - 2 if index+1 < len(entries) else ih-max(5, round(ih*.05))
        _require(top < bottom <= ih)
        bounds = ink.crop((3, top, iw-3, bottom)).getbbox()
        _require(bounds is not None)
        l, t, r, b = bounds
        l, r, t, b = l+3, r+3, t+top, b+top
        _require(l-3 <= x*iw/w <= r+3 and abs(t-y*ih/h) < max(10, ih*.04))
        is_code = cls != b"TextData"
        obj = dict(id=name, type="barcode" if is_code else "text", text=value, field="",
                   align="center", font_name="Noto Sans CJK KR", review_source="btw",
                   review_confirmed=False, font_size=10 if is_code else 12)
        if is_code:
            found = [res for res in codes if top <= res.position.top_left.y < bottom]
            _require(len(found) <= 1)
            kind = "unconfirmed"
            if found:
                result = found[0]
                codes.remove(result)
                # A stale thumbnail cannot override a saved value.
                _require(result.text == value and result.rotation % 360 == 0)
                if (cls == b"BcC128Data" and result.format == zxingcpp.BarcodeFormat.Code128
                        and result.symbology_identifier == "]C0"):
                    kind = "code128"
            obj["barcode_type"] = kind
        margin = max(2, round((r-l)*.15)) if is_code else 3
        a, c = max(1, l-margin), min(iw-1, r+margin)
        t, b = max(1, t-2), min(ih-1, b+2)
        obj.update(x=round(a*w*MM/iw, 3), y=round(t*h*MM/ih, 3),
                   width=round((c-a)*w*MM/iw, 3), height=round((b-t)*h*MM/ih, 3))
        _require(min(obj["width"], obj["height"]) >= 1)
        elements.append(obj)
    _require(not codes)
    return dict(version=1, label=dict(width_mm=round(w*MM, 3), height_mm=round(h*MM, 3)),
                elements=elements)


def read_named(path: Path):
    try:
        with path.open("rb") as source:
            raw = source.read(MAX_FILE+1)
        _, data = _unpack(raw, archive=113002, version=b"2022 R1")
        return _template(data, read_bartender_preview(path))
    except (ValueError, IndexError, struct.error, zlib.error, RuntimeError) as exc:
        raise ValueError(ERROR) from exc
