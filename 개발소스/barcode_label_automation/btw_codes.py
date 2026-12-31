"""Bounded second pass for linear bars damaged by thumbnail resampling.

No OCR numbers are used as barcode payloads. Reconstructed module grids are
decoded by ZXing and remain unconfirmed until checked against the original.
"""
from __future__ import annotations

from itertools import product

import numpy as np
import zxingcpp as zx
from PIL import Image, ImageOps


def _bands(a):
    """Locate repeated bar edges, including separate codes sharing one row."""
    dark = a < 128
    h, w = dark.shape
    step = 4
    seen = {}
    remaining = 1000
    for y in range(0, h - 8, step):
        row = dark[y]
        if np.count_nonzero(row[1:] != row[:-1]) < 20:
            continue
        ink = dark[y:y+9].all(axis=0)
        edges = np.flatnonzero(np.diff(np.pad(ink, 1)))
        if len(edges) < 22:
            continue
        for gap in (10, 18, 32):
            for part in np.split(edges, np.where(np.diff(edges)[1::2] >= gap)[0]*2 + 2):
                if not 22 <= len(part) <= 700:
                    continue
                l, r = int(part[0]), int(part[-1])
                if r-l < 40 or seen.get((l, r), 0) > y:
                    continue
                if not np.array_equal(row[l:r], ink[l:r]):
                    continue
                remaining -= 1
                if remaining < 0:
                    return
                top = y
                bottom = y + 9
                while top and np.array_equal(dark[top-1, l:r], row[l:r]):
                    top -= 1
                while bottom < h and np.array_equal(dark[bottom, l:r], row[l:r]):
                    bottom += 1
                seen[l, r] = bottom
                if bottom-top >= 10:
                    yield (l, top, r, bottom), np.diff(part)


def _read(runs, fmt):
    stripes = np.repeat(np.arange(len(runs)) % 2, runs).astype('uint8') * 255
    raster = np.tile(np.pad(np.repeat(stripes, 3), 54, constant_values=255), (32, 1))
    hits = zx.read_barcodes(raster, formats=fmt, try_rotate=False, try_downscale=False, try_invert=False)
    if len(hits) == 1 and hits[0].valid:
        return hits[0]


# A Code 128 character has even bar parity and an odd number of space modules.
# ZXing independently checks the legal symbol set, start, stop and Mod 103.
_PATTERNS = np.array([p for p in product(range(1, 5), repeat=6)
                      if sum(p) == 11 and sum(p[::2]) % 2 == 0])
_EDGES = _PATTERNS.cumsum(axis=1)[:, :-1]


def _fit(points, modules, shift=0):
    n = (modules - 13)//11
    anchors = np.arange(n+1)*11
    px, phase = np.polyfit(anchors, points[:-6:6], 1)
    if (px < .98 or abs(phase) > 1 or abs(px*modules+phase-points[-1]) > 1.25
            or np.max(abs(px*anchors+phase-points[:-6:6])) > .8):
        return
    phase += shift
    observed = points[:-8].reshape(n, 6)[:, 1:]
    fitted = (observed-phase)/px - anchors[:-1, None]
    diff = (fitted[:, None, :] - _EDGES[None, :, :])*px
    costs = (diff*diff).sum(axis=2)
    indices = costs.argmin(axis=1)
    errors = diff[np.arange(n), indices]
    if np.max(abs(errors)) > 1.17 or (errors*errors).mean() > .225:
        return
    seq = np.r_[_PATTERNS[indices].ravel(), [2, 3, 3, 1, 1, 1, 2]]
    if not np.array_equal(seq[:6], [2, 1, 1, 2, 1, 4]) and not np.array_equal(
            seq[:6], [2, 1, 1, 2, 3, 2]) and not np.array_equal(seq[:6], [2, 1, 1, 4, 1, 2]):
        return
    return seq


