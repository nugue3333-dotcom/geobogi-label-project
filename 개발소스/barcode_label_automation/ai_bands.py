"""Conservative local recovery of stacked Code 128/39 labels merged by ZXing."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import zxingcpp as zx


@dataclass(frozen=True)
class Detection:
    code: object
    box: tuple[int, int, int, int]  # half-open, always on the original pixel grid
    parent: int | None = None       # non-null only for independently decoded strips


def bounds(code, size, offset=(0, 0)):
    p = code.position
    points = (p.top_left, p.top_right, p.bottom_left, p.bottom_right)
    dx, dy = offset
    return (max(0, min(pt.x for pt in points)) + dx,
            max(0, min(pt.y for pt in points)) + dy,
            min(size[0], max(pt.x for pt in points) + 1) + dx,
            min(size[1], max(pt.y for pt in points) + 1) + dy)


def _identity(code):
    return code.format.name, code.symbology_identifier, bytes(code.bytes)


def _rotation(code):
    return float(code.rotation if hasattr(code, "rotation") else code.orientation)


def _bands(pixels):
    # Rows through bars change from light to dark much more often than captions.
    # Test the entire span. A scratch or a partial row must not add a new label.
    height, width = pixels.shape
    if height < 24 or width < 80:
        return []
    low, high = np.percentile(pixels, (10, 90))
    if high - low < 50:
        return []
    runs = np.count_nonzero(np.diff(pixels < (low + high) / 2, axis=1), axis=1)
    active = runs >= max(24, np.percentile(runs, 90) * .73)
    edges = np.flatnonzero(np.diff(np.r_[False, active, False]))
    spans = [(int(a), int(b)) for a, b in edges.reshape(-1, 2) if b - a >= 8]
    if not 2 <= len(spans) <= 10:
        return []
    sizes = [b - a for a, b in spans]
    if min(sizes) < .55 * max(sizes):
        return []
    if max(spans[0][0], height - spans[-1][1]) > max(3, height * .07):
        return []
    for (_, end), (start, _) in zip(spans, spans[1:]):
        gap = start - end
        if gap < max(8, .6 * max(sizes)):
            return []
        if np.count_nonzero(runs[end:start] < 5) < max(3, gap * .12):
            return []
    return spans


def _split(gray, item, index):
    code = item.code
    if code.format.name not in {"Code39", "Code39Std", "Code128"}:
        return []
    angle = _rotation(code)
    turn = round(angle / 90)
    if abs(angle - 90 * turn) > 4:
        return []
    vertical = turn % 2
    x, y, right, bottom = item.box
    if right <= x or bottom <= y or (right-x) * (bottom-y) > 4_194_304:
        return []
    portion = np.asarray(gray.crop(item.box))
    spans = _bands(portion.T if vertical else portion)
    length = bottom - y if vertical else right - x
    pad = max(12, length // 12)
    pieces = []
    for start, end in spans:
        if vertical:
            crop = x + start, max(0, y - pad), x + end, min(gray.height, bottom + pad)
        else:
            crop = max(0, x - pad), y + start, min(gray.width, right + pad), y + end
        tile = gray.crop(crop)
        reads = [c for c in zx.read_barcodes(tile) if c.valid]
        if len(reads) != 1 or _identity(reads[0]) != _identity(code):
            return []
        child = reads[0]
        if abs((_rotation(child) - angle + 180) % 360 - 180) > 6:
            return []
        box = bounds(child, tile.size, crop[:2])
        sizes = box[2] - box[0], box[3] - box[1]
        if not .88 * length <= sizes[vertical] <= 1.12 * length or sizes[1-vertical] < .65 * (end-start):
            return []
        pieces.append(Detection(child, box, index))
    return pieces


def detect(gray):
    """No deduplication by value. A partial split never replaces the parent."""
    originals = [Detection(c, bounds(c, gray.size)) for c in zx.read_barcodes(gray) if c.valid]
    result = []
    for index, item in enumerate(originals):
        pieces = _split(gray, item, index)
        if pieces:
            x, y, r, b = item.box
            # A second full-frame detection here makes ownership ambiguous.
            if any(x < v and y < w and r > t and b > u for other in originals
                   if other is not item for t, u, v, w in (other.box,)):
                pieces = []
        result.extend(pieces or [item])
    return result
