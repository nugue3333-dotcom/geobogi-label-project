"""Offline OCR on a separate contrast mask for labels with repeated linear symbols."""
from __future__ import annotations

from collections import defaultdict
import csv
import io
from uuid import uuid4

from PIL import Image

from .ai_bands import detect
from .ai_vision import _read


def _words(tsv, size):
    lines = defaultdict(list)
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        value = (row.get("text") or "").strip()
        if row.get("level") != "5" or not value:
            continue
        try:
            score = float(row["conf"])
            x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            key = tuple(row[k] for k in ("block_num", "par_num", "line_num"))
        except (KeyError, TypeError, ValueError):
            continue
        if (not 20 <= score <= 100 or min(x, y) < 0 or min(w, h) < 2
                or x+w > size[0] or y+h > size[1] or "{{" in value or "}}" in value):
            continue
        lines[key].append((x, y, x+w, y+h, value, score))
    return sorted((sorted(words) for words in lines.values()), key=lambda ws: (ws[0][1], ws[0][0]))


def _line(words, mask, label, host):
    value = " ".join(w[4] for w in words)
    score = min(w[5] for w in words)
    if not any(c.isalnum() for c in value) or len(value) > 4096 or (len(value) == 1 and score < 50):
        return None
    x, y = min(w[0] for w in words), min(w[1] for w in words)
    r, b = max(w[2] for w in words), max(w[3] for w in words)
    # Some sparse TSV baselines include extra blank rows up to the next symbol.
    ink = mask.crop((x, y, r, b)).point(lambda n: 255-n).getbbox()
    if not ink:
        return None
    box = x + ink[0], y + ink[1], x + ink[2], y + ink[3]
    mm = host._pixel_box_to_label_mm(box, mask.size, label)
    e = host._element("text", value, *mm, font_size=max(7, min(48, round(mm[3] * 9))))
    if score < 70:
        e["ai_low_confidence"] = True
    return e


def _link(lines, codes):
    """Use only unique, local matches. Never replace OCR text with decoded bytes."""
    pairs = defaultdict(list)
    for line in lines:
        x, y, w, h = (line[k] for k in ("x", "y", "width", "height"))
        for code in codes:
            a, b, c, d = (code[k] for k in ("x", "y", "width", "height"))
            if min(x+w, a+c) - max(x, a) < min(w, c)*.72:
                continue
            value, payload = line["text"], code["text"]
            # A nearby numeric caption can be wrong by one or two OCR characters.
            below = -.15 <= y-b-d <= min(2., .7*d)
            above = -.15 <= b-y-h <= min(2., .7*d)
            if code.get("ai_separated"):
                if (not below or len(value) != len(payload) or len(value) < 4
                        or sum(a != b for a,b in zip(value, payload)) > max(1, len(value)//5)):
                    continue
                part = "hri"
            elif (above or below) and (value == payload or value.endswith(" " + payload)):
                part = "hri" if value == payload else "value"
            else:
                continue
            pairs[code["id"]].append((line, part))
    for code in codes:
        matches = pairs[code["id"]]
        if len(matches) != 1:
            continue
        line, part = matches[0]
        if sum(1 for group in pairs.values() for other, _ in group if other is line) != 1:
            continue
        group_id = uuid4().hex
        line.update(part=part, group_id=group_id)
        code["group_id"] = group_id
        prefix = line["text"].split(":", 1)[0].upper().replace(".", "").strip()
        role = {"MODEL NO": "model", "SERIAL NO": "serial", "PART NO": "part_number"}.get(prefix)
        if role:
            line["role"] = code["role"] = role


def _letter_region(box, pixels, lines, label, host):
    """An undecoded stripe remains a blocking placeholder unless text explains it."""
    import numpy as np
    x, y, r, b = box
    strip = np.asarray(pixels.crop(box)) <= 160
    if not strip.size:
        return False
    density = strip.mean(axis=0)
    if np.minimum(density, 1-density).mean() < .18:
        return False
    x, y, w, h = host._pixel_box_to_label_mm(box, pixels.size, label)
    for line in lines:
        if line.get("ai_low_confidence") or len(line["text"]) < 4:
            continue
        a, b = line["x"], line["y"]
        dx = min(x+w, a+line["width"]) - max(x, a)
        dy = min(y+h, b+line["height"]) - max(y, b)
        if dx >= w*.8 and dy >= h*.65:
            line["ai_stripe_text"] = True
            return True
    return False


def _sparse(image, label, host, base_dir):
    import cv2
    import numpy as np
    gray = image.convert("L")
    hits = detect(gray)
    if not any(d.parent is not None for d in hits) or len(hits) > 32:
        return None
    reads = [_read(d.code, gray, label["width_mm"], label["height_mm"], d) for d in hits]
    if any(r.angle != 0 or r.key not in ("code39", "code128") for r in reads):
        return None
    _, data = cv2.threshold(np.asarray(gray), 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    codes = []
    for hit, read in zip(hits, reads):
        x, y, right, bottom = hit.box
        # Remove only bars and their blurred edges on this working copy.
        dy = min(5, max(1, round((bottom-y)*.15)))
        data[max(0,y-dy):bottom+dy, max(0,x-3):right+3] = 255
        e = host._element("barcode", read.value, *read.box, barcode_type=read.key)
        if hit.parent is not None:
            e["ai_separated"] = True
        codes.append(e)
    mask = Image.fromarray(data)
    result = host._run_tesseract_stdout(mask, base_dir=base_dir, args=["--psm","11","tsv"], timeout_seconds=15)
    if not result:
        return None
    text, size = result
    mask = mask.resize(size, Image.Resampling.NEAREST)
    lines = [e for words in _words(text, size) if (e := _line(words, mask, label, host))]
    if not lines or len(lines) > 120:
        return None
    host._mark_review_candidates(lines, "ocr_estimate")
    _link(lines, codes)
    analysis = host._analysis_grayscale_image(image)
    excluded = tuple(host._scale_pixel_box(d.box, image.size, analysis.size) for d in hits)
    # Do not silently drop unread symbols. Only remove a heuristic candidate
    # when its vertical profile and an independent word box both identify text.
    candidates, boxes = host._probable_1d_barcode_elements_from_analysis(analysis, label,
                                                                      exclude_pixel_boxes=excluded)
    unknown = []
    for item, box in zip(candidates, boxes):
        if not _letter_region(box, analysis, lines, label, host):
            item.update(barcode_type="unknown", text="미해독", review_source="placeholder")
            unknown.append(item)
    return [*lines, *codes, *unknown]


def recognize(image, label, *, base_dir):
    from . import label_designer_app as host
    if not host._prefer_ocr_text() and image.width * image.height <= 16_777_216:
        try:
            elements = _sparse(image, label, host, base_dir)
        except ImportError:
            elements = None
        if elements:
            return elements
    return host._design_template_elements_from_image(image, label, base_dir=base_dir)
