"""Offline pilot for one observed BarTender 2016 R1 archive layout.

Parse the object list (not strings found in a preview). No COM, printer, file
references, script events, forms or external data sources are evaluated.
Offsets here belong to archive 88734 only, not to the application version.
"""
from __future__ import annotations

import json
import math
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

MM = 25.4 / 1000  # archived geometry uses thousandths of an inch
MAX_FILE = 16 * 1024 * 1024
MAX_BODY = 4 * 1024 * 1024
ERROR = ("지원하는 BarTender 2016 R1 문자·직선·사각형 구조가 아니거나 손상된 파일입니다. "
         "원본은 그대로 두고 디자이너의 도안 불러오기에서 참고 그림으로 열어 보세요.")
ARCHIVE = 88734
CLASSES = (b'TextData', b'LineData', b'BoxData')
PREFIX = b'\xff\xff\x01\x00'
EMPTY = b'\xff\xfe\xff\x00'


def _check(condition):
    if not condition:
        raise ValueError(ERROR)


def _tag(text: str) -> bytes:
    raw = text.encode('utf-16le')
    return EMPTY[:3] + bytes([len(raw) // 2]) + raw


def _string(data, pos):
    _check(0 <= pos <= len(data) - 4 and data[pos:pos+3] == EMPTY[:3])
    n = data[pos + 3]
    end = pos + 4 + 2 * n
    _check(n < 255 and end <= len(data))
    text = data[pos+4:end].decode('utf-16le')
    _check(text.isprintable() or not text)
    return text, end


def _definition(name):
    return PREFIX + struct.pack('<H', len(name)) + name


def _unpack(raw, *, archive=ARCHIVE, version=b"2016 R1"):
    _check(len(raw) <= MAX_FILE and raw.startswith(b'\r\nBar Tender Format File\r\n'))
    start = raw.index(b'\x1a', 0, 8192)
    identifier = b'Document: CompatibleVersion=' + version + b'; ArchiveVersion=' + str(archive).encode('ascii')
    _check(identifier in raw[:start].splitlines())
    _check(struct.unpack_from('<4I', raw, start+1) == (archive, 2, 0, archive))
    _check(raw[start+25:start+33] == EMPTY + bytes(4))
    pos = start + 33
    for _ in range(2):
        n, = struct.unpack_from('<I', raw, pos)
        pos += 4
        _check(33 <= n <= MAX_FILE and pos + n <= len(raw))
        _check(raw[pos:pos+8] == b'\x89PNG\r\n\x1a\n' and raw[pos+n-8:pos+n] == b'IEND\xaeB\x60\x82')
        pos += n
    _check(raw[pos:pos+2] == b'\x00\x01')
    pos += 2
    stream = zlib.decompressobj()
    data = stream.decompress(raw[pos:], MAX_BODY+1)
    _check(len(data) <= MAX_BODY and stream.eof and not stream.unused_data and not stream.unconsumed_tail)
    _check(data.startswith(_tag('BarTender') + _tag('idbtlf')))
    return raw[:pos], data


@dataclass(frozen=True)
class Item:
    name: str
    kind: str
    x: int
    y: int
    w: int
    h: int
    stroke: int = 0
    value: str = ''
    bold: bool = False
    coords: tuple[int, ...] = ()

    def rect(self):
        # Only the observed counterclockwise text orientation is supported.
        return self.x, self.y - self.h if self.kind == 'text' else self.y, self.w, self.h

    def element(self):
        x, y, w, h = self.rect()
        d = dict(id=self.name, type=self.kind)
        if self.kind == 'text':
            d.update(text=self.value, field='', review_source='btw', review_confirmed=False,
                     rotation=270, font_name='Noto Sans CJK KR', font_size=12,
                     align='left', fit_text_to_box=True, bold=self.bold)
        else:
            # A frame may follow text in the archive. Its transparent interior
            # must not intercept double-clicks intended for text inside it.
            d.update(stroke_width=round(self.stroke*MM, 2), arrange="behind")
            # Designer lines use the centre of a box at least 1 mm wide.
            if self.kind == 'line' and w == 0:
                d.update(rotation=90)
                x, w = x - 0.5/MM, 1/MM
            elif self.kind == 'line':
                y, h = y - 0.5/MM, 1/MM
        d.update(x=round(x*MM, 3), y=round(y*MM, 3),
                 width=round(w*MM, 3), height=round(h*MM, 3))
        return d


def _name(data, pos):
    name, p = _string(data, pos)
    _check(name.strip() and data[p+16:p+18] == b'\xff\xff')
    return name, p + 18


def _read_text(data, pos, start, x, y):
    # A single saved, short UTF-16 value. Reject multi-source and unfamiliar layouts.
    name, p = _name(data, pos)
    _check(data[p:p+13] == b'\0' + EMPTY + bytes(4) + b'\x01\x00\x03\x80')
    p += 1216
    _check(data[p-40:p] == _tag('(???) ???-????') + EMPTY + b'\xff'*4)
    value, end = _string(data, p)
    _check(value.strip() and '{' not in value and '}' not in value)
    _check(data[end:end+5] == b'\x01'+EMPTY)
    size, _, _, angle, orientation, weight = struct.unpack_from('<6i', data, end+147)
    scale, = struct.unpack_from('<i', data, end+252)
    _check(-4000 <= size <= -60 and angle == orientation == 900 and 10 <= scale <= 5000)
    # The nested text frame carries its own translated reference point.
    frame = end + 308
    fx, fy, a, b, c = struct.unpack_from('<5i', data, frame)
    _check((a,b,c) == (0,0,1) and abs(x-fx) <= 2000 and abs(y-fy) <= 2000)
    label, p = _string(data, frame+20)
    _check(label == 'Box Options')
    _, p = _name(data, p+41)
    _check(data[p:p+8] == bytes(4)+b'\xff'*4)
    # Font metrics differ between engines. Estimate the editing box, never
    # replace the original font record with these dimensions.
    em = -size * 1000 / 1440
    advance = sum(1 if ord(ch) >= 256 else 0.56 if ch != ' ' else 0.32 for ch in value)
    width, height = round(em), max(40, round(advance * em * scale / 1000))
    return Item(name, 'text', x, y, width, height, value=value, bold=weight >= 600,
                coords=(start, frame)), p+8


def _read_item(data, start, cls):
    x, y, z1, z2, mode = struct.unpack_from('<5i', data, start)
    _check(z1 == z2 == 0)
    field, pos = _string(data, start+20)
    if cls == b'TextData':
        _check(mode == 1 and field in ('DataSource', 'Root.MasterSelectedObject.DataSourceGeneral.DataSource'))
        return _read_text(data, pos+41, start, x, y)
    name, p = _name(data, pos+41)
    if cls == b'BoxData':
        _check(field == 'Box Options' and mode == 0)
        h, w, pen = struct.unpack_from('<3i', data, p)
        _check(w >= 40 and h >= 40 and 0 < pen <= 100*256 and pen % 256 == 0)
        return Item(name, 'box', x, y, w, h, pen//256), p+82
    _check(field == 'Line Options' and mode in (0, 3))
    length, x1, y1, x2, y2, _, stroke = struct.unpack_from('<7i', data, p)
    _check(1 <= stroke <= 100 and (x1 == x2) != (y1 == y2) and (x1 == x2) == (mode == 3))
    _check(abs(x1-x2)+abs(y1-y2) == length >= 40)
    _check(abs(2*x-x1-x2) <= 1 and abs(2*y-y1-y2) <= 1)
    return Item(name, 'line', min(x1,x2), min(y1,y2), abs(x1-x2), abs(y1-y2), stroke), p+67


def _objects(data):
    # Deserialize sequentially. Unknown classes, extra templates and inconsistent
    # object totals are not eligible for partial conversion.
    first = _definition(b'TextData')
    _check(data.count(first) == 1)
    pos = data.index(first)
    _check(pos > 32 and data[pos-19:pos-2] == b'\x01\0\0\0' + EMPTY + bytes(4) + b'\x01\x02\0\0\0')
    count, = struct.unpack_from('<H', data, pos-2)
    _check(1 <= count <= 128)
    classes, items = {}, []
    for _ in range(count):
        ref, = struct.unpack_from('<H', data, pos)
        if ref == 65535:
            cls = next((k for k in CLASSES if data.startswith(_definition(k), pos)), None)
            _check(cls and cls not in classes.values())
            pos += len(_definition(cls))
            # The first object's MFC archive ID is one higher than its class.
            classes[len(items)] = cls
        else:
            _check(ref & 0x8000)
            pos += 2
            cls = None
        if cls is None:
            # Repeated objects use a class reference. Resolve its candidate
            # from the property page, then validate against the ID list below.
            page, _ = _string(data, pos+20)
            cls = {'Line Options': b'LineData', 'Box Options': b'BoxData'}.get(page, b'TextData')
            _check(cls in classes.values())
        obj, pos = _read_item(data, pos, cls)
        items.append((obj, cls, ref))
    _check(struct.unpack_from('<H', data, pos)[0] == count)
    ids = struct.unpack_from(f'<{count}H', data, pos+2)
    _check(len(set(ids)) == count and min(ids) > 1)
    _check(data.startswith(_definition(b'BackgroundData'), pos + 2 + 2*count + 32))
    _check(data.count(_definition(b'BackgroundData')) == 1)
    for i, (_, cls, ref) in enumerate(items):
        if ref != 65535:
            _check(any(k < i and typ == cls and ids[k]-1 == ref-32768 for k,typ in classes.items()))
    return tuple(obj for obj,_,_ in items)


@dataclass(frozen=True)
class Document:
    prefix: bytes
    body: bytes
    width: int
    height: int
    items: tuple[Item, ...]

    def _element(self, item):
        d = item.element()
        if item.kind == 'text':
            # Keep approximated text boxes off grid lines, even when a native
            # reference point sits on a cell edge. Native coordinates stay intact.
            left, top, w, h = item.rect()
            right, bottom = left+w, top+h
            cx, cy = left+w/2, top+h/2
            for edge in self.items:
                if edge.kind == 'text':
                    continue
                gap = edge.stroke // 2 + 2
                if edge.x <= cx <= edge.x+edge.w:
                    for v in (edge.y, edge.y+edge.h):
                        if v < cy:
                            top = max(top, v+gap)
                        else:
                            bottom = min(bottom, v-gap)
                if edge.y <= cy <= edge.y+edge.h:
                    for u in (edge.x, edge.x+edge.w):
                        if u < cx:
                            left = max(left, u+gap)
                        else:
                            right = min(right, u-gap)
            if right-left >= 40 and bottom-top >= 40:
                d.update(x=round(left*MM, 3), y=round(top*MM, 3),
                         width=round((right-left)*MM, 3), height=round((bottom-top)*MM, 3))
        return d

    def template(self):
        return dict(version=1, label=dict(width_mm=round(self.width*MM, 3), height_mm=round(self.height*MM, 3)),
                    elements=[self._element(it) for it in self.items])

    def move(self, name, x_mm, y_mm):
        it = next((i for i in self.items if i.name == name and i.kind == 'text'), None)
        if it is None or not all(math.isfinite(v) and 0 <= v <= 1000 for v in (x_mm,y_mm)):
            raise ValueError('문자 개체와 X·Y 좌표를 확인하세요.')
        x, y = round(x_mm/MM), round(y_mm/MM)
        if x+it.w > self.width or y < it.h:
            raise ValueError('문자 영역이 도안 밖으로 나갑니다. 위치를 조정하세요.')
        body = bytearray(self.body)
        for offset in it.coords:
            u, v = struct.unpack_from('<ii', self.body, offset)
            struct.pack_into('<ii', body, offset, u+x-it.x, v+y-it.y)
        updated = _document(self.prefix, bytes(body))
        for a, b in zip(self.items,updated.items,strict=True):
            if a == it:
                _check((b.x,b.y,b.name,b.value) == (x,y,name,it.value))
            else:
                _check(a == b)
        return updated


def _document(prefix, body):
    marker = _tag('BackgroundPicturePage')
    _check(body.count(marker) == 1)
    page = body.index(marker)-87
    _check(page > 0)
    paper_w,paper_h,_,_,_,left,right,w,h,cols,rows = struct.unpack_from('<11i', body, page)
    _check(400 <= w <= 38000 and 400 <= h <= 38000 and rows == cols == 1)
    _check(left >= 0 and right >= 0 and w+left+right == paper_w and h == paper_h)
    items = _objects(body)
    _check(len({it.name for it in items}) == len(items))
    for it in items:
        x,y,dw,dh = it.rect()
        _check(0 <= x <= x+dw <= w and 0 <= y <= y+dh <= h)
        if it.kind == 'line':
            _check((it.w or 20 <= x <= w-20) and (it.h or 20 <= y <= h-20))
    return Document(prefix, body, w, h, items)


def parse(raw: bytes) -> Document:
    try:
        return _document(*_unpack(raw))
    except (ValueError, struct.error, IndexError, zlib.error) as exc:
        raise ValueError(ERROR) from exc


def read_document(path: Path) -> Document:
    if path.suffix.lower() != '.btw':
        raise ValueError('BarTender 도안(.btw)을 선택하세요.')
    with path.open('rb') as f:
        return parse(f.read(MAX_FILE+1))


def save_new(doc: Document, path: Path):
    if path.suffix.lower() == '.btw':
        # Retain preview and all unknown bytes. This is a position-only TEST
        # file. The saved thumbnail still depicts the original until re-saved.
        payload = doc.prefix + zlib.compress(doc.body)
        _check(parse(payload) == doc)
    elif path.suffix.lower() == '.cllabel':
        payload = json.dumps(doc.template(), ensure_ascii=False, indent=2).encode('utf8')
    else:
        raise ValueError('새 .btw 또는 .cllabel 파일 이름을 지정하세요.')
    with path.open('xb') as out:
        out.write(payload)
    if path.read_bytes() != payload:
        raise OSError('복사본 대조 실패. 이 파일을 사용하지 마세요.')
