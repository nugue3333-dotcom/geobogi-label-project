"""Read the length-prefixed color preview and paper mask in supported BTW files."""
from io import BytesIO
from pathlib import Path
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
        image.verify()
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        return image.copy()


def read_bartender_preview(path: Path) -> Image.Image:
    """Return paper pixels only. Never load commands, fields or external data."""
    with path.open("rb") as source:
        return read_preview_stream(source)


def read_preview_stream(source: BinaryIO) -> Image.Image:
    header = source.read(4096)
    end = header.find(b"\x1a")
    if not header.startswith(b"\r\nBar Tender Format File\r\n") or end < 0:
        raise ValueError(_ERROR)
    # Supported prefix has two embedded images and an empty UTF-16 name.
    if header[end+5:end+9] != b"\x02\x00\x00\x00" or header[end+25:end+29] != b"\xff\xfe\xff\x00":
        raise ValueError(_ERROR)
    source.seek(end + 33)
    try:
        picture = _read_preview_png(source)
        mask = _read_preview_png(source)
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(_ERROR) from exc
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
    return result.crop(bounds)