def _code128(runs):
    # Six runs per character, 11 modules; the stop pattern is 13 modules.
    n = len(runs)
    modules = n//6 * 11 + 2
    points = np.r_[0, runs.cumsum()]
    px = points[-1] / modules
    if n % 6 != 1 or px < 1 or n < 25:
        return
    stop = [2, 3, 3, 1, 1, 1, 2]
    if np.max(abs(runs[-7:] - np.array(stop)*px)) > 1.35:
        return
    # A half-pixel phase shift at either end explains most rounding errors.
    phase = np.linspace(-.5, .5, 9)
    offset, end = np.meshgrid(phase, phase)
    scaled = (points[None, :] + offset.reshape(-1, 1)) * modules
    scaled /= points[-1] + offset.reshape(-1, 1) + end.reshape(-1, 1)
    grids = np.diff(np.rint(scaled).astype(int), axis=1)
    valid = ((grids[:, -7:] == stop).all(axis=1)
             & (grids.min(axis=1) > 0) & (grids.max(axis=1) <= 4)
             & (grids[:, :-7].reshape(len(grids), -1, 6).sum(axis=2) == 11).all(axis=1))
    choices = grids[valid]
    for shift in (0, -.125, .125, -.25, .25):
        fit = _fit(points, modules, shift)
        if fit is not None:
            choices = np.vstack((choices, fit))
    for grid in np.unique(choices, axis=0):
        result = _read(grid, zx.BarcodeFormat.Code128)
        if result is not None:
            yield result


def _code39(runs):
    if len(runs) % 10 != 9 or len(runs) < 29:
        return
    # Nine bars/spaces, exactly three wide. Reject ties, even in one letter.
    cells = np.r_[runs, 1].reshape(-1, 10)
    widths = np.sort(cells[:, :9], axis=1)
    if np.any(widths[:, 5] >= widths[:, 6]):
        return
    normalized = np.where(cells >= widths[:, 6, None], 3, 1)
    normalized[:, 9] = 1
    if not np.array_equal(normalized[0], normalized[-1]) or normalized[0].tolist() != [1,3,1,1,3,1,3,1,1,1]:
        return
    grid = normalized.ravel()[:-1]
    narrow = np.mean(runs[grid == 1])
    wide = np.mean(runs[grid == 3])
    if not 1.55 <= wide/narrow <= 4 or np.max(abs(runs - np.where(grid == 1, narrow, wide))) > 2:
        return
    hit = _read(grid, zx.BarcodeFormat.Code39)
    if hit is not None:
        yield hit


def overlap(a, b):
    cross = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    return cross / max(1, min((u[2]-u[0])*(u[3]-u[1]) for u in (a, b)))


def retries(image, occupied):
    gray = np.asarray(image.convert("L"))
    if gray.size > 4000000:
        return
    boxes = list(occupied)
    yield from _stacked(gray, boxes)
    budget = 96
    for vertical, a in enumerate((gray, gray.T)):
        for (l, t, r, b), runs in _bands(a):
            box = (t, l, b, r) if vertical else (l, t, r, b)
            if any(overlap(box, existing) > .45 for existing in boxes):
                continue
            if budget <= 0 or len(boxes) >= 48:
                return
            budget -= 1
            found = {}
            for reverse, seq in enumerate((runs, runs[::-1])):
                for decode in (_code128, _code39):
                    for hit in decode(seq):
                        angle = (90*vertical + 180*reverse + round(getattr(hit, 'rotation', 0))) % 360
                        found[hit.symbology_identifier, bytes(hit.bytes)] = hit, angle
            if len(found) == 1:
                hit, angle = next(iter(found.values()))
                boxes.append(box)
                yield hit, box, angle, "grid"


