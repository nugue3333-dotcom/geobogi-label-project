"""Limited offline import of Label Artist-II documents.

Two bounded record layouts are supported. New 2.x variants must match exactly one. It never executes
vendor code or reconnects a database. A directly opened document can include
one sibling BMP or up to four embedded legacy-layout images. Stored directories are ignored.
Native edits translate known coordinate fields in an immutable source image.
"""
from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

MAX_SIZE = 2 * 1024 * 1024
VERSION = struct.pack("<II", 2, 7)
LEGACY = struct.pack("<II", 2, 3)
TYPES = {4: b"CEntityText", 5: b"CEntityText", 6: b"CEntityPicture", 7: b"CEntityBarcode"}
CLASS_PREFIX = b"\xff\xff\x01\x00"
PX_MM = 25.4 / 96
FORMAT_ERROR = "지원 범위 밖의 LAFX 구조이거나 파일이 손상되었습니다. 원본 파일은 변경되지 않습니다."
# Two independent fields from Label Artist-II 2.7 records saved with different
# choices in Barcode Properties. In particular Code128A/B/C are not plain Code128.
# Only combinations verified against the author's UI are eligible for automatic use.
SYMBOL_PAIRS = {
    (16, 1): "code128",
    (7, 0): "code39",
    (24, 4): "code93",
    (13, 7): "ean13",
    (12, 8): "ean8",
    (30, 5): "upca",
}
CODE_TYPES = {"Code 128": "code128", "Code 39": "code39", "Code 93": "code93",
              "EAN-13": "ean13", "EAN-8": "ean8", "UPC-A": "upca", "ITF-14": "itf14"}


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError(FORMAT_ERROR)


def _string(data: bytes, pos: int, *, multiline: bool = False) -> tuple[str, int]:
    _require(0 <= pos <= len(data) - 4 and data[pos:pos + 3] == b"\xff\xfe\xff")
    size = data[pos + 3]
    pos += 4
    if size == 255:
        _require(multiline)
        size, = struct.unpack_from("<H", data, pos)
        _require(255 <= size <= 4096)
        pos += 2
    end = pos + size * 2
    _require(end <= len(data))
    value = data[pos:end].decode("utf-16-le")
    _require("\0" not in value)
    return value, end


def _skip_strings(data: bytes, pos: int, count: int) -> int:
    for _ in range(count):
        _, pos = _string(data, pos)
    return pos


@dataclass(frozen=True)
class Item:
    name: str
    kind: str
    value: str
    field: str
    rect: tuple[int, int, int, int]
    positions: tuple[int, ...]
    bars_offset: int | None = None
    font: str = ""
    points: float = 10
    symbol: str = ""
    printable: bool = True
    locked: bool = False
    picture: str = ""
    embedded_png: str = ""

    def geometry(self) -> tuple[float, float, float, float]:
        left, top, right, bottom = self.rect
        return tuple(round(v * PX_MM, 2) for v in (left, top, right - left, bottom - top))


