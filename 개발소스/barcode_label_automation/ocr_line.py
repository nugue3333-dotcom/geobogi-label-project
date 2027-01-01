"""Bounded language and glyph comparison for short, isolated printed lines."""
from functools import lru_cache
import re
import string
from time import monotonic

import cv2
import numpy as np
from PIL import ImageFont


def _quality(tsv):
    words = []
    for line in tsv.splitlines():
        fields = line.split("\t")
        if len(fields) != 12 or fields[0] != "5" or not fields[-1].strip():
            continue
        try:
            confidence = float(fields[-2])
        except ValueError:
            continue
        if 0 <= confidence <= 100:
            words.append((fields[-1].strip(), confidence))
    length = sum(len(word) for word, _ in words)
    if length < 2:
        return 0
    score = sum(len(word)*conf for word, conf in words) / length
    # A single isolated Cyrillic lookalike between digits is weak evidence
    # for switching alphabets on an otherwise Latin line.
    text = "".join(word for word, _ in words)
    if len(re.findall("[Ѐ-ԯ]", text)) == 1 and re.search("[A-Za-z]", text):
        score -= 8
    return score


def choose_language(image, base_dir, initial):
    """OSD is unreliable on a few glyphs. Compare installed models on one line only."""
    from . import label_designer_app as host

    if image.width < 2 * image.height or image.width * image.height > 2_000_000:
        return initial
    ink = np.asarray(image.convert("L")) < 170
    rows = np.flatnonzero(ink.any(axis=1))
    if not len(rows) or np.any(np.diff(rows) > 4) or not 12 <= np.ptp(rows) <= 180:
        return initial
    engine = host._resolve_tesseract_executable(base_dir)
    folder = host._tesseract_data_dir(engine, base_dir) if engine else None
    if not folder:
        return initial
    fonts = (p.with_name("NotoSansCJK-Regular.ttc") for p in host.font_asset_candidates(base_dir=base_dir))
    collection = next((p for p in fonts if p.is_file()), None)
    deadline = monotonic() + 8
    best, selected = 55, initial
    readings = {}
    for code in dict.fromkeys((initial, "kor+eng", "eng", "rus", "eng+rus", "jpn", "chi_sim", "chi_tra")):
        if monotonic() >= deadline:
            break
        if not all((folder / (name+".traineddata")).is_file() for name in code.split("+")):
            continue
        token = host._OCR_LANGUAGE.set(code)
        try:
            result = host._run_tesseract_stdout(image, base_dir=base_dir, args=["--psm", "6", "tsv"],
                                                timeout_seconds=2)
        finally:
            host._OCR_LANGUAGE.reset(token)
        score = _quality(result[0]) if result else 0
        # A partial reading in another script can have higher confidence
        # simply because the recognizer dropped the hard glyphs.
        if code == "kor+eng" and result and collection and _verified_line(image, result, base_dir, collection):
            return code
        # A complete Latin line with an independently matched identifier
        # can resolve a close tie against lookalike scripts.
        if code == "eng" and score >= 60 and result and score + 10 > best:
            for row in result[0].splitlines():
                values = row.split("\t")
                if len(values) != 12 or values[0] != "5":
                    continue
                try:
                    x, y, w, h = map(int, values[6:10])
                except ValueError:
                    continue
                if check_word(image, (x, y, x+w, y+h), result[1], values[-1], base_dir) != values[-1]:
                    score += 10
                    break
        if result and score >= 55:
            readings[code] = (score, result[0])
        if score > best:
            selected, best = code, score
    if selected in ("eng+rus", "rus") and {"rus", "eng+rus"} <= readings.keys():
        single, mixed = readings["rus"], readings["eng+rus"]
        if abs(single[0] - mixed[0]) <= 8:
            if collection:
                return _resolve_scripts(image, single[1], mixed[1], collection, selected)
    return selected


def _line_error(ink, text, collection, index=0):
    trial = ImageFont.truetype(str(collection), 64, index=index)
    sample = _tight(_render(trial, text))
    if not sample.size:
        return float("inf")
    px = round(64 * ink.shape[1] / sample.shape[1])
    if not 16 <= px <= 160:
        return float("inf")
    errors = []
    for size in (px, px - 1, px + 1):
        font = ImageFont.truetype(str(collection), size, index=index)
        ref = _tight(_render(font, text))
        if ref.size and abs(ink.shape[0] - ref.shape[0]) <= 2 and abs(ink.shape[1] - ref.shape[1]) <= 3:
            errors.append(_error(ink, ref))
    return min(errors, default=float("inf"))


def _verified_line(image, result, base_dir, collection):
    """Check the complete reconstructed line, including spaces, against the input."""
    from . import label_designer_app as host

    tsv, size = result
    words = []
    line_id = None
    for row in tsv.splitlines():
        cols = row.split("\t")
        if len(cols) != 12 or cols[0] != "5" or not cols[11].strip():
            continue
        if (line_id is not None and line_id != cols[1:5]) or len(words) >= 12:
            return False
        line_id = cols[1:5]
        try:
            x, y, w, h = map(int, cols[6:10])
        except ValueError:
            return False
        text = check_word(image, (x, y, x+w, y+h), size, cols[11].strip(), base_dir)
        words.append(dict(text=text, left=x, top=y, right=x+w, bottom=y+h))
    if not words:
        return False
    words.sort(key=lambda word: word["left"])
    line = host._join_ocr_words(words, image=image, ocr_size=size)
    if not line or len(line) > 96 or not re.search("[가-힣0-9]", line):
        return False
    ink = _tight(255 - np.asarray(image.convert("L")))
    if not ink.size:
        return False
    try:
        # Face 1 is the Korean typeface from the bundled Noto collection.
        return _line_error(ink, line, collection, index=1) < .10
    except OSError:
        return False


