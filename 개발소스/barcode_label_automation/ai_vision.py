"""Local geometry and symbol reading. No transport, file I/O or printer calls."""
from __future__ import annotations

import copy
import math
from collections import Counter
from dataclasses import dataclass
from uuid import uuid4

from PIL import Image
from . import ai_geometry as geometry

# Explicit mapping only. A symbology must not be inferred from its length.
_FORMATS = {
    "Code128": "code128", "Code39": "code39", "Code39Std": "code39",
    "Code39Ext": "code39extended", "Code93": "code93", "Codabar": "codabar",
    "EAN13": "ean13", "EAN8": "ean8", "UPCA": "upca", "UPCE": "upce",
    "ITF": "itf", "ITF14": "itf14", "QRCode": "qr", "QRCodeModel2": "qr",
    "MicroQRCode": "microqr", "DataMatrix": "datamatrix", "PDF417": "pdf417",
    "MicroPDF417": "micropdf417", "CompactPDF417": "compactpdf417",
    "Aztec": "aztec", "AztecCode": "aztec", "MaxiCode": "maxicode",
}
_MATRIX = {"qr", "microqr", "datamatrix", "pdf417", "compactpdf417",
           "micropdf417", "aztec", "maxicode", "gs1_qr", "gs1_datamatrix"}
_GS1 = {("code128", "]C1"): "gs1_128", ("datamatrix", "]d2"): "gs1_datamatrix",
        ("qr", "]Q3"): "gs1_qr"}
_CODE = {"barcode", "qr"}


def _dimensions(width_mm, height_mm):
    w, h = float(width_mm), float(height_mm)
    if not (math.isfinite(w) and math.isfinite(h) and w >= 1 and h >= 1):
        raise ValueError("라벨 가로·세로 크기를 mm 단위로 확인하세요.")
    return w, h


def _valid_points(cv, np, pts, size):
    w, h = size
    if (pts.shape != (4, 2) or not np.isfinite(pts).all() or np.min(pts) < 0
            or np.max(pts[:, 0]) >= w or np.max(pts[:, 1]) >= h):
        return False
    # Require TL, TR, BR, BL in image coordinates. Never silently mirror a barcode.
    if (pts[0, 0] >= pts[1, 0] or pts[3, 0] >= pts[2, 0]
            or pts[0, 1] >= pts[3, 1] or pts[1, 1] >= pts[2, 1]):
        return False
    return (cv.isContourConvex(pts) and cv.contourArea(pts, oriented=True) >= 256
            and all(math.dist(a, b) >= 8 for a, b in zip(pts, np.roll(pts, -1, axis=0))))


def _edges(pts):
    return (math.dist(pts[0], pts[1]), math.dist(pts[1], pts[2]),
            math.dist(pts[2], pts[3]), math.dist(pts[3], pts[0]))


def _find_sheet(cv, np, image, aspect):
    """Recognize one large, bright sheet with four visible corners on a darker surface."""
    probe = image.copy()
    probe.thumbnail((1600, 1600))
    w, h = probe.size
    gray = cv.GaussianBlur(np.asarray(probe.convert("L")), (5, 5), 0)
    _, mask = cv.threshold(gray, 0, 255, cv.THRESH_BINARY | cv.THRESH_OTSU)
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    big = [c for c in contours if cv.contourArea(c) >= w * h * .08]
    if len(big) != 1 or cv.contourArea(big[0]) < w * h * .33:
        return None
    contour = big[0]
    approx = cv.approxPolyDP(contour, .015 * cv.arcLength(contour, True), True)
    if len(approx) != 4 or not cv.isContourConvex(approx):
        return None
    if (np.min(approx) < 2 or np.max(approx[:, :, 0]) >= w - 2
            or np.max(approx[:, :, 1]) >= h - 2):
        return None
    by_y = sorted(approx[:, 0], key=lambda p: p[1])
    top = sorted(by_y[:2], key=lambda p: p[0])
    bottom = sorted(by_y[2:], key=lambda p: -p[0])
    pts = np.array(top + bottom, dtype=np.float32)
    if not _valid_points(cv, np, pts, (w, h)):
        return None
    a, b, c, d = _edges(pts)
    if not (.75 <= (a + c) / (b + d) / aspect <= 1.33
            and .60 <= a / c <= 1.67 and .60 <= b / d <= 1.67):
        return None
    # A border, table or barcode is not evidence of the physical sheet.
    outside = np.full_like(gray, 255)
    cv.drawContours(outside, [contour], -1, 0, -1)
    if cv.mean(gray, mask)[0] - cv.mean(gray, outside)[0] < 22:
        return None
    pts *= ((image.width - 1) / (w - 1), (image.height - 1) / (h - 1))
    return pts


