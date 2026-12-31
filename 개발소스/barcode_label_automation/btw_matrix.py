"""Recovery of sampled carrier grids. No text-only fallback for 2D symbols."""

import re

import numpy as np
from PIL import Image
import zxingcpp as zx

from .btw_pattern_data import PDF417, SIDE, CENTRE


def _bits(x, width):
    return ((np.asarray(x)[..., None] >> np.arange(width - 1, -1, -1)) & 1).astype(np.int8)


_WORDS = _bits(np.frombuffer(bytes.fromhex(PDF417), ">u2").astype(int).reshape(3, 929) * 2, 17)


def _maxi_image(g):
    # Recreate the staggered lattice around a standard finder for independent decoding.
    y, x = np.indices((332, 358))
    x, y = (x - 173) / 12, (y - 166) / 12
    rows = np.rint(y * 1.2).astype(int)
    col = np.rint(x + 14 - (rows % 2) * 0.5).astype(int)
    u, v = x + 14 - (rows % 2) * 0.5 - col, y - rows / 1.2
    mask = (
        (abs(u) < 0.419)
        & (abs(v) + abs(u) * 0.57735 < 0.51)
        & (abs(rows) <= 16)
        & (col >= 0)
        & (col < 30)
    )
    radius = np.hypot(x, y)
    rings = np.searchsorted([0.57, 1.31, 2.05, 2.79, 3.53, 4.27], radius)
    dark = np.where(
        radius < 4.27, np.isin(rings, [1, 3, 5]), mask & g[np.clip(rows + 16, 0, 32), np.clip(col, 0, 29)]
    )
    return (~dark).astype("uint8") * 255


def _maxi(p):
    if p.shape != (88, 90):
        return
    y, x = np.indices((33, 30))
    yy = np.rint(y * 8 / 3).astype(int)
    for tail in (29, 26, 25, 27, 28):
        xx = 3 * x + y % 2 - np.where(y % 2, x >= tail, x >= 10)
        grid = p[yy, xx] < 128
        if not grid[0, 28:30].all():
            continue
        hits = zx.read_barcodes(
            _maxi_image(grid),
            formats=zx.BarcodeFormat.MaxiCode,
            is_pure=True,
            try_downscale=False,
            try_rotate=False,
            try_invert=False,
        )
        if not hits:
            hits = zx.read_barcodes(_maxi_image(grid), formats=zx.BarcodeFormat.MaxiCode)
        if len(hits) == 1 and hits[0].valid:
            return hits[0]


def _linked_data(seq):
    # TLC39 extension. 4 columns x 8 rows, link flag 918 and 14 parity words.
    if len(seq) != 32 or seq[:2] != [918, 900] or seq[5] != 902:
        return
    if any(sum(v * pow(3, j * k, 929) for j, v in enumerate(reversed(seq))) % 929 for k in range(1, 15)):
        return
    prefix = [c for v in seq[2:5] for c in divmod(v, 30)]
    if max(prefix) > 25 or any(v >= 900 for v in seq[6:11]):
        return
    number = str(sum(v * 900**j for j, v in enumerate(reversed(seq[6:11]))))
    if not number.startswith("1"):
        return
    if seq[11] == 901 and max(seq[12:17]) <= 255 and seq[17] == 900:
        tail = bytes(seq[12:17]).decode("latin1")
    elif seq[11] == 900 and seq[16:18] == [900, 900]:
        chars = [c for v in seq[12:16] for c in divmod(v, 30)]
        if chars[:3] != [29, 22, 28] or chars[3] > 9 or chars[4] != 28 or max(chars[5:]) > 25:
            return
        tail = "*" + str(chars[3]) + "".join(chr(65 + c) for c in chars[5:])
    else:
        return
    return "".join(chr(65 + c) for c in prefix) + number[1:] + tail


def _linked_grid(seq):
    if len(seq) != 32 or not all(type(k) is int and 0 <= k < 929 for k in seq):
        raise ValueError("MicroPDF417 코드워드 오류")
    rows = []
    for j in range(8):
        l = _bits(SIDE[j], 10)
        m = _bits(CENTRE[j], 10)
        a, b, c, d = _WORDS[j % 3, seq[4 * j : 4 * j + 4]]
        rows.append(np.r_[l, a, b, m, c, d, l, 1])
    return np.asarray(rows, dtype=np.uint8)


