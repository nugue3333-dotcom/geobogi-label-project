"""Optional saved text suggestions. Never evaluate fields or assign them to objects."""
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
