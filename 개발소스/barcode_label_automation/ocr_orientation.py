"""OCR analysis copies and inverse geometry; never modifies the source artwork."""
from __future__ import annotations

import csv
import io
import math
from collections import Counter

from PIL import Image, ImageOps, ImageDraw


def clean_analysis_table_lines(image: Image.Image) -> Image.Image:
    """Erase long table rules on an analysis copy, never on display artwork."""
    result = image.convert("L").copy()
    pixels = result.load()
    rows = [y for y in range(result.height)
            if sum(pixels[x, y] < 190 for x in range(result.width)) >= result.width * .85]
    cols = [x for x in range(result.width)
            if sum(pixels[x, y] < 190 for y in range(result.height)) >= result.height * .85]
    # Both axes are required: do not erase ordinary underlines or barcode bars.
    if rows and cols:
        draw = ImageDraw.Draw(result)
        for y in rows:
            draw.line((0, y, result.width - 1, y), fill=255)
        for x in cols:
            draw.line((x, 0, x, result.height - 1), fill=255)
    return result


def clean_analysis_grid(image: Image.Image) -> Image.Image:
    """Remove only repeated isolated one-pixel grid dots from an OCR copy.

    Punctuation and connected strokes remain unless a dot is part of a grid
    with at least six isolated dots in both its row and column.
    """
    result = ImageOps.grayscale(image).copy()
    pixels = result.load()
    # Full-span table rules confuse page segmentation. Remove them on the
    # analysis copy, before detecting isolated grid dots. The artwork and its
    # table geometry continue to use the original pixels.
    horizontal = [y for y in range(result.height)
                  if sum(pixels[x, y] < 160 for x in range(result.width)) >= result.width * .75]
    vertical = [x for x in range(result.width)
                if sum(pixels[x, y] < 160 for y in range(result.height)) >= result.height * .75]
    for y in horizontal:
        for x in range(result.width):
            pixels[x, y] = 255
    for x in vertical:
        for y in range(result.height):
            pixels[x, y] = 255
    dots = []
    for y in range(1, result.height - 1):
        for x in range(1, result.width - 1):
            if pixels[x, y] < 190 and all(
                pixels[x + dx, y + dy] > 220
                for dx, dy in ((-1,-1),(0,-1),(1,-1),(-1,0),(1,0),(-1,1),(0,1),(1,1))
            ):
                dots.append((x, y))
    rows = Counter(y for x, y in dots)
    cols = Counter(x for x, y in dots)
    for x, y in dots:
        if rows[y] >= 6 and cols[x] >= 6:
            pixels[x, y] = 255
    return result


def orientation_score(tsv: str) -> float:
    """Confidence-weighted evidence, capped per word to avoid long garbage wins."""
    score = 0.0
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        if row.get("level") != "5":
            continue
        try:
            confidence = float(row.get("conf", "-1"))
        except (ValueError, TypeError):
            continue
        count = sum(char.isalnum() for char in (row.get("text") or ""))
        if confidence >= 55 and count:
            score += min(12, count) * ((min(100, confidence) - 45) / 55)
    return score


def best_cell_transcription(image: Image.Image, run) -> tuple[str, float]:
    """Compare real OCR confidence on ordinary and condensed type variants.

    Some exported industrial fonts have very narrow strokes. A horizontally
    expanded analysis copy helps the recognizer; the artwork geometry stays
    unchanged. Never choose a candidate merely because it contains more text.
    """
    source = clean_analysis_grid(image)
    candidates: list[tuple[str, float]] = []
    for stretch in (1, 2):
        variant = source.resize((source.width * stretch, source.height), Image.Resampling.LANCZOS)
        variant = ImageOps.expand(variant, border=16, fill=255)
        for psm in ("6", "7", "13"):
            result = run(variant, args=["--psm", psm, "tsv"], timeout_seconds=4)
            if not result:
                continue
            words = []
            for row in csv.DictReader(io.StringIO(result[0]), delimiter="\t"):
                if row.get("level") != "5" or not (row.get("text") or "").strip():
                    continue
                try:
                    confidence = float(row.get("conf", "-1"))
                except (ValueError, TypeError):
                    continue
                text = row["text"].strip()
                if math.isfinite(confidence) and confidence >= 0:
                    words.append((text, confidence, max(1, sum(c.isalnum() for c in text))))
            if not words:
                continue
            confidence = sum(conf * count for _, conf, count in words) / sum(count for _, _, count in words)
            text = " ".join(word for word, _, _ in words)
            if confidence >= 50 and any(c.isalnum() for c in text):
                candidates.append((text, confidence))
    return max(candidates, key=lambda candidate: candidate[1]) if candidates else ("", 0.0)


def restore_elements(elements: list[dict], label: dict, angle: int) -> list[dict]:
    """Map CCW analysis rotation back to original page and clockwise objects."""
    if not angle:
        return elements
    width, height = float(label["width_mm"]), float(label["height_mm"])
    restored = []
    for original in elements:
        item = dict(original)
        x, y, w, h = (float(item[key]) for key in ("x", "y", "width", "height"))
        if angle == 90:
            x, y, w, h = width - y - h, x, h, w
        elif angle == 180:
            x, y = width - x - w, height - y - h
        elif angle == 270:
            x, y, w, h = y, height - x - w, h, w
        for key, value in zip(("x", "y", "width", "height"), (x, y, w, h)):
            item[key] = round(max(0.0, value), 3)
        if item.get("type") == "table":
            rows = list(item.get("table_row_positions", []))
            cols = list(item.get("table_col_positions", []))
            reverse = lambda values: [round(1 - float(v), 4) for v in reversed(values)]
            if angle == 90:
                rows, cols = cols, reverse(rows)
            elif angle == 180:
                rows, cols = reverse(rows), reverse(cols)
            else:
                rows, cols = reverse(cols), rows
            item["table_row_positions"], item["table_col_positions"] = rows, cols
            if angle in (90, 270):
                item["table_rows"], item["table_cols"] = item["table_cols"], item["table_rows"]
        elif item.get("type") != "line":
            item["rotation"] = (int(item.get("rotation", 0)) + angle) % 360
        item["ocr_analysis_rotation"] = angle
        restored.append(item)
    return restored