def _stacked_regions(gray, *, sparse=False):
    """Locate pairs of tall start/stop guard bars of a horizontal PDF417."""
    dark = gray < 128
    seen = set()
    for y in range(0, len(dark)-20, 12):
        spans = np.flatnonzero(np.diff(np.pad(dark[y:y+20].all(axis=0), 1))).reshape(-1, 2)
        if not 4 <= len(spans) <= 36:
            continue
        for left, right in spans:
            if not 5 <= right-left <= 30:
                continue
            top, bottom = y, y+20
            while top and dark[top-1, left:right].all():
                top -= 1
            while bottom < len(dark) and dark[bottom, left:right].all():
                bottom += 1
            if bottom-top < 30 or (left, top) in seen:
                continue
            if len(seen) >= 90:
                return
            seen.add((left, top))
            bars = np.flatnonzero(np.diff(np.pad(dark[top:bottom].all(axis=0), 1))).reshape(-1, 2)
            if len(bars) > 26:
                continue
            for q, t in bars:
                if q-left < 60 or abs((right-left)/8-(t-q)/7) > .25:
                    continue
                if sparse:
                    w = int(q-left)
                    if not 70 <= w <= 360 or not 6 <= right-left <= 8:
                        continue
                    for count in range(5, 23):
                        pitch = w/(17*count)
                        end = round(q+18*pitch)
                        if .8 <= pitch <= .91 and end <= gray.shape[1]:
                            yield (int(left),top,int(end),bottom), w, 17*count
                    continue
                mid = dark[(top+bottom)//2, left:q]
                runs = np.flatnonzero(np.diff(np.pad(mid, 1)))
                count = len(runs)
                if count % 8 or not 32 <= count <= 264:
                    continue
                modules = 17*(count//8)
                px = (q-left)/modules
                if px < .95 or abs(px*8-(right-left)) > 1.2 or abs(px*7-(t-q)) > 1.2:
                    continue
                end = round(q+18*px)
                if end <= gray.shape[1] and (end-left)*(bottom-top) <= 900000:
                    yield (int(left), top, int(end), bottom), int(q-left), modules


def _patterns(total=17, count=8):
    """Legal PDF417 run widths before ZXing symbol validation."""
    if count == 1:
        if 1 <= total <= 6:
            yield (total,)
        return
    for width in range(1, min(6, total-count+1)+1):
        for rest in _patterns(total-width, count-1):
            yield (width,) + rest


def _row_grid(crop, modules):
    # PDF417 uses alternating row clusters. Recover the module grid only,
    # leaving all codeword validation and error correction to the reader.
    rows = []
    for row in crop:
        if not rows or not np.array_equal(rows[-1], row):
            rows.append(row)
        if len(rows) > 90:
            return
    n = modules // 17
    want = n*8 + 10
    edges = [np.flatnonzero(np.diff(np.pad(row < 128, 1))) for row in rows]
    if len(rows) < 3 or any(len(e) != want for e in edges):
        return
    anchors = np.median(np.array(edges)[:, :-9:8], axis=0)
    slope, shift = np.polyfit(np.arange(n+1)*17, anchors, 1)
    if np.max(abs(anchors-(np.arange(n+1)*17*slope+shift))) > 1:
        return
    patterns = np.array(list(_patterns()))
    cluster = (patterns[:, 0]-patterns[:, 2]+patterns[:, 4]-patterns[:, 6]) % 9
    groups = [patterns[cluster == k] for k in (0, 3, 6)]
    boundaries = [g.cumsum(axis=1)[:, :-1]*slope for g in groups]
    for adjust in (0, .16, -.16, .32, -.32):
        resolved = []
        for j, e in enumerate(edges):
            observed = e[8:8*n].reshape(-1, 8)[:, 1:] - np.arange(1, n)[:, None]*17*slope - shift - adjust
            distances = observed[:, None, :] - boundaries[j % 3][None, :, :]
            best = (distances*distances).sum(axis=2).argmin(axis=1)
            runs = np.r_[[8,1,1,1,1,1,1,3], groups[j % 3][best].ravel(), [7,1,1,3,1,1,1,2,1]]
            resolved.append(np.repeat(np.arange(len(runs)) % 2, runs).astype("uint8")*255)
        yield np.pad(np.repeat(np.repeat(np.array(resolved), 3, axis=1), 9, axis=0),
                     18, constant_values=255)


def _stacked(gray, boxes):
    tries = 0
    for box, width, modules in _stacked_regions(gray):
        if any(overlap(box, existing) > .5 for existing in boxes):
            continue
        tries += 1
        if tries > 6:
            return
        l, t, r, b = box
        crop = gray[t:b, l:r]
        def decode():
            if crop.size < 200000:
                yield np.asarray(ImageOps.expand(Image.fromarray(crop).resize(
                    (crop.shape[1]*3, crop.shape[0]*3), Image.Resampling.BICUBIC), 18, fill=255))
            for a, z in product((0, -.25, .25, .45, -.45), repeat=2):
                centers = a+(np.arange(modules+18)+.5)*(width+z-a)/modules
                if centers[-1] >= crop.shape[1] or centers[0] < 0:
                    continue
                sample = crop[:, centers.astype(int)]
                yield np.pad(np.repeat(np.repeat(sample, 3, axis=1), 2, axis=0), 18, constant_values=255)
            yield from _row_grid(crop, modules)
        for raster in decode():
            hits = zx.read_barcodes(raster, formats=zx.BarcodeFormat.PDF417,
                                    try_rotate=False, try_downscale=False, try_invert=False)
            if len(hits) == 1 and hits[0].valid:
                boxes.append(box)
                yield hits[0], box, 0, "stacked"
                break
        if len(boxes) >= 48:
            return


def read_symbols(image):
    from .label_designer_app import _zxing_position_box
    boxes = []
    for hit in zx.read_barcodes(image)[:48]:
        box = _zxing_position_box(hit, image.size)
        if not hit.valid or not box or box[0] >= box[2] or box[1] >= box[3]:
            continue
        boxes.append(box)
        yield hit, box, round(getattr(hit, "rotation", 0)) % 360, "direct"
    yield from retries(image, boxes)


def _family(kind):
    return {"gs1_128": "code128", "code39extended": "code39"}.get(kind, kind)


def _anchor(hint, w, h):
    a = hint["anchor"]
    u, v = (a % 3)/2, (a // 3)/2
    for _ in range(hint["rotation"]//90):
        u, v = 1-v, u
    return hint["x_mm"]-u*w, hint["y_mm"]-v*h


def missing_symbols(hints, codes, label, *, records=False):
    """Reserve unconfirmed, empty slots for known but unread objects.

    Match by family and geometry, not barcode order or text. Never guess a
    value from nearby OCR or treat a cached database field as a scan.
    """
    from . import label_designer_app as ui
    if len(hints) <= len(codes):
        return []
    edges = []
    for i, h in enumerate(hints):
        for j, item in enumerate(codes):
            if _family(h["barcode_type"]) != _family(item["barcode_type"]):
                continue
            x, y = _anchor(h, item["width"], item["height"])
            dist = abs(x-item["x"]) + abs(y-item["y"])
            edges.append((dist, i, j))
    paired, used = set(), set()
    for dist, i, j in sorted(edges):
        if i not in paired and j not in used and dist <= max(12, codes[j]["width"]*.4):
            paired.add(i)
            used.add(j)
    width, height = float(label["width_mm"]), float(label["height_mm"])
    missing = []
    for i, hint in enumerate(hints):
        if i in paired:
            continue
        if records:
            missing.append(hint)
            continue
        kind = hint["barcode_type"]
        # The file stores an anchor, not a reliable symbol extent.
        wide = kind not in ("maxicode", "micropdf417")
        w, h = (min(width*.34, 38), min(height*.08, 11)) if wide else (17, 12)
        if hint["rotation"] in (90, 270):
            h, w = w, h
        w, h = min(width, max(1, w)), min(height, max(1, h))
        x, y = _anchor(hint, w, h)
        x, y = min(max(0, x), width-w), min(max(0, y), height-h)
        item = ui._element("barcode", "", x, y, w, h, barcode_type="unconfirmed")
        item.update(review_source="btw", review_confirmed=False, rotation=hint["rotation"],
                    barcode_recognition=dict(method="unread", family=kind),
                    ocr_source_region=[x/width, y/height, min(1, (x+w)/width), min(1, (y+h)/height)])
        missing.append(item)
    return missing
