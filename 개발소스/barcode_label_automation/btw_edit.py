"""Recover visible items from a validated local preview as an unconfirmed draft."""
from __future__ import annotations

import io
import struct
from pathlib import Path
from PIL import Image, ImageDraw

from .artist_picture import _encode
from .bartender_preview import read_preview_stream


def preview(path: Path):
    if path.suffix.lower() != ".btw":
        return None
    try:
        with path.open("rb") as source:
            raw = source.read(16 * 1024 * 1024 + 1)
        if len(raw) > 16 * 1024 * 1024:
            return None
        end = raw.index(b"\x1a", 0, 4096)
        version = struct.unpack_from("<I", raw, end + 1)[0]
        image = read_preview_stream(io.BytesIO(raw), reference_only=version != 88634)
        lo, hi = image.convert("L").getextrema()
        if (image.info.get("btw_size_hint") and min(image.size) >= 24
                and lo < 200 and hi - lo > 30):
            return image
    except (ValueError, OSError, struct.error, Image.DecompressionBombError):
        return None


def proof(image):
    small = image.convert("RGB")
    small.thumbnail((1800, 1800))
    while True:
        try:
            return _encode(small, "BTW")
        except ValueError:
            if max(small.size) <= 512:
                raise
            small.thumbnail((max(small.size)//2,) * 2)


def region(box, size):
    return [v / n for v, n in zip(box, size * 2)]


def _symbols(image, label):
    from . import label_designer_app as ui
    kinds = {"Code 39": "code39", "Code 39 Extended": "code39extended", "Code 128": "code128",
             "ITF": "itf", "PDF417": "pdf417", "MicroPDF417": "micropdf417", "QR Code": "qr",
             "Data Matrix": "datamatrix", "EAN-13": "ean13", "EAN-8": "ean8", "UPC-A": "upca",
             "UPC-E": "upce", "Aztec": "aztec", "Code 93": "code93", "Codabar": "codabar"}
    for result, box in _detected(image, ui):
        kind = kinds.get(str(result.format), "unconfirmed")
        aim, raw = result.symbology_identifier, bytes(result.bytes)
        if aim in ("]C1", "]d2", "]Q3"):
            kind = {"code128": "gs1_128", "datamatrix": "gs1_datamatrix",
                    "qr": "gs1_qr"}.get(kind, "unconfirmed")
        if "{{" in result.text or "}}" in result.text:
            continue
        mm = ui._pixel_box_to_label_mm(box, image.size, label, pad_mm=.4)
        el = ui._element("barcode", result.text, *mm, font_size=8, align="center", barcode_type=kind)
        el["barcode_options"]["human_readable"] = False
        el.update(review_source="code_read", review_confirmed=False, ocr_source_region=region(box, image.size),
                  barcode_recognition=dict(aim=aim, raw_hex=raw.hex(), content_type=str(result.content_type)))
        angle = round(getattr(result, "rotation", 0)) % 360
        if angle in (90, 180, 270):
            el["rotation"] = angle
        if kind in ui.GS1_TYPES:
            try:
                parsed = ui.parse_gs1(raw.decode("ascii"))
                el["gs1_elements"] = [dict(ai=x.ai, value=x.value, source_field="") for x in parsed]
                el["text"] = ui.build_gs1(parsed).hri
            except (ValueError, UnicodeError) as exc:
                el["recognition_error"] = str(exc)
        yield el, box


def _lines(tsv, size):
    groups = []
    last = None
    for line in tsv.splitlines():
        row = line.split("\t", 11)
        if len(row) != 12 or row[0] != "5":
            continue
        try:
            x, y, w, h = map(int, row[6:10])
            score = round(float(row[10]))
        except (ValueError, OverflowError):
            continue
        word = row[11].strip()
        if (not word or score < 30 or min(w, h) < 1 or min(x, y) < 0
                or x+w > size[0] or y+h > size[1]):
            continue
        if last != row[1:5] or x - groups[-1][-1][2] > 1.4 * h:
            groups.append([])
        groups[-1].append((x, y, x+w, y+h, word, score))
        last = row[1:5]
    for group in groups:
        value = " ".join(item[4] for item in group)
        if (not any(c.isalnum() for c in value) or len(value) > 1024
                or "{{" in value or "}}" in value):
            continue
        left, top, right, bottom, _, score = zip(*group)
        yield value, (min(left), min(top), max(right), max(bottom)), min(score)


def _rules(image, label):
    """Extract long, thin straight runs only. Ignore dense groups of barcode bars."""
    import numpy as np
    from . import label_designer_app as ui

    data = np.asarray(image) < 140
    boxes = []
    for vertical, mask in ((False, data), (True, data.T)):
        limit = max(28, mask.shape[1] // 7)
        for i in np.flatnonzero(mask.sum(axis=1) >= limit):
            changes = np.flatnonzero(np.diff(np.pad(mask[i], 1)))
            for start, end in changes.reshape(-1, 2):
                if end - start < limit:
                    continue
                if boxes and boxes[-1][0] == vertical and i == boxes[-1][2] and (
                        abs(boxes[-1][3]-start) <= 3 and abs(boxes[-1][4]-end) <= 3):
                    boxes[-1][2] += 1
                else:
                    boxes.append([vertical, int(i), int(i)+1, int(start), int(end)])
                if len(boxes) > 320:
                    return []
    draw = ImageDraw.Draw(image)
    items = []
    for vert, a, b, left, right in boxes:
        if b-a > max(3, min(image.size)*.012):
            continue
        neighbors = sum(v == vert and abs(c-a) < 22 and abs(x-left) < 6 and abs(y-right) < 6
                        for v, c, _, x, y in boxes)
        if neighbors > 3:
            continue
        box = (a, left, b, right) if vert else (left, a, right, b)
        mm = ui._pixel_box_to_label_mm(box, image.size, label)
        line = ui._element("line", "", *mm)
        extent = float(label["width_mm" if vert else "height_mm"])
        line.update(rotation=90 if vert else 0, arrange="behind", stroke_width=round(max(.1, min(1, (b-a)*extent/image.size[int(not vert)])), 2))
        items.append(line)
        draw.rectangle((box[0], box[1], box[2]-1, box[3]-1), fill=255)
        if len(items) >= 90:
            break
    return items


def convert(image, base_dir, language="auto"):
    from . import label_designer_app as ui
    doc = ui.default_template(*image.info["btw_size_hint"])
    label = doc["label"]
    label.update(btw_proof=proof(image), ocr_preference=language)
    clean = image.convert("L")
    draw = ImageDraw.Draw(clean)
    items = []
    for el, box in _symbols(image, label):
        items.append(el)
        draw.rectangle(box, fill=255)
    rules = _rules(clean, label)
    scale = min(4.5, 1550 / max(clean.size))
    clean = clean.resize(tuple(max(1, round(i * scale)) for i in clean.size), Image.Resampling.BICUBIC)
    with ui.ml.session(clean, base_dir, language) as selected:
        lines = []
        for mode in ("11", "6"):
            if mode == "6":
                clean = clean.point(lambda v: 0 if v < 155 else 255)
            result = ui._run_tesseract_stdout(clean, base_dir=base_dir, args=["--psm", mode, "tsv"],
                                               prepared_input=True)
            if result:
                candidate = list(_lines(result[0], clean.size))
                if len(candidate) > len(lines):
                    lines = candidate
            if len(lines) >= 2:
                break
        for value, bounds, score in lines[:150]:
            mm = ui._pixel_box_to_label_mm(bounds, clean.size, label, pad_mm=.15)
            el = ui._element("text", value, *mm, font_size=max(4, min(100, round(mm[3]*2.2))))
            el.update(review_source="ocr_estimate", review_confirmed=False, fit_text_to_box=True,
                      ocr_min_confidence=score, ocr_language=selected, ocr_source_region=region(bounds, clean.size))
            items.append(el)
    doc["elements"] = rules + items if items else []
    return ui.normalize_template(doc)


def _passes(image):
    """Keep the original result and retry bounded high resolution variants."""
    yield image, 1
    import cv2
    import numpy as np
    gray = np.asarray(image.convert("L"))
    for scale, method in ((4, cv2.INTER_LANCZOS4), (3, cv2.INTER_CUBIC),
                          (2, cv2.INTER_LINEAR), (4, cv2.INTER_LINEAR)):
        if image.width * image.height * scale**2 > 12000000:
            continue
        large = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=method)
        yield large, scale
        for level in (182, 95, 147):
            yield cv2.threshold(large, level, 255, cv2.THRESH_BINARY)[1], scale


def _overlap(a, b):
    common = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    return common / max(1e-9, min((r[2]-r[0])*(r[3]-r[1]) for r in (a,b)))


def _detected(image, ui):
    found = []
    for sample, scale in _passes(image):
        for result in ui.zxingcpp.read_barcodes(sample)[:96]:
            rect = ui._zxing_position_box(result, (image.width*scale, image.height*scale))
            if not rect or not result.text:
                continue
            box = tuple((x + (scale-1 if i>=2 else 0))//scale for i,x in enumerate(rect))
            if box[0]>=box[2] or box[1]>=box[3]:
                continue
            key = (str(result.format), result.symbology_identifier, bytes(result.bytes))
            padded = (box[0]-3,box[1]-3,box[2]+3,box[3]+3)
            prior = next((x for x in found if _overlap(x[1], box) > .45 or
                          (x[2]==key and _overlap((x[1][0]-3,x[1][1]-3,x[1][2]+3,x[1][3]+3), padded)>.4)), None)
            if not prior and scale > 1 and min(box[2]-box[0],box[3]-box[1]) <= 2:
                continue
            if prior:
                if prior[2] != key:
                    prior[3] = True
            elif len(found)<96:
                found.append([result, box, key, False])
    # Retry isolated bands with whitespace, including rotated and closely spaced codes.
    for hint in stripe_boxes(image)[:24]:
        x,y,x1,y1 = [round(v*n) for v,n in zip(hint,image.size*2)]
        if any(_overlap(entry[1],(x,y,x1,y1))>.5 for entry in found):
            continue
        left,top=max(0,x-12),max(0,y-2)
        crop=image.crop((left,top,min(image.width,x1+12),min(image.height,y1+2))).convert("L")
        if crop.width*crop.height>180000:
            continue
        from PIL import ImageOps
        sample=ImageOps.expand(crop,border=16,fill=255)
        for large in (sample.resize((sample.width*3,sample.height*3),Image.Resampling.BICUBIC),
                      sample.resize((sample.width*3,sample.height*3),Image.Resampling.LANCZOS)):
            for result in ui.zxingcpp.read_barcodes(large)[:8]:
                rect=ui._zxing_position_box(result,large.size)
                if not result.text or not rect:
                    continue
                box=tuple(max(0,min(n,v//3-16+delta)) for v,delta,n in zip(rect,(left,top)*2,image.size*2))
                if min(box[2]-box[0], box[3]-box[1])<4 or _overlap(box,(x,y,x1,y1))<.4:
                    continue
                key=(str(result.format),result.symbology_identifier,bytes(result.bytes))
                prior=next((a for a in found if _overlap(a[1],box)>.4),None)
                if prior:
                    if prior[2]!=key:
                        prior[3]=True
                elif len(found)<96:
                    found.append([result,box,key,False])
    for result, box, key, conflict in found:
        if not conflict:
            yield result, box


def stripe_boxes(image):
    """Locate dense bands independent of decode success. These are hints, never print objects."""
    import numpy as np
    import cv2
    gray = image.convert("L")
    gray.thumbnail((1600, 1600))
    src = np.asarray(gray)
    hits = []
    for vertical in (False, True):
        mat = src.T if vertical else src
        edges = (np.abs(np.diff(mat.astype(np.int16),axis=1)) > 55).astype(np.uint8)
        dense = (cv2.boxFilter(edges, cv2.CV_32F, (31, 7), normalize=False) >= 44).astype(np.uint8)
        kernel = np.ones((3,11),np.uint8)
        dense = cv2.morphologyEx(dense, cv2.MORPH_CLOSE, kernel)
        for x,y,w,h,_ in cv2.connectedComponentsWithStats(dense)[2][1:]:
            if w<32 or h<9 or w<1.2*h:
                continue
            strip = mat[y:y+h,x:x+w]
            coherent = np.mean(np.abs(np.diff(strip.astype(np.int16),axis=0))>55)
            if coherent > .075 or np.median(edges[y:y+h,x:x+w].sum(axis=1))<13:
                continue
            rect = (y,x,y+h,x+w) if vertical else (x,y,x+w,y+h)
            hits.append(tuple(float(v)/n for v,n in zip(rect,gray.size*2)))
    return sorted(hits,key=lambda r: (r[2]-r[0])*(r[3]-r[1]),reverse=True)[:150]


def review_key(label, elements):
    import hashlib
    import json
    rows = [[e.get(k) for k in ('type','text','field','barcode_type','x','y','width','height','rotation',
                               'barcode_options','gs1_elements','printable','ocr_source_region')]
            for e in elements if e.get('type') in ('barcode','qr')]
    digest = hashlib.sha256(label['btw_proof'].encode('ascii'))
    digest.update(json.dumps([label.get('width_mm'),label.get('height_mm'),rows],sort_keys=True).encode())
    return digest.hexdigest()


def check_review(label, elements):
    if label.get('btw_proof') and label.get('btw_checked') != review_key(label, elements):
        raise ValueError("BTW 바코드 누락 여부 미확인 · 파일 → 가져오기 → BTW 원본 대조 및 영역 추가에서 개수와 위치를 확인하세요.")
