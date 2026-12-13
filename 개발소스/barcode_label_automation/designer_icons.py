"""Toolbar icons drawn to match the NamuView-style designer shell.

Icons are rendered with Pillow at runtime so no binary assets ship with
the program.  Each icon is a 24x24 RGBA image with a transparent
background, using the same blue/grey palette as the reference toolbar.
"""
from __future__ import annotations

import tkinter as tk

from PIL import Image, ImageDraw, ImageFont, ImageTk

S = 4  # supersample factor
SIZE = 24

BLUE = (47, 111, 178, 255)
DARK = (51, 51, 51, 255)
GREY = (110, 118, 128, 255)
LIGHT = (214, 228, 242, 255)
WHITE = (255, 255, 255, 255)
YELLOW = (250, 199, 84, 255)
YELLOW_DARK = (214, 158, 40, 255)
GREEN = (61, 163, 93, 255)
RED = (196, 52, 40, 255)

_cache: dict[tuple[int, str], ImageTk.PhotoImage] = {}


def _canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGBA", (SIZE * S, SIZE * S), (0, 0, 0, 0))
    return image, ImageDraw.Draw(image)


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size * S)
    except OSError:
        return ImageFont.load_default()


def _doc(d: ImageDraw.ImageDraw, x=6, y=3, w=12, h=18, fill=WHITE, outline=BLUE) -> None:
    fold = 4
    d.polygon(
        [(x * S, y * S), ((x + w - fold) * S, y * S), ((x + w) * S, (y + fold) * S),
         ((x + w) * S, (y + h) * S), (x * S, (y + h) * S)],
        fill=fill, outline=outline, width=S,
    )
    d.line([((x + w - fold) * S, y * S), ((x + w - fold) * S, (y + fold) * S), ((x + w) * S, (y + fold) * S)],
           fill=outline, width=S)


def _lines(d: ImageDraw.ImageDraw, x, y, widths, gap=3, color=GREY) -> None:
    for i, w in enumerate(widths):
        yy = (y + i * gap) * S
        d.line([(x * S, yy), ((x + w) * S, yy)], fill=color, width=S)


def _magnifier(d: ImageDraw.ImageDraw, sign: str | None = None) -> None:
    d.ellipse([4 * S, 4 * S, 16 * S, 16 * S], fill=(225, 240, 252, 255), outline=BLUE, width=2 * S)
    d.line([(14 * S, 14 * S), (20 * S, 20 * S)], fill=DARK, width=3 * S)
    if sign == "+":
        d.line([(10 * S, 7 * S), (10 * S, 13 * S)], fill=BLUE, width=2 * S)
        d.line([(7 * S, 10 * S), (13 * S, 10 * S)], fill=BLUE, width=2 * S)
    elif sign == "-":
        d.line([(7 * S, 10 * S), (13 * S, 10 * S)], fill=BLUE, width=2 * S)


