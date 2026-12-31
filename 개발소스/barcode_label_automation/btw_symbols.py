"""Structural barcode hints from validated BTW archives, never print data.

Positions reference the object's anchor, which may include human-readable
text. Neither the class nor a saved field establishes the encoded payload.
"""
from io import BytesIO
from pathlib import Path
import re
import struct
import zlib

from PIL import Image

from .bartender_document import EMPTY, MAX_FILE, MM, _definition, _string, _tag
from .bartender_preview import read_preview_stream
from .btw_fields import _94, _body, _candidate
from .btw_snapshot import ROOT

_TYPES = {
    b'BcC39FullAsciiData': 'code39extended', b'BcC39RegularData': 'code39',
    b'BcC128Data': 'code128', b'BcI25Data': 'itf', b'BcPdf417Data': 'pdf417',
    b'BcMicroPdf417Data': 'micropdf417', b'BcUCCEAN128Data': 'gs1_128',
    b'BcMaxicodeData': 'maxicode', b'BcZipData': 'postnet',
}
_ROOT94 = struct.pack('<II', 1, 1) + b'\xff\xff' + EMPTY + bytes(4) + b'\xff\xff'
_CLASS = re.compile(rb'\xff\xff\x01\x00.\x00([a-zA-Z0-9_]{1,56}?Data)', re.S)
_COORDS = re.compile(rb'(?=.{8}[\x00-\x02]\x00{3}[\x00-\x02]\x00{3}[\x00-\x03]\x00{3}\xff\xfe\xff)', re.S)
_VALUE94 = re.compile(re.escape(_94) + b'.{16}' + b'\xff'*4, re.S)
_DEFAULT = re.compile(r'Bar ?Code ?[0-9]+', re.I)
_FRAME = _tag('Box Options')


def _section(d, legacy):
    marker = _ROOT94 if legacy else ROOT
    if d.count(marker) == 1:
        return d.index(marker) + len(marker)
    # A 9.4 file with an external source can end its header in a filename.
    # Accept only an explicit first barcode class following a single count.
    if legacy:
        for name in _TYPES:
            pos = d.find(_definition(name))
            if pos >= 8 and d[pos-8:pos-2] == b'\x01\x00\x00\x00\xff\xff':
                return pos-2
    raise ValueError


def _header(d, p, version):
    _, pos = _string(d, p+20)
    if not d.startswith(EMPTY[:3], pos):
        raise ValueError
    units = d[pos+3]
    if units == 255:
        units, = struct.unpack_from('<H', d, pos+4)
        if not 255 <= units <= 4096:
            raise ValueError
        pos += 2
    legacy = version == 88411
    pos += units*2 + (32 if legacy else 40 if version < 88700 else 41)
    anchor = d[pos-(23 if legacy else 22)]
    name, end = _string(d, pos)
    check = end if legacy else end+16
    if not name or anchor > 8 or d[check:check+2] != b'\xff\xff':
        raise ValueError
    return name, end, anchor


def _cache(d, start, stop):
    # Only single-line provisional candidates, never copied into 'text'.
    parts = []
    record = d[start:stop]
    for m in _VALUE94.finditer(record):
        try:
            value = _candidate(record, m.end(), 88411)
        except (ValueError, IndexError, struct.error):
            return ''
        if not value or not value.isascii() or not value.isprintable() or len(parts) >= 4:
            return ''
        parts.append(value)
    result = ''.join(parts)
    return result if len(result) <= 128 else ''


def _records(version, d, size, *, recovery=False):
    legacy = version == 88411
    section = _section(d, legacy)
    n, = struct.unpack_from('<H', d, section)
    if not 1 <= n <= 512:
        return []
    definitions = {}
    for match in _CLASS.finditer(d):
        key = match.group(1)
        if d.startswith(_definition(key), match.start()):
            definitions[match.end()] = key
    items = []
    for m in _COORDS.finditer(d, section+2):
        p = m.start()
        cls = definitions.get(p)
        if not cls and not 128 <= d[p-1] <= 130:
            continue
        try:
            name, end, anchor = _header(d, p, version)
        except (ValueError, IndexError, struct.error):
            continue
        items.append((p, cls, name, end, anchor))
        if len(items) > n:
            return []
    if len(items) != n:
        return []
    width, height = size
    hints = []
    if recovery:
        from .btw_recovery import field_pool
        shared = field_pool(d)
    linear = set()
    prototype = legacy and _definition(b'BcC39FullAsciiData') in d[:section]
    for j, (p, cls, name, end, anchor) in enumerate(items):
        stop = items[j+1][0] if j+1 < len(items) else len(d)
        kind = _TYPES.get(cls)
        if kind and kind not in ('pdf417', 'maxicode', 'micropdf417'):
            linear.add(kind)
        if cls is None:
            # Do not classify a renamed text object by name alone. Observed
            # newer barcode records have two tightly spaced nested frames.
            if not legacy:
                frame = d.find(_FRAME, end, stop)
                if (frame < 0 or d.count(_FRAME, end, stop) != 2
                        or not d.startswith(_FRAME, frame+(159 if version < 88700 else 160))):
                    continue
            elif not _DEFAULT.fullmatch(name) or stop-end < 400:
                continue
            if len(linear) == 1:
                kind = next(iter(linear))
            elif not linear and prototype:
                kind = 'code39extended'
            else:
                continue
        if not kind or stop-end < 400:
            continue
        x, y, horizontal, vertical, turn = struct.unpack_from('<5i', d, p)
        x_mm = (x*MM, width/2+x*MM, width-x*MM)[horizontal]
        y_mm = (y*MM, height/2+y*MM, height-y*MM)[vertical]
        if not (-1 <= x_mm <= width+1 and -1 <= y_mm <= height+1):
            continue
        candidate = ''
        if legacy and kind in ('code39extended', 'code39', 'code128', 'itf'):
            candidate = _cache(d, end, stop)
        hints.append(dict(barcode_type=kind, x_mm=round(x_mm, 3), y_mm=round(y_mm, 3),
                          anchor=anchor, rotation=(-90*turn) % 360, text='', candidate=candidate))
        if recovery:
            hints[-1].update(local=field_pool(d[end:stop]), shared=shared)
            if kind == "pdf417" and version == 88634 and stop-end < 150000:
                from .btw_pdf_grid import wanted, getnamed
                hints[-1]["pdf_suggestion"] = wanted(getnamed(d), d[end:stop])
            if legacy and kind == "code128" and d.startswith(b"\xff\xff\x01"+_tag("Share Name"),end):
                hints[-1]["shared_name"] = True
    return hints


def symbol_hints(path: Path, *, recovery=False) -> list[dict]:
    """Return the recognized structural inventory, excluding default prototypes."""
    if path.suffix.lower() != '.btw':
        return []
    try:
        with path.open('rb') as stream:
            raw = stream.read(MAX_FILE+1)
        if len(raw) > MAX_FILE:
            return []
        version, d = _body(raw)
        picture = read_preview_stream(BytesIO(raw), reference_only=version != 88634)
        size = picture.info.get('btw_size_hint')
        return _records(version, d, size, recovery=recovery) if size else []
    except (OSError, ValueError, IndexError, struct.error, zlib.error, Image.DecompressionBombError):
        return []
