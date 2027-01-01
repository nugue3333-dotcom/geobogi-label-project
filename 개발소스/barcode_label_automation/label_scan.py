"""Inspect rendered labels without using template coordinates or expected data."""
from __future__ import annotations

from collections import Counter

import numpy as np
import zxingcpp as zx

from .btw_codes import _bands, overlap


def _bullseyes(gray):
    import cv2

    contours, tree = cv2.findContours((gray < 128).astype("uint8"),
                                      cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if tree is None:
        return
    for i, contour in enumerate(contours):
        child = i
        for _ in range(4):
            child = tree[0, child, 2]
            if child < 0:
                break
        else:
            x, y, w, h = cv2.boundingRect(contour)
            if min(w, h) >= 14 and abs(w-h) <= max(w, h)*0.15:
                cx, cy = x+w//2, y+h//2
                dx, dy = round(w*1.92), round(h*1.74)
                yield cx-dx, cy-dy, cx+dx, cy+dy


def split_rows(gray, hits):
    """Recover stacked bars from noisy images. Require an independent read per row."""
    from .label_designer_app import _zxing_position_box

    budget = 64
    linear = {zx.BarcodeFormat.Code128, zx.BarcodeFormat.Code39, zx.BarcodeFormat.ITF}
    for hit, box in hits:
        if not box or getattr(hit, "format", None) not in linear or not budget:
            yield hit, box
            continue
        l, t, r, b = box
        if b-t < 20 or r-l < 40 or (r-l)*(b-t) > 12_000_000:
            yield hit, box
            continue
        # A photo rarely has identical consecutive scanlines. Count transitions
        # within this column only, so a neighbouring symbol cannot bridge rows.
        ink = np.asarray(gray.crop(box)) < 128
        edges = np.count_nonzero(ink[:, 1:] != ink[:, :-1], axis=1)
        active = edges >= max(20, np.percentile(edges, 90) * .70)
        bounds = np.flatnonzero(np.diff(np.pad(active, 1))).reshape(-1, 2)
        runs = [(int(a), int(z)) for a, z in bounds if z-a >= 8]
        # Require an actual quiet gap, not just a scratch through a symbol.
        groups = []
        for a, z in runs:
            gap = edges[groups[-1][1]:a] if groups else edges[:0]
            if groups and b"\x01"*4 not in (gap <= 4).tobytes():
                groups[-1] = (groups[-1][0], z)
            else:
                groups.append((a, z))
        if not 2 <= len(groups) <= min(12, budget):
            yield hit, box
            continue
        left = max(0, l-(r-l)//8)
        right = min(gray.width, r+(r-l)//8)
        verified = []
        for a, z in groups:
            row = gray.crop((left, t+a, right, t+z))
            budget -= 1
            for other in zx.read_barcodes(row, formats=hit.format):
                pos = _zxing_position_box(other, row.size)
                if (not pos or not other.valid or other.bytes != hit.bytes
                        or other.symbology_identifier != hit.symbology_identifier):
                    continue
                x1, y1, x2, y2 = pos
                if min(r, left+x2) - max(l, left+x1) >= .85*(r-l):
                    verified.append((other, (left+x1, t+a+y1, left+x2, t+a+y2)))
                    break
            else:
                break
        yield from verified if len(verified) == len(groups) else [(hit, box)]


def verify_repeated(elements, resolve, render):
    """Read repeated linear identifiers back from the output raster before dispatch."""
    from .label_designer_app import _barcode_type_from_zxing_format

    wanted = Counter((item["barcode_type"], resolve(item)) for item in elements
                     if item.get("review_source") == "code_read" and item.get("printable", True)
                     and item.get("barcode_type") in ("code128", "code39"))
    if not any(n > 1 for n in wanted.values()):
        return
    found = Counter((_barcode_type_from_zxing_format(hit.format), hit.text) for hit, _ in scan_page(render()))
    if any(n > 1 and found[key] < n for key, n in wanted.items()):
        raise ValueError("반복 바코드의 판독 개수가 부족합니다. 인쇄 전 바코드 간격과 크기를 확인하세요.")


def scan_page(image):
    """Return independent reads and half-open pixel boxes. Never approve a job."""
    from .label_designer_app import _zxing_position_box

    if image.width * image.height > 12_000_000:
        raise ValueError("자동 판독 검사는 1,200만 화소 이하의 라벨을 지원합니다.")
    gray = image.convert("L")
    data = np.asarray(gray)

    def read(fmt=None, box=None):
        x = y = 0
        region = gray
        if box is not None:
            l, t, r, b = box
            x, y = max(0, l), max(0, t)
            region = gray.crop((x, y, min(gray.width, r), min(gray.height, b)))
        for hit in zx.read_barcodes(region, **({"formats": fmt} if fmt else {})):
            pos = _zxing_position_box(hit, region.size)
            if hit.valid and pos:
                l, t, r, b = pos
                yield hit, (l+x, t+y, r+x, b+y)

    hits = list(split_rows(gray, read()))
    # ZXing can group vertically adjacent rows with identical payloads.
    # Split only when each band independently decodes to the original bytes.
    bands = None
    results = []
    budget = 128
    for hit, pos in hits:
        matches = []
        if hit.format == zx.BarcodeFormat.Code128 and pos[3]-pos[1] >= 20:
            if bands is None:
                bands = [b for b, _ in _bands(data)]
            for band in bands:
                l, t, r, b = band
                if (not budget or b-t > (pos[3]-pos[1])*0.8 or
                        abs((r-l)-(pos[2]-pos[0])) > (r-l)*0.15 or overlap(pos, band) < 0.85):
                    continue
                margin = max(12, (r-l)//9)
                budget -= 1
                for other, loc in read(hit.format, (l-margin, t, r+margin, b)):
                    if (other.bytes == hit.bytes and other.symbology_identifier == hit.symbology_identifier
                            and overlap(loc, band) > 0.9 and not any(overlap(loc, p) > 0.5 for _, p in matches)):
                        matches.append((other, loc))
        results.extend(matches if len(matches) > 1 else [(hit, pos)])

    def append_new(found):
        for hit, pos in found:
            if not any(overlap(pos, p) > 0.5 for _, p in results):
                results.append((hit, pos))

    # Short ITF symbols may be suppressed in mixed-format searches.
    append_new(read(zx.BarcodeFormat.ITF))
    for i, crop in enumerate(_bullseyes(data)):
        if i >= 32:
            break
        append_new(read(zx.BarcodeFormat.MaxiCode, crop))
    return sorted(results, key=lambda item: (item[1][1], item[1][0]))