def _body(data: bytes, pos: int, tag: int, *, legacy: bool, caption: bool = False) -> tuple[Item, int]:
    version = data[:8]
    _require(data[pos:pos + 12] == struct.pack("<I", tag) + version)
    name, pos = _string(data, pos + 12)
    value, pos = _string(data, pos, multiline=tag == 5)
    # Only allow the verified Lock bit. Reject all unknown adjacent flags.
    flags = data[pos:pos + 9]
    _require(flags in (bytes(9), bytes(4) + b"\x01" + bytes(4)))
    locked = bool(flags[4])
    coords = pos + 9
    rect = struct.unpack_from("<4d", data, coords)
    # The vendor sample uses (-1, -1) only on an unused caption, not an object.
    sentinel = caption and not name and rect[:2] == (-1.0, -1.0)
    _require(all(n.is_integer() and 0 <= n <= 40000 for n in (rect[2:] if sentinel else rect)))
    field, pos = _string(data, coords + 32)
    pos = _skip_strings(data, pos + 44, 2)
    # The object-level Not Print flag is shared by the two verified 2.7
    # records. A non-boolean value cannot safely be treated as "print".
    excluded, = struct.unpack_from("<I", data, pos + 16)
    _require(excluded in (0, 1))
    if tag == 6:
        _require(not value and not field and not caption)
        # A 2.3 embedded record has a format and byte count before the
        # picture. The path follows the data and is only a display hint.
        fmt, size = struct.unpack_from("<II", data, pos + 36)
        embedded = legacy and fmt in (2, 4)
        if embedded:
            start = pos + 44
            stop = start + size
            _require(size > 0 and stop + 16 <= len(data))
            _require(data[stop:stop + 16] == bytes(12) + struct.pack("<I", 2))
            stored, pos = _string(data, stop + 16)
        else:
            stored, pos = _string(data, pos + (52 if legacy else 60))
        # Never pass the embedded path to any OS API, including exists().
        leaf = PureWindowsPath(stored).name
        _require(leaf and not re.search(r'[<>:"/\\|?*\x00-\x1f]', leaf) and leaf == leaf.strip())
        extension = {2: ".gif", 4: ".png"}[fmt] if embedded else ".bmp"
        _require(leaf.casefold().endswith(extension) and len(leaf) <= 160)
        _require(not re.fullmatch(r"(?i:CON|PRN|AUX|NUL|(?:COM|LPT)[0-9¹²³])", leaf.split(".")[0].rstrip()))
        if embedded:
            from .artist_picture import read_embedded
            pos += 28
            for _ in range(2):
                dimension, pos = _string(data, pos)
                _require(bool(re.fullmatch(r"[0-9]{1,4}(?:[.][0-9]{1,3})?", dimension))
                         and 0 < float(dimension) <= 1000)
            png = read_embedded(data[start:stop], "GIF" if fmt == 2 else "PNG")
            return Item(name, "image", "", "", tuple(map(int, rect)), (coords,),
                        printable=not excluded, locked=locked, picture=leaf, embedded_png=png), pos
        _require(data[pos+28:pos+36] == b"\xff\xfe\xff\0" * 2)
        return Item(name, "image", "", "", tuple(map(int, rect)), (coords,),
                    printable=not excluded, locked=locked, picture=leaf), pos + 36
    if tag in (4, 5):
        font, pos = _string(data, pos + (48 if legacy else 56))
        points, = struct.unpack_from("<f", data, pos)
        _require(math.isfinite(points) and 0 < points <= 500)
        _, pos = _string(data, pos + 65)
        end = pos + (8 if legacy else 16)
        _require(end <= len(data))
        kind = "multiline_text" if tag == 5 else "text"
        return Item(name, kind, value, field, tuple(map(int, rect)), (coords,),
                    font=font, points=points, printable=not excluded, locked=locked), end

    # Measure relative to each variable-length record, never to the file.
    symbol_id, = struct.unpack_from("<I", data, pos + (32 if legacy else 40))
    pos = _skip_strings(data, pos + (85 if legacy else 93), 3)
    _, pos = _string(data, pos + 28)
    symbol_class, = struct.unpack_from("<B", data, pos + 18)
    symbol = SYMBOL_PAIRS.get((symbol_id, symbol_class), "")
    if version not in (VERSION, LEGACY) or (legacy and symbol != "code128"):
        symbol = ""
    pos = _skip_strings(data, pos + 59, 2)
    bars = pos + 4
    x1, y1, x2, y2 = struct.unpack_from("<4i", data, bars)
    _require(rect[0] <= x1 < x2 <= rect[2] and rect[1] <= y1 < y2 <= rect[3])
    # The two caption records have their own coordinates. Moving only the
    # outer box would detach the human-readable text from the barcode.
    pos = bars + 20
    offsets = [coords]
    for _ in range(2):
        child, pos = _body(data, pos, 4, legacy=legacy, caption=True)
        _require(not child.name)
        if child.rect[:2] != (-1, -1):
            offsets.extend(child.positions)
    return Item(name, "barcode", value, field, tuple(map(int, rect)), tuple(offsets), bars, symbol=symbol,
                printable=not excluded, locked=locked), pos + (40 if legacy else 52)