def _draw(name: str) -> Image.Image:
    image, d = _canvas()
    if name == "new":
        _doc(d)
        _lines(d, 9, 10, [6, 6, 4])
    elif name == "open":
        d.polygon([(3 * S, 7 * S), (10 * S, 7 * S), (12 * S, 9 * S), (21 * S, 9 * S),
                   (21 * S, 19 * S), (3 * S, 19 * S)], fill=YELLOW, outline=YELLOW_DARK, width=S)
        d.polygon([(3 * S, 11 * S), (21 * S, 11 * S), (19 * S, 19 * S), (5 * S, 19 * S)],
                  fill=(253, 220, 130, 255), outline=YELLOW_DARK, width=S)
    elif name == "save":
        d.rectangle([4 * S, 3 * S, 20 * S, 21 * S], fill=BLUE, outline=DARK, width=S)
        d.rectangle([7 * S, 3 * S, 17 * S, 10 * S], fill=WHITE, outline=DARK, width=S)
        d.rectangle([14 * S, 5 * S, 16 * S, 9 * S], fill=GREY)
        d.rectangle([7 * S, 13 * S, 17 * S, 21 * S], fill=WHITE, outline=DARK, width=S)
        _lines(d, 9, 16, [6, 6])
    elif name == "paper":
        d.rectangle([4 * S, 5 * S, 20 * S, 19 * S], fill=WHITE, outline=BLUE, width=S)
        for x in (7, 10, 13, 16):
            d.line([(x * S, 5 * S), (x * S, 8 * S)], fill=GREY, width=S)
        for y in (9, 12, 15):
            d.line([(4 * S, y * S), (7 * S, y * S)], fill=GREY, width=S)
        d.rectangle([9 * S, 10 * S, 17 * S, 16 * S], outline=GREEN, width=S)
    elif name == "same_size":
        d.rectangle([3 * S, 5 * S, 11 * S, 15 * S], fill=LIGHT, outline=BLUE, width=S)
        d.rectangle([13 * S, 5 * S, 21 * S, 15 * S], fill=LIGHT, outline=BLUE, width=S)
        d.line([(3 * S, 19 * S), (11 * S, 19 * S)], fill=RED, width=S)
        d.line([(13 * S, 19 * S), (21 * S, 19 * S)], fill=RED, width=S)
    elif name in ("rotate_left", "rotate_right"):
        flip = name == "rotate_right"
        def fx(x):
            return (24 - x) * S if flip else x * S
        d.rectangle([8 * S, 8 * S, 16 * S, 16 * S], fill=LIGHT, outline=BLUE, width=S)
        d.arc([4 * S, 4 * S, 20 * S, 20 * S], 210 if flip else -30, 130 if flip else 50, fill=GREEN, width=2 * S)
        d.polygon([(fx(4), 9 * S), (fx(9), 5 * S), (fx(9), 12 * S)], fill=GREEN)
    elif name == "db":
        d.ellipse([5 * S, 3 * S, 19 * S, 9 * S], fill=LIGHT, outline=BLUE, width=S)
        d.rectangle([5 * S, 6 * S, 19 * S, 18 * S], fill=(168, 198, 228, 255))
        d.line([(5 * S, 6 * S), (5 * S, 18 * S)], fill=BLUE, width=S)
        d.line([(19 * S, 6 * S), (19 * S, 18 * S)], fill=BLUE, width=S)
        d.arc([5 * S, 9 * S, 19 * S, 15 * S], 0, 180, fill=BLUE, width=S)
        d.arc([5 * S, 15 * S, 19 * S, 21 * S], 0, 180, fill=BLUE, width=S)
    elif name == "print":
        d.rectangle([7 * S, 3 * S, 17 * S, 9 * S], fill=WHITE, outline=GREY, width=S)
        d.rounded_rectangle([3 * S, 9 * S, 21 * S, 16 * S], radius=2 * S, fill=(90, 100, 112, 255), outline=DARK, width=S)
        d.rectangle([7 * S, 14 * S, 17 * S, 21 * S], fill=WHITE, outline=GREY, width=S)
        _lines(d, 9, 17, [6, 6])
        d.ellipse([17 * S, 11 * S, 19 * S, 13 * S], fill=GREEN)
    elif name == "preview":
        _doc(d, x=3, y=3, w=13, h=18)
        _lines(d, 6, 8, [7, 7, 5])
        d.ellipse([11 * S, 11 * S, 20 * S, 20 * S], fill=(225, 240, 252, 220), outline=BLUE, width=2 * S)
        d.line([(18 * S, 18 * S), (22 * S, 22 * S)], fill=DARK, width=3 * S)
    elif name == "cut":
        d.line([(6 * S, 5 * S), (18 * S, 17 * S)], fill=GREY, width=2 * S)
        d.line([(18 * S, 5 * S), (6 * S, 17 * S)], fill=GREY, width=2 * S)
        d.ellipse([3 * S, 15 * S, 9 * S, 21 * S], outline=BLUE, width=2 * S)
        d.ellipse([15 * S, 15 * S, 21 * S, 21 * S], outline=BLUE, width=2 * S)
    elif name == "copy":
        _doc(d, x=8, y=3, w=11, h=15, fill=LIGHT)
        _doc(d, x=4, y=7, w=11, h=15)
        _lines(d, 7, 12, [5, 5, 3])
    elif name == "paste":
        d.rounded_rectangle([6 * S, 4 * S, 18 * S, 21 * S], radius=S, fill=(196, 146, 90, 255), outline=DARK, width=S)
        d.rectangle([8 * S, 7 * S, 16 * S, 19 * S], fill=WHITE)
        d.rounded_rectangle([9 * S, 2 * S, 15 * S, 7 * S], radius=S, fill=GREY, outline=DARK, width=S)
        _lines(d, 10, 11, [4, 4, 3])
    elif name == "delete":
        d.polygon([(6 * S, 8 * S), (18 * S, 8 * S), (17 * S, 21 * S), (7 * S, 21 * S)],
                  fill=(200, 208, 216, 255), outline=GREY, width=S)
        d.rectangle([4 * S, 5 * S, 20 * S, 8 * S], fill=GREY, outline=DARK, width=S)
        d.rectangle([9 * S, 3 * S, 15 * S, 5 * S], fill=GREY, outline=DARK, width=S)
        for x in (9, 12, 15):
            d.line([(x * S, 11 * S), (x * S, 18 * S)], fill=GREY, width=S)
    elif name in ("undo", "redo"):
        flip = name == "redo"
        def fx(x):  # mirror horizontally for redo
            return (24 - x) * S if flip else x * S
        d.arc([5 * S, 6 * S, 20 * S, 20 * S], 200 if flip else -20, 160 if flip else 340, fill=BLUE, width=3 * S)
        d.polygon([(fx(3), 8 * S), (fx(10), 5 * S), (fx(9), 12 * S)], fill=BLUE)
    elif name == "text":
        # Draw the glyph directly so the icon does not depend on system fonts.
        d.line([(6 * S, 8 * S), (17 * S, 8 * S)], fill=DARK, width=3 * S)
        d.line([(12 * S, 8 * S), (12 * S, 18 * S)], fill=DARK, width=3 * S)
        d.line([(5 * S, 21 * S), (19 * S, 21 * S)], fill=BLUE, width=2 * S)
    elif name == "multiline":
        d.rounded_rectangle([3 * S, 3 * S, 21 * S, 21 * S], radius=2 * S, fill=LIGHT, outline=BLUE, width=S)
        for y, right in ((7, 17), (12, 17), (17, 13)):
            d.line([(7 * S, y * S), (right * S, y * S)], fill=DARK, width=2 * S)
    elif name == "barcode":
        x = 3
        for w in (2, 1, 3, 1, 1, 2, 1, 3, 2, 1, 2):
            d.rectangle([x * S, 5 * S, (x + w) * S, 17 * S], fill=DARK)
            x += w + 1
        d.text((7 * S, 17 * S), "123", font=_font(6), fill=DARK)
    elif name == "qr":
        d.rectangle([4 * S, 4 * S, 11 * S, 11 * S], outline=DARK, width=2 * S)
        d.rectangle([6 * S, 6 * S, 9 * S, 9 * S], fill=DARK)
        d.rectangle([13 * S, 4 * S, 20 * S, 11 * S], outline=DARK, width=2 * S)
        d.rectangle([15 * S, 6 * S, 18 * S, 9 * S], fill=DARK)
        d.rectangle([4 * S, 13 * S, 11 * S, 20 * S], outline=DARK, width=2 * S)
        d.rectangle([6 * S, 15 * S, 9 * S, 18 * S], fill=DARK)
        for x, y in ((14, 13), (17, 13), (14, 16), (20, 16), (17, 19), (20, 19)):
            d.rectangle([x * S, y * S, (x + 2) * S, (y + 2) * S], fill=DARK)
    elif name == "image":
        d.rectangle([3 * S, 5 * S, 21 * S, 19 * S], fill=(225, 240, 252, 255), outline=BLUE, width=S)
        d.ellipse([6 * S, 7 * S, 10 * S, 11 * S], fill=YELLOW, outline=YELLOW_DARK, width=S)
        d.polygon([(3 * S, 19 * S), (10 * S, 11 * S), (14 * S, 15 * S), (17 * S, 12 * S), (21 * S, 19 * S)],
                  fill=GREEN)
    elif name.startswith("style_"):
        symbol = {"bold": "B", "italic": "I", "underline": "U",
                  "strikethrough": "S", "reverse": "W"}[name[6:]]
        if symbol == "W":
            d.rounded_rectangle((2*S, 3*S, 22*S, 21*S), radius=2*S, fill=DARK)
        if symbol == "I":
            for x1, y1, x2, y2 in ((10, 5, 19, 5), (14, 5, 10, 19), (5, 19, 15, 19)):
                d.line((x1*S, y1*S, x2*S, y2*S), fill=DARK, width=2*S)
        else:
            font = ImageFont.load_default(size=(16 if symbol != "W" else 15)*S)
            d.text((12*S, (11 if symbol == "U" else 12)*S), symbol, font=font, anchor="mm",
                   fill=WHITE if symbol == "W" else DARK, stroke_width=S//3 if symbol == "B" else 0)
            if symbol in ("U", "S"):
                y = (20 if symbol == "U" else 12)*S
                d.line((5*S, y, 19*S, y), fill=DARK, width=S)
    elif name == "ocr":
        _doc(d, x=3, y=3, w=14, h=16)
        _lines(d, 6, 7, (7, 7, 5), gap=3)
        d.ellipse([10 * S, 10 * S, 19 * S, 19 * S], fill=WHITE, outline=BLUE, width=2 * S)
        d.line([(17 * S, 17 * S), (22 * S, 22 * S)], fill=BLUE, width=2 * S)
    elif name == "box":
        d.rectangle([4 * S, 5 * S, 20 * S, 19 * S], outline=DARK, width=2 * S)
    elif name == "line":
        d.line([(4 * S, 20 * S), (20 * S, 4 * S)], fill=DARK, width=2 * S)
        d.ellipse([3 * S, 19 * S, 6 * S, 22 * S], fill=WHITE, outline=BLUE, width=S)
        d.ellipse([18 * S, 2 * S, 21 * S, 5 * S], fill=WHITE, outline=BLUE, width=S)
    elif name == "table":
        d.rectangle([3 * S, 5 * S, 21 * S, 19 * S], fill=WHITE, outline=BLUE, width=S)
        d.rectangle([3 * S, 5 * S, 21 * S, 9 * S], fill=LIGHT)
        for x in (9, 15):
            d.line([(x * S, 5 * S), (x * S, 19 * S)], fill=BLUE, width=S)
        for y in (9, 14):
            d.line([(3 * S, y * S), (21 * S, y * S)], fill=BLUE, width=S)
    elif name == "zoom_in":
        _magnifier(d, "+")
    elif name == "zoom_out":
        _magnifier(d, "-")
    elif name == "select":
        d.polygon([(7*S,3*S),(18*S,13*S),(12*S,14*S),(15*S,21*S),(12*S,22*S),(9*S,15*S),(6*S,19*S)], fill=WHITE, outline=DARK, width=S)
    elif name == "eraser":
        d.polygon([(5*S,16*S),(14*S,5*S),(20*S,10*S),(13*S,19*S),(7*S,19*S)], fill=(250,220,225,255), outline=BLUE, width=S)
        d.line([(4*S,21*S),(21*S,21*S)], fill=DARK, width=S)
    elif name == "rfid":
        d.arc([5*S,4*S,19*S,18*S], 200, 340, fill=(190,60,160,255), width=2*S)
        d.arc([8*S,7*S,16*S,15*S], 200, 340, fill=(190,60,160,255), width=2*S)
        d.rectangle([4*S,17*S,20*S,21*S], fill=(90,100,112,255), outline=DARK, width=S)
    elif name == "zoom_fit":
        _magnifier(d)
        d.rectangle([8*S,8*S,12*S,12*S], outline=BLUE, width=S)
    elif name == "move":
        d.rectangle([4*S,4*S,20*S,20*S], outline=BLUE, width=2*S)
        for x,y in ((12,5),(12,19),(5,12),(19,12)):
            d.ellipse([(x-2)*S,(y-2)*S,(x+2)*S,(y+2)*S], fill=BLUE)
    elif name == "page":
        d.rectangle([4*S,5*S,20*S,20*S], fill=(255,214,90,255), outline=YELLOW_DARK, width=S)
        d.rectangle([7*S,9*S,17*S,17*S], fill=WHITE, outline=GREY, width=S)
    elif name == "grid":
        for i in range(4):
            d.line([((4+i*5)*S,4*S),((4+i*5)*S,20*S)], fill=BLUE, width=S)
            d.line([(4*S,(4+i*5)*S),(20*S,(4+i*5)*S)], fill=BLUE, width=S)
    elif name == "shape":
        d.rectangle([4*S,8*S,15*S,20*S], outline=BLUE, width=2*S)
        d.ellipse([10*S,3*S,21*S,14*S], outline=GREY, width=2*S)
    elif name == "circle":
        d.ellipse([4*S,4*S,20*S,20*S], outline=BLUE, width=3*S)
    elif name.startswith("align_"):
        _draw_align(d, name.removeprefix("align_"))
    elif name.startswith("textalign_"):
        _draw_text_align(d, name.removeprefix("textalign_"))
    else:
        raise KeyError(f"unknown designer icon: {name}")
    return image.resize((SIZE, SIZE), Image.LANCZOS)


def _draw_align(d: ImageDraw.ImageDraw, kind: str) -> None:
    # Small bars against a guide line, like the reference align toolbar.
    if kind in ("left", "right", "center_h", "distribute_h"):
        guide_x = {"left": 4, "right": 20, "center_h": 12}.get(kind)
        if guide_x is not None:
            d.line([(guide_x * S, 3 * S), (guide_x * S, 21 * S)], fill=RED, width=S)
        bars = [(6, 12), (11, 8), (16, 14)] if kind != "distribute_h" else [(4, 4), (10, 4), (16, 4)]
        for y, w in bars:
            if kind == "left":
                x = 5
            elif kind == "right":
                x = 19 - w
            elif kind == "center_h":
                x = 12 - w // 2
            else:
                x = y
                y = 9
                w = 4
            d.rectangle([x * S, y * S, (x + w) * S, (y + 4) * S], fill=LIGHT, outline=BLUE, width=S)
    else:
        guide_y = {"top": 4, "bottom": 20, "center_v": 12}.get(kind)
        if guide_y is not None:
            d.line([(3 * S, guide_y * S), (21 * S, guide_y * S)], fill=RED, width=S)
        for x, h in ((6, 12), (11, 8), (16, 14)):
            if kind == "top":
                y = 5
            elif kind == "bottom":
                y = 19 - h
            else:
                y = 12 - h // 2
            d.rectangle([x * S, y * S, (x + 4) * S, (y + h) * S], fill=LIGHT, outline=BLUE, width=S)


def _draw_text_align(d: ImageDraw.ImageDraw, kind: str) -> None:
    for i, w in enumerate((16, 11, 16, 8)):
        y = 5 + i * 4
        x = 4 if kind == "left" else 20 - w if kind == "right" else 12 - w // 2
        d.line([(x * S, y * S), ((x + w) * S, y * S)], fill=DARK, width=2 * S)


def designer_icon(name: str, master: tk.Misc | None = None) -> ImageTk.PhotoImage:
    """Return a PhotoImage bound to master's Tk interpreter.

    A PhotoImage belongs to one interpreter: reusing a cached image after
    its root was destroyed raises "image doesn't exist" in the next root,
    so the cache is keyed per interpreter and validated before reuse.
    """
    key = (id(master.tk) if master is not None else 0, name)
    cached = _cache.get(key)
    if cached is not None and master is not None:
        try:
            if str(cached) not in master.tk.call("image", "names"):
                cached = None
        except tk.TclError:
            cached = None
    if cached is None:
        cached = ImageTk.PhotoImage(_draw(name), master=master)
        _cache[key] = cached
    return cached
