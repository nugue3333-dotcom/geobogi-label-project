"""Read the length-prefixed color preview and paper mask in supported BTW files."""
from io import BytesIO
from pathlib import Path
import re
import struct
import zlib
from typing import BinaryIO

from PIL import Image, ImageOps


_ERROR = (
    "이 BarTender 도안에서 지원하는 미리보기를 읽을 수 없습니다. "
    "BarTender에서 라벨 한 장을 PNG로 내보낸 후 다시 선택하세요."
)


def _read_preview_png(source: BinaryIO) -> Image.Image:
    size = int.from_bytes(source.read(4), "little")
    if not 33 <= size <= 16 * 1024 * 1024:
        raise ValueError(_ERROR)
    data = source.read(size)
    if len(data) != size or not data.endswith(b'\x00\x00\x00\x00IEND\xaeB\x60\x82'):
        raise ValueError(_ERROR)
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        if image.width * image.height > 8_000_000:
            raise ValueError(_ERROR)
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError(_ERROR)
        image.verify()
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        return image.copy()


def has_alternate_preview(path: Path) -> bool:
    """Only offer OCR for an unfamiliar archive with a matching, intact preview.

    A rejected known archive can contain stale or conflicting barcode data.
    Opening one in the editor must still report the original decoding error.
    """
    if path.suffix.lower() != ".btw":
        return False
    try:
        with path.open("rb") as source:
            header = source.read(4096)
            before, separator, payload = header.partition(b"\x1a")
            found = re.findall(rb"^Document: CompatibleVersion=[^;\r\n]+; ArchiveVersion=(\d{1,9})\r?$",
                               before, re.MULTILINE)
            if not separator or len(found) != 1 or len(payload) < 16:
                return False
            version = int(found[0])
            if version in {0, 88734, 113002} or any(
                int.from_bytes(payload[p:p+4], "little") != version for p in (0, 12)
            ):
                return False
            source.seek(0)
            image = read_preview_stream(source)
            return min(image.size) >= 24 and image.convert("L").getextrema()[0] < 200
    except (OSError, ValueError):
        return False


def read_bartender_preview(path: Path) -> Image.Image:
    """Return paper pixels only. Never load commands, fields or external data."""
    with path.open("rb") as source:
        return read_preview_stream(source)


def read_preview_stream(source: BinaryIO) -> Image.Image:
    header = source.read(4096)
    end = header.find(b"\x1a")
    if not header.startswith(b"\r\nBar Tender Format File\r\n") or end < 0:
        raise ValueError(_ERROR)
    if header[end+5:end+9] != b"\x02\x00\x00\x00":
        raise ValueError(_ERROR)
    source.seek(end + 25)
    if source.read(3) != b"\xff\xfe\xff":
        raise ValueError(_ERROR)
    code = source.read(1)
    if not code:
        raise ValueError(_ERROR)
    units = code[0]
    if units == 255:
        length = source.read(2)
        units = int.from_bytes(length, "little")
        if len(length) != 2 or not 255 <= units <= 4096:
            raise ValueError(_ERROR)
    label = source.read(units * 2)
    if len(label) != units * 2:
        raise ValueError(_ERROR)
    label.decode("utf-16-le")
    marker = source.read(4)
    legacy = header[end+1:end+5] == struct.pack("<I", 88634)
    if units or legacy:
        if (not legacy or header[end+1:end+17] != struct.pack("<4I", 88634, 2, 0, 88634)
                or re.findall(rb"^Document: ([^\r\n]+)", header[:end], re.M)
                != [b"CompatibleVersion=10.1; ArchiveVersion=88634"]
                or marker not in (bytes(4), struct.pack("<I", 1))):
            raise ValueError(_ERROR)
    elif marker != bytes(4):
        raise ValueError(_ERROR)
    try:
        picture = _read_preview_png(source)
        mask = _read_preview_png(source)
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(_ERROR) from exc
    if legacy:
        # Only allow a reference after checking the complete bounded envelope.
        remaining = 16 * 1024 * 1024 - source.tell()
        if remaining < 3 or source.read(2) != b"\x00\x01":
            raise ValueError(_ERROR)
        stream = zlib.decompressobj()
        try:
            body = stream.decompress(source.read(remaining - 1), 4 * 1024 * 1024 + 1)
        except zlib.error as exc:
            raise ValueError(_ERROR) from exc
        from .bartender_document import _tag
        if (not stream.eof or stream.unused_data or stream.unconsumed_tail or source.read(1)
                or len(body) > 4 * 1024 * 1024
                or not body.startswith(_tag("BarTender") + _tag("idbtlf"))
                or body.count(_tag("BackgroundPicturePage")) != 1):
            raise ValueError(_ERROR)
    if picture.mode not in ("RGB", "RGBA") or mask.mode not in ("P", "L", "1") or picture.size != mask.size:
        raise ValueError(_ERROR)
    colors = mask.convert("RGB").getcolors(2)
    if not colors or any(color not in ((0, 0, 0), (255, 255, 255)) for _, color in colors):
        raise ValueError(_ERROR)
    paper = ImageOps.invert(mask.convert("L"))
    bounds = paper.getbbox()
    if not bounds:
        raise ValueError(_ERROR)
    result = Image.new("RGB", picture.size, "white")
    result.paste(picture.convert("RGB"), mask=paper)
    result = result.crop(bounds)
    if legacy:
        # Only suggest a size for a complete rectangular sheet with no gaps.
        offset = body.index(_tag("BackgroundPicturePage")) - 87
        if offset >= 0:
            pw, ph, _, top, bottom, left, right, w, h, rows, cols = struct.unpack_from("<11i", body, offset)
            if (min(top, bottom, left, right) >= 0 and 1 <= rows <= 100 and 1 <= cols <= 100
                    and 400 <= w <= 38000 and 400 <= h <= 38000
                    and w * cols + left + right == pw and h * rows + top + bottom == ph
                    and abs(result.width * h / (result.height * w) - 1) < .01):
                result.info["sheet_cell_mm"] = (round(w*.0254, 3), round(h*.0254, 3))
    return result
