"""Last pass on independently located BTW records. Results always require review."""

from __future__ import annotations

from itertools import islice
import re
import struct

import numpy as np
import zxingcpp as zx

from . import btw_codes as bc
from .btw_pattern_data import CODE128

_WORD = np.frombuffer(CODE128.encode(), dtype=np.uint8).astype(int).reshape(106, 6) - 48
_RATIOS = np.arange(2, 3.11, 0.05)
_FORMAT = re.compile(r"\(?([0-9]{2,4})\)\s*([A-Za-z0-9-]{3,32})")


def field_pool(data):
    """Bounded literal suggestions only. Do not retain them in the resulting file."""
    from .btw_fields import _value

    found = {}
    for m in islice(re.finditer(b"\xff\xfe\xff", data), 16000):
        at = m.start()
        if at + 4 > len(data) or not 1 <= data[at + 3] <= 56:
            continue
        try:
            value, _ = _value(data, at)
        except (IndexError, ValueError, struct.error):
            continue
        if value in ("999999", "0123456789ABC", "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
            continue
        if re.fullmatch(r"[A-Za-z0-9_ .-]{1,48}", value):
            found[value] = None
        if len(found) >= 512:
            break
    return tuple(found)


def _distance(ink, runs, variable=False):
    """Pixels disagreeing with a re-encoded candidate after subpixel registration."""
    n = len(ink)
    if variable:
        wide = np.r_[0, (runs > 1).cumsum()]
        grid = np.arange(len(runs) + 1) + wide * (_RATIOS[:, None] - 1)
    else:
        grid = np.r_[0, runs.cumsum()][None, :]
    a, b = np.meshgrid(np.arange(-0.8, 0.81, 0.2), np.arange(-0.8, 0.81, 0.2))
    a, b = a.reshape(-1, 1, 1), b.reshape(-1, 1, 1)
    edges = np.rint(grid * (n + b - a) / grid[:, -1:] + a).astype(int)
    curve = np.r_[0, np.cumsum(np.where(ink, 1, -1))]
    marks = curve[np.clip(edges, 0, n)]
    match = (marks[:, :, 1::2] - marks[:, :, ::2]).sum(2)
    return int(ink.sum() - match.max())


def _patterns128(value, gs):
    for cutoff in (4, 6, 8, 100):
        for start in (105, 104, 103):
            if start == 105 and not value[:2].isdigit():
                continue
            if start == 103 and any(ord(c) > 95 for c in value):
                continue
            tokens = [start] + [102] * gs
            mode = start
            pos = 0
            while pos < len(value):
                digits = len(re.match("[0-9]*", value[pos:])[0])
                if mode == 105 and digits < 2:
                    tokens.append(100)
                    mode = 104
                if mode != 105 and pos and digits >= cutoff and digits % 2 == 0:
                    tokens.append(99)
                    mode = 105
                if mode == 105:
                    tokens.append(int(value[pos : pos + 2]))
                    pos += 2
                else:
                    tokens.append(ord(value[pos]) - 32)
                    pos += 1
            tokens.append((start + sum(j * t for j, t in enumerate(tokens[1:], 1))) % 103)
            yield np.r_[_WORD[tokens].ravel(), [2, 3, 3, 1, 1, 1, 2]]


def _linear(hint, ink, ocr):
    from . import label_designer_app as ui

    kind = hint["barcode_type"]
    local = hint.get("local", ())
    saved = hint.get("candidate", "")
    pool = hint.get("shared", ())
    width = len(ink)
    choices = {}

    def consider(value, seq, gs=False, variable=False):
        error = _distance(ink, seq, variable)
        if error < choices.get((value, gs), (width,))[0]:
            choices[value, gs] = error, seq

    if kind in ("code39", "code39extended"):
        if saved:
            prefix, digits = re.fullmatch(r"(.*?)([0-9]*)", saved).groups()
            values = [saved]
            if digits and prefix:
                values += [prefix + digits.zfill(k) for k in range(len(digits) + 1, 21)]
        else:
            values = list(
                dict.fromkeys(
                    [s for s in local if s in pool]
                    + [s for s in pool if re.fullmatch("[A-Z0-9-]{3,35}", s)]
                )
            )
        for s in values[:100]:
            word = "".join("+" + c.upper() if c.islower() else c for c in s)
            if not 0.59 < width / ((len(word) + 2) * 15) < 1.6 or not set(word) <= set(
                ui._CODE39_PATTERNS
            ) - {"*"}:
                continue
            consider(s, np.array(ui._code39_module_widths(word, 3)), variable=True)
    elif kind in ("code128", "gs1_128"):
        values = {(saved, False)} if saved else set()
        if not saved:
            digits = [s for s in pool if s.isdigit() and 6 <= len(s) <= 36][:48]
            values.update((s, False) for s in digits)
            prefixes = [s for s in local if s.isdigit() and 2 <= len(s) <= 3][:4]
            for pre in prefixes:
                values.update((pre + s, False) for s in digits if len(s) >= 12)
                for line in ocr:
                    for ai, item in _FORMAT.findall(line):
                        if ai == pre:
                            values.add((ai + item, True))
            parts = [s for s in local if re.fullmatch(r"[A-Z0-9]{2,16}", s)]
            if 2 <= len(parts) <= 4:
                values.add(("".join(parts), False))
        if len(values) > 180:
            return
        for s, gs in sorted(values):
            if not re.fullmatch(r"[ -~]{2,48}", s):
                continue
            seen = set()
            for seq in _patterns128(s, gs):
                if seq.tobytes() in seen or not 0.48 <= width / seq.sum() <= 2.6:
                    continue
                seen.add(seq.tobytes())
                consider(s, seq, gs)
    if not choices:
        return
    order = sorted(choices, key=lambda k: choices[k][0])
    value, gs = order[0]
    error, seq = choices[order[0]]
    limit = 0.18 if saved and saved in ocr else 0.125
    if error > limit * width or (len(order) > 1 and choices[order[1]][0] - error < max(3, 0.035 * width)):
        return
    fmt = zx.BarcodeFormat.Code128 if "128" in kind else zx.BarcodeFormat.Code39
    hit = bc._read(seq, fmt)
    if hit and hit.bytes == value.encode("ascii") and (hit.symbology_identifier == "]C1") == gs:
        return hit, error


def _place(label, image, box, kind, text, method, aim="", **data):
    from . import label_designer_app as ui, btw_edit

    mm = ui._pixel_box_to_label_mm(box, image.size, label, pad_mm=0.4)
    item = ui._element("barcode", text, *mm, font_size=8, align="center", barcode_type=kind)
    item["barcode_options"]["human_readable"] = False
    item.update(
        review_source="code_read",
        review_confirmed=False,
        ocr_source_region=btw_edit.region(box, image.size),
        barcode_recognition=dict(method=method, aim=aim, raw_hex=text.encode("ascii").hex(), **data),
    )
    return item


def postal(gray, x, y):
    """Measure full/half bars, frame, pitch, two-of-five groups and Mod 10."""
    for row in range(min(y, len(gray) - 1), max(0, y - 10), -1):
        spans = np.flatnonzero(np.diff(np.pad(gray[row] < 128, 1))).reshape(-1, 2)
        spans = spans[spans[:, 1] <= x + 2]
        if not len(spans) or abs(spans[-1, 1] - x) > 2:
            continue
        for count in (62, 52, 32):
            if len(spans) < count:
                continue
            bars = spans[-count:]
            pitch = np.diff(bars[:, 0])
            if pitch.min() < 2 or pitch.max() - pitch.min() > 1:
                continue
            upper = gray[max(0, row - 60) : row + 1, bars[:, 0]] < 128
            heights = upper[::-1].cumprod(0).sum(0)
            if heights.min() < 2 or heights.max() < heights.min() * 1.6:
                continue
            tall = heights > (heights.min() + heights.max()) / 2
            if not (tall[0] and tall[-1]) or not (tall[1:-1].reshape(-1, 5).sum(1) == 2).all():
                continue
            digits = (tall[1:-1].reshape(-1, 5) @ [7, 4, 2, 1, 0]) % 11
            if sum(digits) % 10:
                continue
            return "".join(map(str, digits[:-1])), tuple(
                map(int, (bars[0, 0], row + 1 - heights.max(), x, row + 1))
            )


def recover(image, hints, codes, label, content):
    from . import btw_edit
    from .btw_matrix import matrix_item

    missing = bc.missing_symbols(hints, codes, label, records=True)
    if not missing or image.width * image.height > 4000000:
        return []
    gray = np.asarray(image.convert("L"))
    bands = list(bc._bands(gray))
    ocr = [e.get("text", "") for e in content if e.get("type") == "text"][:180]
    out = []
    for h in missing[:48]:
        if h["rotation"]:
            continue
        x = round(h["x_mm"] * image.width / float(label["width_mm"]))
        y = round(h["y_mm"] * image.height / float(label["height_mm"]))
        if not 0 <= x <= image.width or not 0 <= y <= image.height:
            continue
        kind, anchor = h["barcode_type"], h["anchor"]
        item = _sscc_reference(h, codes, label, content, image, x, y)
        if item:
            out.append(item)
            continue
        if kind in ("code39", "code39extended", "code128", "gs1_128"):
            for (l, t, r, b), runs in bands:
                if (
                    abs(l + (r - l) * (anchor % 3) / 2 - x) > 2
                    or abs(t + (b - t) * (anchor // 3) / 2 - y) > 2
                    or r - l > 1200
                ):
                    continue
                result = _linear(h, gray[t, l:r] < 128, ocr)
                if result:
                    hit, error = result
                    reading = [(hit, (l, t, r, b), 0, "pattern_match")]
                    item = next((e for e, _ in btw_edit._symbols(image, label, readings=reading)), None)
                    if item:
                        if item["barcode_type"] in ("code39", "code39extended"):
                            item["barcode_options"]["quiet_zone"] = 1
                        item["barcode_recognition"].update(pixel_errors=error, pixels=r - l)
                        break
        if kind == "itf":
            result = _itf(gray, h, x, y)
            if result:
                hit, box = result
                item = next(
                    (
                        e
                        for e, _ in btw_edit._symbols(
                            image, label, readings=[(hit, box, 0, "overlap_match")]
                        )
                    ),
                    None,
                )
        if kind == "code39" and any(
            e.get("barcode_recognition", {}).get("method") == "tlc39" for e in out
        ):
            box = _marker(gray, h, x, y)
            if box:
                item = _place(label, image, box, "code39", h["candidate"], "tlc39_marker")
        if kind == "postnet" and anchor == 8:
            result = postal(gray, x, y)
            if result:
                value, box = result
                item = _place(label, image, box, kind, value, "postnet")
        if not item:
            item = matrix_item(h, gray, image, label, x, y)
        if item and not any(
            bc.overlap(item["ocr_source_region"], e["ocr_source_region"]) > 0.65
            for e in codes + out
            if e.get("ocr_source_region")
        ):
            out.append(item)
    return out


def _marker(gray, h, x, y):
    """A TLC39 terminal character is one nine-run glyph with no star guards."""
    from . import label_designer_app as ui

    value = h.get("candidate", "")
    if value != "T" or y >= len(gray) or x >= gray.shape[1]:
        return
    spans = np.flatnonzero(np.diff(np.pad(gray[y, x : x + 360] < 128, 1)))
    if len(spans) < 10 or spans[0] or (len(spans) > 10 and spans[10] - spans[9] < 10):
        return
    widths = np.diff(spans[:10])
    narrow = np.where(widths > np.median(widths) * 1.5, "w", "n")
    if "".join(narrow) != ui._CODE39_PATTERNS[value]:
        return
    end = x + int(spans[9])
    same = (gray[:, x:end] == gray[y, x:end]).all(1)
    top, bottom = y, y + 1
    while top and same[top - 1]:
        top -= 1
    while bottom < len(gray) and same[bottom]:
        bottom += 1
    if bottom - top >= 2 * (end - x):
        return (x, top, end, bottom)


def marker_render(text, width, height):
    from . import label_designer_app as ui
    from PIL import Image

    if text != "T":
        raise ValueError("TLC39 끝 표식은 단독 바코드로 변경할 수 없습니다.")
    runs = [3 if c == "w" else 1 for c in ui._CODE39_PATTERNS[text]]
    step = width // sum(runs)
    if step < 1:
        raise ValueError("TLC39 표식 영역이 너무 작습니다.")
    a = np.repeat(np.arange(9, dtype="uint8") % 2, runs) * 255
    stamp = Image.fromarray(np.tile(np.repeat(a, step), (height, 1))).convert("1")
    result = Image.new("1", (width, height), 1)
    result.paste(stamp, ((width - stamp.width) // 2, 0))
    result.info["module_dots"] = step
    return result


def _itf(gray, h, x, y):
    from . import label_designer_app as ui

    if h["anchor"] != 6 or y < 15 or x + 32 >= gray.shape[1]:
        return
    # Two symbols can overlap in the original. Only accept a unique local
    # literal, the visible right guard and a close fit of the entire row.
    values = [s for s in h.get("local", ()) if re.fullmatch("[0-9]{4,24}", s) and not len(s) % 2]
    if len(values) != 1:
        return
    seq = np.asarray(ui._itf_module_widths(values[0], 3))
    row = y - 5
    edges = np.flatnonzero(np.diff(np.pad(gray[row, x:] < 128, 1)))
    if not 10 <= len(edges) <= 250:
        return
    for end in edges[1::2]:
        if end < 45 or end > 1600:
            continue
        if _distance(gray[row, x : x + end] < 128, seq, True) > end * 0.085:
            continue
        stop = x + int(end)
        region = gray[:, x + int(end) // 3 : stop]
        same = (region == region[row]).all(1)
        top = row
        while top and same[top - 1]:
            top -= 1
        if row - top < 10:
            return
        hit = bc._read(seq, zx.BarcodeFormat.ITF)
        if hit and hit.bytes == values[0].encode("ascii"):
            return hit, (x, top, stop, y)


def _sscc_reference(h, codes, label, content, image, x, y):
    """Shared AI 00 object whose visible content is an SSCC human-readable line."""
    from . import label_designer_app as ui

    if not h.get("shared_name") or h.get("candidate") != "00" or h["anchor"] != 1:
        return
    existing = [
        e
        for e in codes
        if e.get("barcode_type") == "gs1_128"
        and len(e.get("gs1_elements", [])) == 1
        and e["gs1_elements"][0].get("ai") == "00"
    ]
    if len(existing) != 1:
        return
    code = existing[0]
    value = code["gs1_elements"][0]["value"]
    if not re.fullmatch("[0-9]{18}", value):
        return
    for line in content:
        box = line.get("ocr_source_region")
        if (
            box
            and line.get("type") == "text"
            and "".join(line["text"].split()) == value
            and abs((box[0] + box[2]) * 0.5 * image.width - x) < 8
            and abs(box[1] * image.height - y) < 8
        ):
            w = min(float(label["width_mm"]), code["width"])
            left = min(float(label["width_mm"]) - w, max(0, h["x_mm"] - w / 2))
            element = ui._element(
                "barcode",
                code["text"],
                left,
                h["y_mm"],
                w,
                line["height"],
                barcode_type="gs1_128",
            )
            element["barcode_options"]["human_readable"] = False
            element.update(
                printable=False,
                review_source="code_read",
                review_confirmed=False,
                gs1_elements=[dict(code["gs1_elements"][0])],
                ocr_source_region=list(box),
                barcode_recognition=dict(method="shared_sscc", family="gs1_128"),
            )
            return element