@dataclass(frozen=True)
class Label:
    data: bytes
    printer: str
    dpi: int
    width: float
    height: float
    items: tuple[Item, ...]

    def moved(self, name: str, dx: int, dy: int) -> Label:
        """Translate an object in the source's 96-dpi layout grid, never printer dots."""
        item = next((it for it in self.items if it.name == name), None)
        if item is None or type(dx) is not int or type(dy) is not int:
            raise ValueError("이동할 개체와 좌표를 확인하세요.")
        if item.locked:
            raise ValueError("잠긴 개체는 이동할 수 없습니다. 원본의 잠금 설정을 확인하세요.")
        raw = bytearray(self.data)
        expected = tuple(n + delta for n, delta in zip(item.rect, (dx, dy, dx, dy)))
        if not self._inside(expected):
            raise ValueError("개체가 라벨 밖으로 나갑니다. 이동 거리를 줄여 주세요.")

        def translate(offset: int, fmt: str) -> None:
            x1, y1, x2, y2 = struct.unpack_from(fmt, self.data, offset)
            struct.pack_into(fmt, raw, offset, x1 + dx, y1 + dy, x2 + dx, y2 + dy)

        for offset in item.positions:
            translate(offset, "<4d")
        if item.bars_offset is not None:
            translate(item.bars_offset, "<4i")
        updated = parse(bytes(raw))
        _require(len(updated.items) == len(self.items))
        for old, new in zip(self.items, updated.items):
            if old == item:
                _require(new.rect == expected and new.name == old.name and new.value == old.value
                         and new.field == old.field and new.kind == old.kind)
            else:
                _require(old == new)
        return updated

    def _inside(self, rect) -> bool:
        x1, y1, x2, y2 = rect
        return (0 <= x1 < x2 <= round(self.width / PX_MM)
                and 0 <= y1 < y2 <= round(self.height / PX_MM))

    def template(self, symbologies: dict[str, str]) -> dict:
        return self._template(symbologies)

    def editable_copy(self, *, picture_dir: Path | None = None) -> dict:
        """Use the original rectangle, never assign a code based on its data."""
        return self._template(None, picture_dir=picture_dir)

    def _template(self, symbologies: dict[str, str] | None, *, picture_dir: Path | None = None) -> dict:
        elements = []
        for item in self.items:
            x, y, width, height = item.geometry()
            obj = dict(id=item.name, type=item.kind, text=item.value, x=x, y=y, width=width,
                       height=height, font_name=item.font or "Arial", font_size=round(item.points),
                       field="", review_source="lafx", review_confirmed=False)
            if not item.printable:
                obj["printable"] = False
            if item.locked:
                obj["locked"] = True
            if item.kind == "image":
                png = item.embedded_png
                if not png:
                    if picture_dir is None:
                        raise ValueError("그림이 있는 도안은 라벨디자이너의 파일 → 열기에서 여세요.")
                    from .artist_picture import read_sibling
                    png = read_sibling(picture_dir, item.picture)
                obj.update(text=item.picture, image_fit="stretch", artist_picture_png=png)
                del obj["review_source"], obj["review_confirmed"]
            elif symbologies is None or item.kind == "multiline_text":
                if "{{" in item.value or "}}" in item.value:
                    raise ValueError("외부 데이터 수식이 있는 도안은 원본 프로그램에서 확인하세요.")
                obj["source_field_hint"] = item.field
                obj["font_name"] = "Noto Sans CJK KR"
                if item.kind == "barcode":
                    obj.update(barcode_type=item.symbol or "unconfirmed", align="center")
                    if item.symbol:
                        obj["source_symbol"] = item.symbol
            elif item.kind == "barcode":
                code = symbologies.get(item.name)
                if code not in CODE_TYPES.values():
                    raise ValueError(f"{item.name}의 바코드 종류를 원본에서 확인하고 지정하세요.")
                obj.update(barcode_type=code, align="center")
            elements.append(obj)
        return {"version": 1, "label": {"width_mm": self.width, "height_mm": self.height},
                "elements": elements}


def parse(data: bytes) -> Label:
    if len(data) > MAX_SIZE:
        raise ValueError("LAFX 파일이 2 MiB 제한을 초과합니다.")
    if len(data) < 8:
        raise ValueError("LAFX 머리글이 잘렸습니다. 원본 파일을 확인하세요.")
    major, minor = struct.unpack_from("<II", data)
    if major != 2:
        raise ValueError(f"지원하지 않는 LAFX 머리글입니다 ({major}.{minor}). Label Artist-II 2.x 파일을 확인하세요.")
    # A byte offset is never chosen independently for each object. The entire
    # document, including nested barcode captions, must agree on a layout.
    layouts = {LEGACY: (True,), VERSION: (False,)}.get(data[:8], (True, False))
    matches = []
    errors = []
    for legacy in layouts:
        try:
            matches.append(_parse_layout(data, legacy))
        except (ValueError, struct.error, IndexError) as exc:
            errors.append(exc)
    if not matches:
        reason = next((str(e) for e in errors if isinstance(e, _UnsupportedObject)), None)
        raise ValueError(f"LAFX 2.{minor} · {reason or FORMAT_ERROR} "
                         "원본 앱에서 개체 종류를 확인하거나 이미지로 내보내 OCR을 이용하세요.") from errors[0]
    if len(matches) != 1:
        raise ValueError(f"LAFX 2.{minor} · 두 가지 구조로 읽혀 개체 위치를 확정할 수 없습니다.")
    return matches[0]


