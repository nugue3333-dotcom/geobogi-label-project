"""Operator-selected marks on a rectified photo. No network or print transport."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps

from . import ai_layout


def source_point(point, display, crop, page, original):
    """Map canvas coordinates through the current zoom crop to source pixels."""
    result = []
    for i, value in enumerate(point):
        fraction = (value - display[i]) / display[i+2]
        if not 0 <= fraction <= 1:
            return None
        result.append(round((crop[i] + fraction * crop[i+2]) * original[i] / page[i]))
    return tuple(result)


def _mark(region):
    import cv2
    import numpy as np
    import zxingcpp

    gray = np.asarray(region.convert("L"))
    threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    ink = gray <= min(165, threshold)
    if np.ptp(gray) < 35 or ink.sum() < 8 or ink.mean() > .92:
        raise ValueError("표시가 불분명합니다. 흰 여백을 조금 포함하세요.")
    binary = Image.fromarray(np.where(ink, 0, 255).astype("uint8"))
    # Also test the actual thresholded mark. Never freeze a readable code as artwork.
    for sample in (region.convert("L"), binary):
        if zxingcpp.read_barcodes(ImageOps.expand(sample, border=24, fill=255)):
            raise ValueError("코드는 그림으로 추가할 수 없습니다. 바코드 위치 대조를 사용하세요.")
    buf = BytesIO()
    binary.save(buf, format="PNG")
    return buf.getvalue()


def _ridge(region, vertical):
    """Locate one continuous rule inside the selected strip, including faint ink."""
    import numpy as np

    rows = np.asarray(region.convert("L"), dtype=float)
    if vertical:
        rows = rows.T
    if rows.shape[0] < 5 or rows.shape[1] < 2 * rows.shape[0]:
        raise ValueError("선을 따라 가늘고 길게, 양쪽 여백을 포함해 선택하세요.")
    contrast = np.median(rows, axis=0) - rows
    score = np.median(contrast, axis=1)
    strong = np.flatnonzero(score >= max(8, .55 * score.max()))
    if (not strong.size or strong[0] == 0 or strong[-1] == len(rows)-1
            or np.any(np.diff(strong) > 1) or (contrast[strong].max(axis=0) >= 6).mean() < .65):
        raise ValueError("연속된 선 한 개를 구분할 수 없습니다. 선택 범위를 조정하세요.")
    return float(strong.mean()) + .5


def select(image, label, items, kind, start, end):
    """Return a new draft list. Until final import, graphics live only in memory."""
    from .label_designer_app import _element, _normalize_element

    x, u = sorted((start[0], end[0]))
    y, v = sorted((start[1], end[1]))
    if not (0 <= x < u <= image.width and 0 <= y < v <= image.height):
        raise ValueError("보정 사진 안에서 영역을 드래그하세요.")
    sx, sy = label["width_mm"]/image.width, label["height_mm"]/image.height
    left, top, w, h = x*sx, y*sy, (u-x)*sx, (v-y)*sy
    region = image.crop((x, y, u, v))
    if kind == "image":
        if min(w, h) < 1 or region.width*region.height > image.width*image.height/4:
            raise ValueError("그림 한 개만 선택하세요. 한 변은 1 mm 이상이어야 합니다.")
        raw = _element("image", "", left, top, w, h)
        raw.update(image_fit="stretch", printable=True)
    elif kind in ("horizontal", "vertical"):
        vertical = kind == "vertical"
        offset = _ridge(region, vertical)
        if vertical:
            left, w = left+offset*sx-.5, 1
        else:
            top, h = top+offset*sy-.5, 1
        if min(w, h) < 1 or left < 0 or top < 0 or left+w > label["width_mm"]+1e-7 or top+h > label["height_mm"]+1e-7:
            raise ValueError("라벨 안쪽의 선을 선택하세요.")
        raw = _element("line", "", left, top, w, h)
        raw.update(rotation=90 if vertical else 0, stroke_width=.18)
    else:
        raise ValueError("복원 종류를 확인하세요.")
    entry = _normalize_element(dict(raw, ai_restored=True))
    for item in items:
        if ai_layout.layout_issues([item, entry]):
            raise ValueError("기존 문자·코드 또는 복원 개체와 겹칩니다. 더 좁게 선택하세요.")
    if kind == "image":
        entry["_restore_png"] = _mark(region)
    # Rotated lines use opaque printer bitmaps. Lay them down before native rules.
    pos = next((i for i, e in enumerate(items) if e.get("ai_restored") and e["type"] == "line"
                and e["rotation"] == 0), len(items)) if kind == "vertical" else len(items)
    return [*items[:pos], entry, *items[pos:]]


def persist(base_dir, photo, items):
    """Save clean local assets after confirmation. Roll back only files we created."""
    directory = Path("assets/images")
    (Path(base_dir) / directory).mkdir(parents=True, exist_ok=True)
    created = []

    def write(prefix, data):
        relative = directory / f"{prefix}_{uuid4().hex}.png"
        path = Path(base_dir) / relative
        with path.open("xb") as stream:
            created.append(path)
            stream.write(data)
        return relative.as_posix()

    try:
        clean = photo.convert("RGB")
        clean.info.clear()
        buf = BytesIO()
        clean.save(buf, format="PNG")
        reference = write("review", buf.getvalue())
        result = []
        for original in items:
            item = original.copy()
            data = item.pop("_restore_png", None)
            if item.get("ai_restored") and item["type"] == "image":
                if not data:
                    raise ValueError("복원할 그림이 없습니다.")
                item["image_path"] = write("mark", data)
            result.append(item)
        return reference, result
    except Exception:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise


def ink_metrics(original, page, label, start, end):
    """Measure visible ink in the same region, not a font name or point size."""
    import cv2
    import numpy as np

    x, u = sorted((start[0], end[0]))
    y, v = sorted((start[1], end[1]))
    if not (0 <= x < u <= original.width and 0 <= y < v <= original.height):
        raise ValueError("글자 한 줄을 여백과 함께 드래그하세요.")

    def measure(source):
        sx, sy = source.width/original.width, source.height/original.height
        box = (round(x*sx), round(y*sy), round(u*sx), round(v*sy))
        gray = np.asarray(source.crop(box).convert("L"))
        if min(gray.shape) < 3 or np.ptp(gray) < 35:
            raise ValueError("양쪽에 글자가 보이는 영역을 선택하세요.")
        threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        ink = (gray <= min(165, threshold)).astype("uint8")
        _, groups, stats, _ = cv2.connectedComponentsWithStats(ink)
        keep = stats[:, cv2.CC_STAT_AREA] >= 3
        keep[0] = False
        rows, cols = np.nonzero(keep[groups])
        if rows.size < 6:
            raise ValueError("잉크가 너무 적습니다. 글자 영역을 다시 선택하세요.")
        w = int(np.ptp(cols))+1
        h = int(np.ptp(rows))+1
        return w*label["width_mm"]/source.width, h*label["height_mm"]/source.height, rows.size/(w*h)

    return measure(original), measure(page)