def _resolve_scripts(image, single_tsv, mixed_tsv, collection, fallback):
    """Break close script ties using ink, never an alphabet substitution table."""
    def words(tsv):
        return " ".join(parts[11].strip() for line in tsv.splitlines()
                        if len(parts := line.split("\t")) == 12 and parts[0] == "5" and parts[11].strip())

    single, mixed = words(single_tsv), words(mixed_tsv)
    if (not single or len(single) > 96 or len(mixed) > 96 or single == mixed
            or not re.search("[Ѐ-ԯ]", single) or not re.search("[a-zA-Z]", mixed)):
        return fallback
    ink = _tight(255 - np.asarray(image.convert("L")))
    if not ink.size:
        return fallback

    try:
        first = _line_error(ink, single, collection)
        second = _line_error(ink, mixed, collection)
    except OSError:
        return fallback
    if first < .12 and first + .06 < second:
        return "rus"
    if second < .12 and second + .06 < first:
        return "eng+rus"
    # Some Latin and Cyrillic capitals really have identical outlines.
    # Retain the engine's decision when the pixels cannot distinguish them.
    return fallback


def _tight(bitmap):
    x, y, width, height = cv2.boundingRect((bitmap > 80).astype("uint8"))
    return bitmap[y:y+height, x:x+width]


def _render(font, text):
    mask = font.getmask(text, mode="L")
    return np.asarray(mask, dtype="uint8").reshape(mask.size[::-1])


@lru_cache(maxsize=8)
def _alphabet(path):
    font = ImageFont.truetype(str(path), 64)
    result = []
    for ch in string.ascii_letters + string.digits + "-/":
        image = _render(font, ch)
        x, _, w, h = cv2.boundingRect((image > 80).astype("uint8"))
        result.append((ch, _tight(image), x, font.getlength(ch)-x-w, h))
    return result


def _error(actual, template):
    scaled = cv2.resize(template, actual.shape[::-1], interpolation=cv2.INTER_AREA)
    return float(cv2.norm(scaled, actual, cv2.NORM_L1)) / max(1, float(actual.sum()))


def check_word(image, bounds, size, text, base_dir):
    from . import label_designer_app as host

    if not text.isascii() or not any(c.isdigit() for c in text):
        return text
    fonts = (p.with_name("NotoSansCJK-Regular.ttc") for p in host.font_asset_candidates(base_dir=base_dir))
    collection = next((p for p in fonts if p.is_file()), None)
    if not collection:
        return text
    l, t, r, b = host._scale_pixel_box(bounds, size, image.size)
    if not (0 <= l < r <= image.width and 0 <= t < b <= image.height):
        return text
    try:
        return read_identifier(image.crop((l, t, r, b)), text, collection)
    except OSError:
        return text


def read_identifier(image, text, path):
    """Require every glyph and the entire re-rendered word to match the source.
    Retain the OCR string on touching glyphs, ambiguity or a different typeface.
    """
    if (not path or not 20 <= image.height <= 125 or image.width > 2200
            or not re.fullmatch(r"[a-zA-Z0-9/-]{3,32}", text) or not any(c.isdigit() for c in text)):
        return text
    ink = _tight(255 - np.asarray(image.convert("L")))
    if not ink.size:
        return text
    bounds = np.flatnonzero(np.diff(np.pad((ink > 80).any(axis=0), 1))).reshape(-1, 2)
    if len(bounds) != len(text):
        return text
    chars, sizes = [], []
    for left, right in bounds:
        glyph = _tight(ink[:, left:right])
        h, w = glyph.shape
        if h < 10 or w < 2:
            return text
        options = []
        for ch, template, start, end, height in _alphabet(path):
            if abs(template.shape[1]*h/(height*w)-1) > (.40 if w <= 8 else .20):
                continue
            options.append((_error(glyph, template), ch, start, end, h/height))
        options.sort()
        if not options or options[0][0] > .29 or (len(options) > 1 and options[1][0]-options[0][0] < .02):
            return text
        _, ch, start, end, scale = options[0]
        if chars and left-last_right-(last_end+start)*scale > 7*scale:
            chars.append(" ")
        chars.append(ch)
        sizes.append(scale*64)
        last_right, last_end = right, end
    proposal = "".join(chars)
    size = round(float(np.median(sizes)))
    if proposal == text or max(sizes)-min(sizes) > .12*size or not 16 <= size <= 150:
        return text
    for px in (size, size-1, size+1, size-2, size+2):
        font = ImageFont.truetype(str(path), px)
        reference = _tight(_render(font, proposal))
        if abs(reference.shape[1]-ink.shape[1]) <= 2 and _error(ink, reference) <= .16:
            return proposal
    return text


def crosscheck_identifiers(image, elements, base_dir):
    """Only adopt a second OCR reading if it independently agrees with the bars."""
    from . import label_designer_app as host
    from .ocr_layout import identifier_pairs

    for line, code, literal in identifier_pairs(elements):
        region = line.get("ocr_source_region")
        if literal == code["text"] or not region:
            continue
        line["ocr_min_confidence"] = 0
        x, y, r, b = (round(v*n) for v, n in zip(region, (*image.size, *image.size)))
        pad = max(2, round((b-y)/4))
        crop = image.crop((max(0, x-pad), max(0, y-pad), min(image.width, r+pad), min(image.height, b+pad)))
        retry = host._run_tesseract_stdout(crop.convert("L"), base_dir=base_dir, args=["--psm", "7"],
                                           prepared_input=True, timeout_seconds=3)
        result = host._clean_ocr_text(retry[0]) if retry else None
        prefix, _, suffix = line["text"].rpartition(literal)
        if result and result == prefix + code["text"] + suffix:
            line["text"] = result
            line.pop("region_candidate", None)