def rectify(image: Image.Image, width_mm, height_mm, corners=None, *, auto=True):
    """Rectify before both Gemini and ZXing. Explicit corners are unscaled pixel centres."""
    w, h = _dimensions(width_mm, height_mm)
    if corners is None and not auto:
        return image, []
    try:
        import cv2 as cv
        import numpy as np
    except ImportError as exc:
        if corners is not None:
            raise ValueError("네 모서리를 보정하려면 OpenCV와 NumPy를 설치하세요.") from exc
        return image, ["OpenCV를 불러오지 못해 원본을 사용합니다. 위치와 크기를 확인하세요."]
    if corners is None:
        pts = _find_sheet(cv, np, image, w / h)
        if pts is None:
            return image, ["라벨 경계를 확정할 수 없어 원본을 사용합니다. 배경이 보이면 네 모서리를 지정하세요."]
    else:
        try:
            pts = np.asarray(corners, dtype=np.float32)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("모서리 좌표 네 쌍을 확인하세요.") from exc
    if not _valid_points(cv, np, pts, image.size):
        raise ValueError("라벨 안쪽 네 모서리를 왼쪽 위에서 시계 방향으로 지정하세요.")
    a, b, c, d = _edges(pts)
    pixels_per_mm = min(4095 / max(w, h), max((a + c) / (2 * w), (b + d) / (2 * h)))
    out_w, out_h = round(w * pixels_per_mm) + 1, round(h * pixels_per_mm) + 1
    if min(out_w, out_h) < 8:
        raise ValueError("라벨의 짧은 변이 너무 작습니다. 규격이나 사진 해상도를 확인하세요.")
    dest = np.float32([(0, 0), (out_w - 1, 0), (out_w - 1, out_h - 1), (0, out_h - 1)])
    matrix = cv.getPerspectiveTransform(pts, dest)
    output = cv.warpPerspective(np.asarray(image.convert("RGB")), matrix, (out_w, out_h),
                                flags=cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
    notice = "자동으로 찾은 라벨 경계와 잘린 부분을 검토하세요." if corners is None else "지정한 네 모서리로 보정했습니다."
    return Image.fromarray(output), [notice]


@dataclass
class _Read:
    box: tuple[float, float, float, float]  # x, y, width, height in mm
    key: str | None
    value: str
    metadata: dict
    angle: int
    gs1: list[dict] | None


def _retail_guards(gray, box, angle, modules):
    """Measure extended EAN guard bars only where all three 101 runs continue."""
    x1, y1, x2, y2 = box
    vertical = angle in (90, 270)
    origin, length = (y1, y2 - y1) if vertical else (x1, x2 - x1)
    pitch = length / modules
    if pitch < 1:
        return box
    # Use the visible width to estimate one module and bound the search.
    samples = [[origin + int((base + t) * pitch) for t in (.5, 1.5, 2.5)]
               for base in (0, (modules - 3) // 2, modules - 3)]
    edge, step = {0: (y2, 1), 90: (x1 - 1, -1), 180: (y1 - 1, -1), 270: (x2, 1)}[angle]
    pixels = gray.load()
    for row in range(round(5 * pitch)):
        v = edge + row * step
        if not 0 <= v < (gray.width if vertical else gray.height):
            break
        levels = [[pixels[v, u] if vertical else pixels[u, v] for u in run] for run in samples]
        if any(gap - max(a, b) < 60 for a, gap, b in levels):
            break
        if vertical:
            x1, x2 = min(x1, v), max(x2, v + 1)
        else:
            y1, y2 = min(y1, v), max(y2, v + 1)
    return x1, y1, x2, y2


def _read(result, gray, width, height, detection=None):
    from .ai_bands import bounds
    size = gray.size
    fmt = result.format.name
    degrees = float(result.rotation if hasattr(result, "rotation") else result.orientation)
    angle = round(degrees / 90) * 90
    x1, y1, x2, y2 = bounds(result, size) if detection is None else detection.box
    if x2 <= x1 or y2 <= y1:
        raise ValueError("판독된 바코드 위치가 사진 밖에 있습니다. 원본을 확인하세요.")
    if fmt in {"EAN13", "EAN8"} and abs(degrees - angle) <= 3:
        x1, y1, x2, y2 = _retail_guards(gray, (x1, y1, x2, y2), angle % 360,
                                        95 if fmt == "EAN13" else 67)
    box = (width * x1 / size[0], height * y1 / size[1],
           width * (x2 - x1) / size[0], height * (y2 - y1) / size[1])
    raw = bytes(result.bytes)
    aim = result.symbology_identifier
    metadata = {"raw_hex": raw.hex(), "aim": aim, "content_type": str(result.content_type),
                "format": fmt}
    if detection is not None and detection.parent is not None:
        metadata["separated"] = True
    key, value = _FORMATS.get(fmt), result.text
    elements = None
    if (key, aim) in _GS1:
        from .gs1 import build_gs1, parse_gs1

        key = _GS1[key, aim]
        try:
            parsed = parse_gs1(raw.decode("ascii"))
            items = [{"ai": entry.ai, "value": entry.value, "source_field": ""} for entry in parsed]
            value = build_gs1(parsed).hri
            elements = items
        except (ValueError, UnicodeError):
            key = None
    elif (result.content_type.name != "Text" or not value
          or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
          or value.encode("utf-8") != raw):
        # Do not print escaped HRI, unsupported encodings or binary payloads as text.
        key = None
    if "{{" in value or "}}" in value or value != value.strip():
        # The host would substitute database fields or trim a meaningful space.
        key = None
    if abs(degrees - angle) > 12:
        key = None
    return _Read(box, key, value, metadata, angle % 360, elements)


def _overlap(element, reading):
    x, y, w, h = (float(element[k]) for k in ("x", "y", "width", "height"))
    a, b, c, d = reading.box
    ox = min(x + w, a + c) - max(x, a)
    oy = min(y + h, b + d) - max(y, b)
    if min(ox, oy, w, h) <= 0:
        return 0.0
    # Matching by text can silently swap adjacent identical or similar serial numbers.
    return (ox * oy) / min(w * h, c * d)


def _intersects(element, reading):
    return _overlap(element, reading) >= .45


def _merge(element, reading, status, width, height):
    key = reading.key
    assert key is not None
    if reading.metadata.get("separated"):
        element["ai_separated"] = True
    if status == "corrected":
        element["ai_claim"] = {"barcode_type": element.get("barcode_type", ""),
                               "text": element.get("text", "")}
    x, y, w, h = reading.box
    left = round(min(x, width - 1), 2)
    top = round(min(y, height - 1), 2)
    w = min(width - left, max(1., round(x + w, 2) - left))
    h = min(height - top, max(1., round(y + h, 2) - top))
    element.update(type="qr" if key == "qr" else "barcode", text=reading.value, field="",
                   barcode_type=key, ai_code_status=status, barcode_recognition=reading.metadata,
                   review_source="code_read", review_confirmed=False, rotation=reading.angle,
                   x=left, y=top, width=round(w, 2), height=round(h, 2))
    for attr in ("gs1_elements", "barcode_layout", "prefix", "suffix", "serialization",
                 "recognition_error", "udi_data", "udi_profile", "udi_market", "udi_packaging"):
        element.pop(attr, None)
    if reading.gs1:
        element["gs1_elements"] = reading.gs1
    # The measured box covers the bars/modules, not optional HRI from a previous symbol.
    element["barcode_options"] = {"human_readable": False, "quiet_zone": 0 if key in _MATRIX else 10}
    if key in _MATRIX:
        element["barcode_layout"] = {"version": 2, "size_mode": "size",
                                     "symbol_width_mm": element["width"],
                                     "symbol_height_mm": element["height"],
                                     "hri_position": "right", "hri_gap_mm": 1., "hri_font_mode": "auto"}


def reconcile(image: Image.Image, elements: list[dict], width_mm, height_mm, *, trace=None):
    """Return a draft copy. Only a unique bidirectional positional match may replace a claim."""
    width, height = _dimensions(width_mm, height_mm)
    result = copy.deepcopy(elements)
    claims = [e for e in result if e.get("type") in _CODE]
    for item in claims:
        item.update(ai_code_status="unread", review_confirmed=False, review_source="ocr_estimate")
        item.pop("ai_claim", None)
        item.pop("barcode_recognition", None)
    try:
        from .ai_bands import detect
        gray = image.convert("L")
        decoded = detect(gray)
    except (ImportError, RuntimeError, ValueError) as exc:
        raise ValueError("로컬 바코드 해독에 실패했습니다. ZXing 설치와 이미지 형식을 확인하세요.") from exc
    reads = [_read(d.code, gray, width, height, d) for d in decoded]
    boxes = [geometry.coords(e) for e in claims]
    matches = [[] if e.get("ai_clipped") else [i for i,read in enumerate(reads) if _intersects(e,read)] for e in claims]
    reasons = ["disjoint"]*len(claims)
    counts = Counter(i for row in matches for i in row)
    # If a single estimate covers a full verified stack, release it in favour
    # of separate ungrouped local readings. Never copy one group's HRI to all.
    released = set()
    groups = Counter(d.parent for d in decoded if d.parent is not None)
    for item, row in zip(claims, matches):
        if len(row) < 2:
            continue
        parent = decoded[row[0]].parent
        if (parent is not None and len(row) == groups[parent]
                and all(decoded[i].parent == parent and counts[i] == 1
                        and reads[i].key is not None for i in row)):
            released.add(id(item))
            for i in row:
                counts[i] = 0
    if released:
        result = [item for item in result if id(item) not in released]
    for ci,(item, row) in enumerate(zip(claims, matches)):
        if id(item) in released:
            continue
        if not row:
            if item.get("ai_clipped"):
                reasons[ci]="clipped"
            elif not reads:
                reasons[ci]="no_reads"
            elif any(_overlap(item,r)>0 for r in reads):
                reasons[ci]="weak_overlap"
            continue
        if len(row) != 1 or counts[row[0]] != 1:
            reasons[ci]="multiple_reads" if len(row)>1 else "competing_claims"
            item["ai_code_status"] = "ambiguous"
            continue
        read = reads[row[0]]
        if any(not .35 <= float(item[k]) / measured <= 2.85
               for k, measured in zip(("width", "height"), read.box[2:])):
            reasons[ci]="ratio"
            item.update(ai_code_status="ambiguous", barcode_recognition=read.metadata)
            continue
        if read.key is None:
            reasons[ci]="unsupported"
            item.update(ai_code_status="unsupported", barcode_recognition=read.metadata)
            continue
        if (item.get("barcode_type"), read.key) in (("upca", "ean13"), ("ean13", "upca")):
            reasons[ci]="retail"
            item.update(ai_code_status="ambiguous", barcode_recognition=read.metadata)
            continue
        matched = (item.get("barcode_type") == read.key and item.get("text") == read.value)
        reasons[ci]="matched" if matched else "corrected"
        _merge(item, read, reasons[ci], width, height)
    geometry.record(trace,claims,reads,matches,reasons,boxes,released)
    for i, read in enumerate(reads):
        if counts[i]:
            continue
        if read.key is None:
            raise ValueError("도안에 자동 변환할 수 없는 바코드가 있습니다. 원본과 종류·인코딩을 확인하세요.")
        item = {"id": uuid4().hex, "font_size": 8, "align": "center"}
        _merge(item, read, "local_only", width, height)
        result.append(item)
    stats = Counter(e["ai_code_status"] for e in result if e.get("type") in _CODE)
    warnings = []
    if groups:
        warnings.append(f"겹쳐 읽힌 영역 {len(groups)}곳에서 반복 바코드 {sum(groups.values())}개를 따로 판독했습니다. 각 위치와 개수를 대조하세요.")
    if released:
        warnings.append("여러 줄에 걸친 추정 코드를 개별 판독값으로 교체했습니다. 표기와 그룹을 확인하세요.")
    for key, message in (
        ("unread", "원본에서 해독하지 못한 바코드"),
        ("ambiguous", "위치 또는 종류를 확정하지 못한 바코드"),
        ("unsupported", "자동 재현할 수 없는 바코드"),
        ("corrected", "AI와 달라 원본 해독값을 적용한 바코드"),
        ("local_only", "원본에서 추가 발견한 바코드"),
    ):
        if stats[key]:
            warnings.append(f"{message} {stats[key]}건을 개별 대조하세요.")
    return result, warnings