class _UnsupportedObject(ValueError):
    pass


def _parse_layout(data: bytes, legacy: bool) -> Label:
    printer, pos = _string(data, 8)
    dpi, = struct.unpack_from("<I", data, pos + 5)
    _require(bool(printer) and 100 <= dpi <= 1200)
    _, pos = _string(data, pos + 12)
    width, pos = _string(data, pos)
    height, pos = _string(data, pos)
    for size in (width, height):
        _require(bool(re.fullmatch(r"[0-9]{1,4}(?:[.][0-9]{1,3})?", size)) and 1 <= float(size) <= 1000)
    # The database section is opaque and never executed. Its suffix stores
    # the design resolution and label extents followed by the object count.
    # Earlier headers can contain the same four bytes in printer settings.
    marker = re.search(rb"\xff\xff\x01\x00..CEntity", data[pos:], flags=re.S)
    _require(marker is not None)
    first = pos + marker.start()
    _require(first >= pos + 20)
    scale, w, h, count = struct.unpack_from("<4I", data, first - 20)
    _require(scale == 96 and w == round(float(width) / PX_MM)
             and h == round(float(height) / PX_MM) and 1 <= count <= 128)
    pos = first - 4
    items: list[Item] = []
    classes: dict[int, bytes] = {}
    pictures = 0
    for i in range(count):
        tag, = struct.unpack_from("<I", data, pos)
        if tag not in TYPES or (tag == 5 and not legacy):
            raise _UnsupportedObject(f"{i+1}번째 개체 종류({tag})를 지원하지 않습니다.")
        if tag == 6:
            pictures += 1
            _require(pictures <= 4)
        pos += 4
        if data[pos:pos + 4] == CLASS_PREFIX:
            length, = struct.unpack_from("<H", data, pos + 4)
            _require(data[pos + 6:pos + 6 + length] == TYPES[tag])
            classes[0x8001 + i + len(classes)] = TYPES[tag]
            pos += 6 + length
        else:
            ref, = struct.unpack_from("<H", data, pos)
            _require(classes.get(ref) == TYPES[tag])
            pos += 2
        item, pos = _body(data, pos, tag, legacy=legacy)
        _require(bool(item.name.strip()) and not any(old.name == item.name for old in items))
        items.append(item)
    _require(pos == len(data))
    if pictures > 1:
        _require(sum(len(i.embedded_png or "") for i in items) <= 4000000)
        _require(all(i.embedded_png for i in items if i.kind == "image"))
    _require(any(i.kind in ("text", "multiline_text", "barcode") for i in items))
    label = Label(data, printer, dpi, float(width), float(height), tuple(items))
    _require(all(label._inside(o.rect) for o in items))
    return label


def read_label(path: Path) -> Label:
    if path.suffix.lower() != ".lafx":
        raise ValueError("Label Artist-II 도안(.lafx)을 선택하세요.")
    with path.open("rb") as stream:
        return parse(stream.read(MAX_SIZE + 1))


def save_copy(label: Label, destination: Path, *, codes: dict[str, str] | None = None) -> None:
    native = codes is None
    extension = ".lafx" if native else ".cllabel"
    if destination.suffix.lower() != extension:
        raise ValueError(f"{extension} 확장자로 저장하세요.")
    if native:
        if label.data[:8] not in (VERSION, LEGACY):
            raise ValueError("구조 판별로 연 도안은 채움랩 사본(.cllabel)으로 저장하세요.")
        _require(parse(label.data) == label)
        payload = label.data
    else:
        payload = json.dumps(label.template(codes), ensure_ascii=False, indent=2).encode("utf-8")
    # Exclusive creation protects originals, including hard links and shared drives.
    with destination.open("xb") as stream:
        stream.write(payload)
    if destination.read_bytes() != payload:
        raise OSError("저장된 파일 대조에 실패했습니다. 이 복사본을 사용하지 마세요.")
