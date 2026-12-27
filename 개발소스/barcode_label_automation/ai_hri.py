"""Local comparison of a printed caption with its own decoded 1D symbol."""
from __future__ import annotations

from hashlib import sha256
import json
import re

from PIL import Image, ImageOps

from . import ai_review


def paired_symbol(item, elements):
    group = item.get("group_id")
    if not group or item.get("locked") or item.get("part") != "hri" or item.get("type") != "text":
        return None
    members = [e for e in elements if e.get("group_id") == group]
    captions = [e for e in members if e.get("part") == "hri"]
    symbols = [e for e in members if e.get("type") in ai_review.CODES]
    if len(captions) != 1 or captions[0] is not item or len(symbols) != 1:
        return None
    code = symbols[0]
    if any(not e.get("ai_import") or e.get("rotation") or e.get("ai_clipped")
           or e.get("ai_possible_duplicate") or not e.get("id")
           or sum(other.get("id") == e["id"] for other in elements) != 1
           or any(e.get(k) for k in ("field", "prefix", "suffix", "serialization", "gs1_elements", "udi_data"))
           for e in (item, code)):
        return None
    if (code.get("type") != "barcode" or code.get("barcode_type") not in ("code39", "code128")
            or code.get("review_image_path") != item.get("review_image_path")
            or not isinstance(code.get("barcode_recognition"), dict)):
        return None
    value = code.get("text", "")
    if (not isinstance(value, str) or not value.strip() or len(value) > 128 or not value.isprintable()
            or not value.isascii() or "{{" in value or "}}" in value
            or code["barcode_recognition"].get("raw_hex") != value.encode("ascii").hex()):
        return None
    try:
        ai_review._check_symbol(code)
    except (ValueError, TypeError):
        return None
    return code


def _adjacent(item, code):
    x, y, w, h = (item[k] for k in ("x", "y", "width", "height"))
    a, b, c, d = (code[k] for k in ("x", "y", "width", "height"))
    overlap = min(x+w, a+c) - max(x, a)
    gap = max(y-b-d, b-y-h)
    return overlap >= .72 * min(w, c) and -.15 <= gap <= min(2., .7*d)


def _pixels(image, item, label):
    sx = image.width / label["width_mm"]
    sy = image.height / label["height_mm"]
    x, y = item["x"] * sx, item["y"] * sy
    w, h = item["width"] * sx, item["height"] * sy
    if w < 4 or h < 3:
        return None
    margin = max(1, round(h * .1))
    return [max(0, round(x)-2*margin), max(0, round(y)-margin),
            min(image.width, round(x+w)+2*margin), min(image.height, round(y+h)+margin)]


def _stamp(item, code, box, crop):
    fields = [item["id"], item["group_id"], code["id"], code["ai_original_stamp"], box]
    check = sha256(json.dumps(fields).encode())
    check.update(crop.tobytes())
    return check.hexdigest()


def reference(data):
    """Accept only the four original pixel boundaries and a comparison stamp."""
    if not isinstance(data, dict):
        return None
    box = data.get("box")
    if (not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box)
            or not (0 <= box[0] < box[2] and 0 <= box[1] < box[3])
            or not isinstance(data.get("stamp"), str) or not re.fullmatch("[0-9a-f]{64}", data["stamp"])):
        return None
    return {"box": list(box), "stamp": data["stamp"]}


def bind(image, label, elements):
    """Freeze original image coordinates at import. Never re-bind an edited document."""
    for item in elements:
        if item.get("part") != "hri" or item.get("ai_hri_ref"):
            continue
        code = paired_symbol(item, elements)
        if code is None or not _adjacent(item, code):
            continue
        if any(e is not code and e.get("type") in ai_review.CODES and _adjacent(item, e)
               for e in elements):
            continue
        box = _pixels(image, item, label)
        if not box or box[0] >= box[2] or box[1] >= box[3]:
            continue
        crop = image.crop(tuple(box)).convert("RGB")
        item["ai_hri_ref"] = {"box": box, "stamp": _stamp(item, code, box, crop)}


def comparison(image, item, elements):
    """Return a fresh view, never change text or approve the review."""
    ref = reference(item.get("ai_hri_ref"))
    code = paired_symbol(item, elements)
    if not ref or not code or image is None:
        return None
    box = ref["box"]
    if box[2] > image.width or box[3] > image.height:
        return None
    crop = image.crop(tuple(box)).convert("RGB")
    if ref["stamp"] != _stamp(item, code, box, crop):
        return None
    return crop, code["text"]


def difference(current, decoded):
    if current == decoded:
        return "현재 입력과 바코드 판독값이 같습니다."
    def character(text, i):
        if i >= len(text):
            return "끝"
        return {" ": "공백", "\n": "줄바꿈", "\t": "탭"}.get(text[i], repr(text[i]))
    i = next((j for j, (a, b) in enumerate(zip(current, decoded)) if a != b),
             min(len(current), len(decoded)))
    return (f"첫 차이  {i+1}번째 글자   {character(current, i)} → {character(decoded, i)}"
            f"    ·    입력 {len(current)}자 / 판독 {len(decoded)}자")


def reread(crop, base_dir, cancelled=lambda: False):
    """Two independent segmentation modes. No expected string, substitutions or voting."""
    from . import label_designer_app as host
    scale = min(4, 1600/crop.width, 160/crop.height)
    size = (max(1, round(crop.width*scale)), max(1, round(crop.height*scale)))
    detail = ImageOps.autocontrast(crop.convert("L")).resize(size, Image.Resampling.LANCZOS)
    tile = ImageOps.expand(detail, border=18, fill=255)
    token = host._OCR_LANGUAGE.set("eng")
    try:
        values = []
        for mode in ("7", "13"):
            if cancelled():
                break
            result = host._run_tesseract_stdout(tile, base_dir=base_dir,
                                                args=["--psm", mode], timeout_seconds=4)
            if not result:
                break
            value = result[0].rstrip("\r\n\f")
            if (value.strip() and len(value) <= 128 and value.isprintable()
                    and "{{" not in value and "}}" not in value and value not in values):
                values.append(value)
        return tuple(values)
    except (ValueError, OSError):
        return ()
    finally:
        host._OCR_LANGUAGE.reset(token)
