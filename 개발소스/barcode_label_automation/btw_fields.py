"""Bounded local object import and optional saved text suggestions."""
from io import BytesIO
from pathlib import Path
import re
import struct
import zlib

from PIL import Image

from .bartender_document import EMPTY, MAX_BODY, MAX_FILE, _definition, _tag
from .bartender_preview import read_preview_stream
from .btw_snapshot import VALUE, _value


# 9.4 uses a 16-byte identifier. In 10.1 sample archives the extra empty
# string between the format mask and the cache separator is absent.
_94 = EMPTY + b"\x01\0\0\0\x01" + b"\xff" * 4 + EMPTY * 2
_101 = _tag("(???) ???-????") + b"\xff" * 4
_END = _definition(b"BackgroundData")


def _body(raw: bytes):
    end = raw.index(b"\x1a", 0, 4096)
    archive, = struct.unpack_from("<I", raw, end + 1)
    # Validate both PNGs, document version, prefix and complete compressed body,
    # even for 2016 documents whose preview can otherwise be read in isolation.
    read_preview_stream(BytesIO(raw), reference_only=archive != 88634)
    pos = end + 28
    units = raw[pos]
    pos += 1
    if units == 255:
        units, = struct.unpack_from("<H", raw, pos)
        pos += 2
    pos += 2 * units + 4
    for _ in range(2):
        pos += 4 + struct.unpack_from("<I", raw, pos)[0]
    if archive == 88411:
        pos += 4
    stream = zlib.decompressobj()
    body = stream.decompress(raw[pos+2:], MAX_BODY + 1)
    if (not stream.eof or stream.unused_data or stream.unconsumed_tail or
            len(body) > MAX_BODY or body.count(_END) != 1):
        raise ValueError
    return archive, body[:body.index(_END)]


def _candidate(data, start, archive):
    first, pos = _value(data, start)
    if data[pos] == 1:
        # An active field may contain a field name followed by its cached
        # display value. Use the first string only for a standalone literal.
        if data.startswith(EMPTY, pos + 1):
            return first
        return _value(data, pos + 1)[0]
    if archive in (88731, 88732, 88733, 88734) and data.startswith(EMPTY[:3], pos):
        # Named data source record. The two identifiers precede its display
        # value. Reject shorter lookalikes and incomplete records.
        _, pos = _value(data, pos)
        value, pos = _value(data, pos)
        if not data.startswith(EMPTY, pos):
            return None
        pos += len(EMPTY)
        for _ in range(2):
            if data.startswith(EMPTY, pos):
                pos += len(EMPTY)
            else:
                flag, pos = _value(data, pos)
                if len(flag) != 1:
                    return None
        if data.startswith(EMPTY + b"\xff", pos):
            return value
    return None


def saved_fields(path: Path) -> list[dict]:
    """Return deduplicated, unverified text for explicit user selection only."""
    if path.suffix.casefold() != ".btw":
        return []
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_FILE + 1)
        if len(raw) > MAX_FILE:
            return []
        archive, data = _body(raw)
    except (OSError, ValueError, IndexError, struct.error, zlib.error, Image.DecompressionBombError):
        return []
    marker = re.escape(_101 if archive == 88624 else VALUE)
    if archive == 88411:
        marker = re.escape(_94) + b".{16}" + re.escape(b"\xff" * 4)
    texts = {}
    for index, match in enumerate(re.finditer(marker, data, re.DOTALL)):
        if index >= 4096 or len(texts) >= 512:
            break
        try:
            value = _candidate(data, match.end(), archive)
        except (ValueError, IndexError, struct.error):
            continue
        if value and value != "Sample Text":
            texts[value] = None
    return [{"type": "text", "text": text} for text in texts]


def _object_headers(data, archive):
    """Only known page/name layouts. Include frames as record boundaries."""
    gap = 32 if archive == 88411 else 40 if archive in (88624, 88634) else 41
    pages = re.compile(re.escape(EMPTY[:3]) + b'.(?:R\x00o\x00o\x00t\x00|D\x00a\x00t\x00a\x00|L\x00i\x00n\x00e\x00|B\x00o\x00x\x00|P\x00i\x00c\x00)', re.S)
    headers = []
    for index, match in enumerate(pages.finditer(data)):
        if index >= 4096 or len(headers) >= 1024:
            return []
        pos = match.start()
        if pos < 22:
            continue
        try:
            page, p = _value(data, pos)
            if not (page.startswith("Root.") or page in ("DataSource", "Line Options", "Box Options", "Picture Options")):
                continue
            name, end = _value(data, p + gap)
            end += 2 if gap == 32 else 18
            if data[end-2:end] != b"\xff\xff":
                continue
            x, y, _, _, angle = struct.unpack_from("<5i", data, pos-20)
            anchor, = struct.unpack_from("<I", data, p + (9 if gap == 32 else gap-22))
            headers.append((pos, end, name, x, y, angle, anchor))
        except (ValueError, IndexError, struct.error):
            continue
    return headers