def linked_render(meta, value, width, height):
    seq = meta.get("words")
    if not isinstance(seq, list):
        raise ValueError("MicroPDF417 원본이 없습니다.")
    grid = _linked_grid(seq)
    if _linked_data(seq) != value:
        raise ValueError("TLC39 연결 데이터가 변경되었습니다. 원본과 연결 규격을 확인하세요.")
    scale = min(width // 103, height // 20)
    if scale < 1:
        raise ValueError("MicroPDF417 영역이 너무 작습니다.")
    ink = np.repeat(np.repeat(grid, min(3 * scale, (height - 4 * scale) // 8), axis=0), scale, axis=1)
    stamp = Image.fromarray((1 - ink) * 255).convert("1")
    result = Image.new("1", (width, height), 1)
    result.paste(stamp, ((width - stamp.width) // 2, (height - stamp.height) // 2))
    result.info["module_dots"] = scale
    return result


def _micro(gray, x, y):
    edges = []
    rows = []
    bottom = y
    for i in range(y, min(y + 220, len(gray))):
        line = gray[i, x : x + 1600] < 128
        p = np.flatnonzero(np.diff(np.pad(line, 1)))
        if len(p) < 52 or p[0] != 0 or (len(p) > 52 and p[52] - p[51] < 6):
            break
        if not 99 <= p[51] <= 1500:
            break
        if not edges or not np.array_equal(p[:52], edges[-1]):
            edges.append(p[:52])
            if len(edges) > 8:
                return
        bottom = i + 1
    if len(edges) != 8:
        return
    seq = []
    for j, row in enumerate(edges):
        patterns = _WORDS[j % 3]
        limits = (1 + np.nonzero(patterns[:, 1:] != patterns[:, :-1])[1]).reshape(-1, 7)
        for k in (6, 14, 28, 36):
            observed = (row[k + 1 : k + 8] - row[k]) / (row[k + 8] - row[k]) * 17
            seq.append(int(np.argmin(((limits - observed) ** 2).sum(1))))
    payload = _linked_data(seq)
    if not payload or not payload.isascii():
        return
    for line, original in zip(_linked_grid(seq), edges):
        pts = np.flatnonzero(np.diff(np.pad(line, 1)))
        if np.max(abs(original - original[-1] * pts / 99)) > 3:
            return
    return payload, seq, (x, y, x + int(edges[0][-1]), bottom)


def _fit(rows, n, phase, end, gain):
    h, width = rows.shape
    pitch = (width + end - phase) / (17 * n)
    decoded = np.zeros((h, n - 1), int)
    for j in range(1, n):
        left = phase + j * 17 * pitch
        xx = np.arange(round(left), min(width, round(left + 17 * pitch)))
        idx = np.clip(((xx + 0.5 - left) / pitch).astype(int), 0, 16)
        patterns = _WORDS[:, :, idx].copy()
        if gain:
            idx2 = np.clip(((xx + 0.5 - left + gain) / pitch).astype(int), 0, 16)
            patterns &= _WORDS[:, :, idx2]
        for k in range(3):
            cost = (1 - 2 * patterns[k]) @ rows[k::3, xx].astype(np.int8).T
            cost = cost + patterns[k].sum(1)[:, None]
            decoded[k::3, j - 1] = cost.argmin(0)
    return decoded


def _pdf(gray, x, y, anchor):
    from .btw_codes import _stacked_regions

    for box, w, modules in _stacked_regions(gray):
        l, t, r, b = box
        if (
            abs(l + (r - l) * (anchor % 3) / 2 - x) > 3
            or abs(t + (b - t) * (anchor // 3) / 2 - y) > 3
            or w / modules < 1
            or modules > 340
        ):
            continue
        crop = gray[t:b, l : l + w] < 128
        limits = np.r_[0, np.flatnonzero((crop[1:] != crop[:-1]).any(1)) + 1, len(crop)]
        steps = np.diff(limits)
        if np.median(steps) >= 3:
            limits = np.r_[limits[:-1][steps > 1], limits[-1]]
        rows = crop[limits[:-1]]
        h = len(rows)
        if not 3 <= h <= 90:
            continue
        for phase, end, gain in [(0, -0.6, 0), (-0.2, -0.2, 0.33), (0, 0, 0), (0.2, 0, 0.2)]:
            idx = _fit(rows, modules // 17, phase, end, gain)
            words = _WORDS[(np.arange(h) % 3)[:, None], idx].reshape(h, -1)
            grid = np.column_stack(
                [np.tile(_bits(0x1FEA8, 17), (h, 1)), words, np.tile(_bits(0x3FA29, 18), (h, 1))]
            )
            a = (1 - grid.astype(np.uint8)).repeat(4, 1).repeat(12, 0) * 255
            hits = zx.read_barcodes(
                np.pad(a, 32, constant_values=255),
                formats=zx.BarcodeFormat.PDF417,
                try_rotate=False,
                try_downscale=False,
                try_invert=False,
                is_pure=True,
            )
            if len(hits) == 1 and hits[0].valid and hits[0].bytes.startswith(b"[)>\x1e"):
                return hits[0], box


def matrix_item(h, gray, image, label, x, y):
    from .btw_recovery import _place
    from .btw_edit import _symbols

    kind = h["barcode_type"]
    if kind == "micropdf417":
        result = _micro(gray, x, y)
        if result:
            text, words, box = result
            return _place(label, image, box, kind, text, "tlc39", words=words)
    if kind == "pdf417":
        result = _pdf(gray, x, y, h["anchor"])
        if not result:
            from .btw_pdf_grid import recover_grid

            result = recover_grid(gray, h, x, y)
        if result:
            hit, box = result
            return next((e for e, _ in _symbols(image, label, readings=[(hit, box, 0, "stacked")])), None)
    if kind == "maxicode":
        hit = _maxi(gray[y + 1 : y + 89, x + 1 : x + 91])
        if not hit or not hit.bytes.isascii():
            return
        mode = str(hit.extra.get("ECLevel"))
        match = re.fullmatch(
            r"(\[\)>\x1e01\x1d[0-9]{2})([^\x1d]+)\x1d(\d{3})\x1d(\d{3})\x1d(.+)",
            hit.bytes.decode("ascii"),
            re.S,
        )
        if mode not in ("2", "3") or not match:
            return
        prefix, post, country, service, body = match.groups()
        if not re.fullmatch("[0-9]{1,9}" if mode == "2" else "[A-Z0-9 ]{6}", post):
            return
        e = _place(
            label,
            image,
            (x, y, x + 90, y + 89),
            kind,
            prefix + body,
            "hex_grid",
            hit.symbology_identifier,
        )
        e["barcode_options"].update(mode=int(mode), primary=post + country + service)
        e["barcode_recognition"]["raw_hex"] = hit.bytes.hex()
        return e
