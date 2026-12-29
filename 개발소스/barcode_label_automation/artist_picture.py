"""Portable artwork for Label Artist copies, without external directory lookups."""
from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path, PureWindowsPath
import stat

from PIL import Image

MAX_BITMAP_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 4_000_000
MAX_ENCODED = 2_000_000


def _image(payload: bytes, kind: str) -> Image.Image:
    with Image.open(BytesIO(payload), formats=[kind]) as source:
        if source.width * source.height > MAX_PIXELS or max(source.size) > 8192:
            raise ValueError("로고의 해상도를 줄여 주세요.")
        if getattr(source, "n_frames", 1) != 1:
            raise ValueError("여러 장인 이미지는 사용할 수 없습니다.")
        return source.convert("RGBA")


def read_sibling(directory: Path, name: str) -> str:
    """Keep only pixels from a regular BMP in the directory the user opened.

    Do not resolve the vendor's stored directory, a UNC path, or a shortcut.
    Re-encode once, so changing the external picture cannot change a reprint.
    """
    if (not name or name != PureWindowsPath(name).name or name != Path(name).name
            or ":" in name or not name.casefold().endswith(".bmp")):
        raise ValueError("올바른 BMP 로고 파일 이름이 필요합니다.")
    location = directory / name
    try:
        info = location.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BITMAP_BYTES
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("같은 폴더의 8MB 이하 일반 BMP 파일이 필요합니다.")
        with location.open("rb") as stream:
            payload = stream.read(MAX_BITMAP_BYTES+1)
        if len(payload) != info.st_size or not payload.startswith(b"BM"):
            raise ValueError("올바른 BMP 그림 파일이 필요합니다.")
        image = _image(payload, "BMP")
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError(f"라벨과 같은 폴더에 원본 그림 ‘{name}’을 넣고 다시 여세요. "
                         f"그림을 확인할 수 없어 도안을 열지 않았습니다.\n{exc}") from exc
    return _encode(image, name)


def read_embedded(payload: bytes, kind: str) -> str:
    """Decode a single bounded frame. Do not load artwork by its historical path."""
    if kind not in ("GIF", "PNG") or not 0 < len(payload) <= MAX_BITMAP_BYTES:
        raise ValueError("지원하지 않는 내장 그림입니다.")
    if kind == "GIF" and not payload.endswith(b";"):
        raise ValueError("GIF 그림의 끝을 찾을 수 없습니다.")
    if kind == "PNG" and not payload.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"):
        raise ValueError("PNG 그림의 끝을 찾을 수 없습니다.")
    try:
        if kind == "PNG":
            with Image.open(BytesIO(payload), formats=["PNG"]) as source:
                source.verify()
        image = _image(payload, kind)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("내장 그림을 확인할 수 없습니다.") from exc
    # The 2.3 importer targets opaque white label stock. Preserve the source
    # archive but remove hidden RGB from transparent pixels before resampling,
    # including when an edited copy is printed by older desktop versions.
    if image.getchannel("A").getextrema()[0] < 255:
        paper = Image.new("RGBA", image.size, "white")
        paper.alpha_composite(image)
        image = paper
    return _encode(image, kind)


def _encode(image: Image.Image, name: str) -> str:
    buffer = BytesIO()
    # Exclude paths, profiles, and unrelated input metadata from the label.
    image.info.clear()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    if len(encoded) > MAX_ENCODED:
        raise ValueError(f"그림 ‘{name}’의 크기를 줄여 주세요.")
    return encoded


def decode_picture(value: object) -> Image.Image:
    if not isinstance(value, str) or not 0 < len(value) <= MAX_ENCODED:
        raise ValueError("도안에 저장된 로고의 크기가 올바르지 않습니다.")
    try:
        return _image(base64.b64decode(value, validate=True), "PNG")
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("도안에 저장된 로고를 읽을 수 없습니다. 원본 도안을 확인하세요.") from exc