def _literal(block, version):
    """Accept one active literal only. Never substitute DB names, cached columns or concatenations."""
    marker = re.escape(_101 if version == 88624 else VALUE)
    if version == 88411:
        marker = re.escape(_94) + b".{16}" + re.escape(b"\xff" * 4)
    matches = re.finditer(marker, block, re.S)
    hit = next(matches, None)
    if not hit or next(matches, None):
        return
    value, end = _value(block, hit.end())
    if value != "Sample Text" and block.startswith(b"\x01" + EMPTY, end):
        return value


def _direct_items(data, version, label):
    from . import label_designer_app as ui
    from .bartender_document import MM
    from .btw_snapshot import BOX, _photo
    headers = _object_headers(data, version)
    w, h = (float(label[key]) for key in ("width_mm", "height_mm"))
    pictures = 0
    for i, (pos, start, name, x, y, angle, anchor) in enumerate(headers):
        # 9.4 starts with prototype objects. Only class references are instances.
        if version == 88411 and data[pos-21] != 0x80:
            continue
        stop = headers[i+1][0] if i+1 < len(headers) else len(data)
        if not (start < stop and angle in range(4) and 0 <= x*MM <= w and 0 <= y*MM <= h):
            continue
        try:
            if re.fullmatch(r"Line [0-9]+", name) and stop-start >= 28:
                row = struct.unpack_from("<7i", data, start)
                length, x1, y1, x2, y2, _, pen = row
                if version == 88411:
                    length, pen, _, x1, y1, x2, y2 = row
                if ((x1 == x2) == (y1 == y2) or abs(abs(x2-x1)+abs(y2-y1)-length) > 1
                        or length < 40 or not 1 <= pen <= 80 or min(x1,x2,y1,y2) < 0
                        or max(x1,x2)*MM > w+.05 or max(y1,y2)*MM > h+.05):
                    continue
                el = ui._element("line", "", min(x1,x2)*MM, min(y1,y2)*MM,
                                 max(pen, abs(x1-x2))*MM, max(pen, abs(y1-y2))*MM)
                el.update(stroke_width=round(pen*MM, 2), arrange="behind", rotation=90 if x1==x2 else 0)
                yield el
                continue
            if angle or anchor > 8:
                continue
            if (re.fullmatch(r"Picture [0-9]+", name) and pictures < 3
                    and data.startswith(BOX, stop) and stop-start <= 2000000):
                width, height = struct.unpack_from("<2i", data, start)
                if not (40 <= width <= w/MM and 40 <= height <= h/MM):
                    continue
                el = _photo(data, start, stop)
                width, height = width*MM, height*MM
                pictures += 1
            elif re.fullmatch(r"Text [0-9]+", name) and stop-start < 65536:
                value = _literal(data[start:stop], version)
                if not value:
                    continue
                size, bold = 10, False
                if data.startswith(BOX, stop) and stop-start >= 181:
                    pt, _, _, _, _, weight = struct.unpack_from("<6i", data, stop-(177 if version==88624 else 181))
                    if -1440 <= pt <= -80:
                        size, bold = round(-pt/20), weight >= 600
                rows = value.splitlines()
                units = max(sum(1 if ord(c)>255 else .56 for c in row) for row in rows)
                width, height = max(2, units*size*.353+1), max(1, len(rows)*size*.42)
                el = dict(type="multiline_text" if len(rows)>1 else "text", text=value,
                          font_size=size, bold=bold, fit_text_to_box=True, review_source="btw",
                          review_confirmed=False, align=("left","center","right")[anchor%3])
            else:
                continue
            left, top = max(0, x*MM-width*(anchor%3)/2), max(0, y*MM-height*(anchor//3)/2)
            if min(w-left,h-top) < 1:
                continue
            el.update(x=round(left,3), y=round(top,3), width=round(min(w-left,width),3),
                      height=round(min(h-top,height),3))
            yield el
        except (OSError, ValueError, IndexError, struct.error, Image.DecompressionBombError):
            continue


def read_draft(path, image):
    """Read a local draft without COM, OCR, scripts or external data connections."""
    from . import btw_edit, label_designer_app as ui
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_FILE + 1)
        if len(raw) > MAX_FILE:
            return
        version, data = _body(raw)
        if version not in (88411, 88624, 88634, 88731, 88732, 88733, 88734):
            return
        original = read_preview_stream(BytesIO(raw), reference_only=version != 88634)
        if (original.info.get("btw_size_hint") != image.info.get("btw_size_hint")
                or original.size != image.size or original.tobytes() != image.tobytes()):
            return
        draft = ui.default_template(*image.info["btw_size_hint"])
        label = draft["label"]
        items = list(_direct_items(data, version, label))
        if len(items) > 250:
            return
        # Never manufacture a barcode from a partial literal, AI or field name.
        symbols = [el for el, _ in btw_edit._symbols(image, label)]
        if not symbols and not any(e["type"] != "line" for e in items):
            return
        label["btw_proof"] = btw_edit.proof(image)
        draft["elements"] = items + symbols
        return ui.normalize_template(draft)
    except (OSError, ValueError, IndexError, struct.error, zlib.error, Image.DecompressionBombError):
        return
