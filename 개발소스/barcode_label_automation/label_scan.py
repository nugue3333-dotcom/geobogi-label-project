"""Inspect rendered labels without using template coordinates or expected data."""
from __future__ import annotations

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

    hits = list(read())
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
