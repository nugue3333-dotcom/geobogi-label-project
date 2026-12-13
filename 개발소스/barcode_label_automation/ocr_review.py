"""Show the exact image line behind the transcription, independently of later edits."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk


def normalized_region(value) -> list[float] | None:
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        return None
    if not all(type(v) in (int, float) and 0 <= v <= 1 for v in value):
        return None
    x1, y1, x2, y2 = value
    if x1 >= x2 or y1 >= y2:
        return None
    return list(value)


def line_detail(image: Image.Image, region: list[float]) -> Image.Image:
    """Use the selected row's original pixels, never the edited text rectangle."""
    x1, y1, x2, y2 = region
    left, right = math.floor(x1 * image.width), math.ceil(x2 * image.width)
    top, bottom = math.floor(y1 * image.height), math.ceil(y2 * image.height)
    # Extra context prevents cutting off the accents on a neighbouring letter.
    pad_x, pad_y = max(2, (bottom-top)//5), max(1, (bottom-top)//12)
    line = image.crop((max(0, left-pad_x), max(0, top-pad_y),
                       min(image.width, right+pad_x), min(image.height, bottom+pad_y)))
    ratio = min(64 / line.height, 8192 / line.width, 6)
    return line.resize((max(1, round(line.width*ratio)), max(1, round(line.height*ratio))),
                       Image.Resampling.LANCZOS)


class ReviewPicture(ttk.Frame):
    """A fitted page plus a separate, horizontally scrollable source line."""

    def __init__(self, parent):
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.page = tk.Canvas(self, width=240, height=80, bg="#f1f4f8", highlightthickness=0)
        self.page.grid(row=0, column=0, sticky="nsew")
        self.detail = ttk.Frame(self)
        self.detail.grid(row=1, column=0, sticky="ew", pady=(5, 0))
        self.detail.columnconfigure(0, weight=1)
        ttk.Label(self.detail, text="선택한 줄 확대 · 가로로 끌어 보기").grid(row=0, column=0, sticky="w")
        self.strip = tk.Canvas(self.detail, width=120, height=68, bg="white", highlightthickness=0)
        self.strip.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        track = ttk.Scrollbar(self.detail, orient="horizontal", command=self.strip.xview)
        track.grid(row=2, column=0, sticky="ew")
        self.strip.configure(xscrollcommand=track.set)
        self.strip.bind("<ButtonPress-1>", lambda e: self.strip.scan_mark(e.x, e.y))
        self.strip.bind("<B1-Motion>", lambda e: self.strip.scan_dragto(e.x, e.y, gain=1))
        self.strip.bind("<MouseWheel>", lambda e: self.strip.xview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.detail.grid_remove()
        self.image = None
        self.region = None
        self.notice = "원본 이미지를 찾을 수 없습니다."
        self.page.bind("<Configure>", self._paint)

    def display(self, image, region=None, notice="원본 이미지를 찾을 수 없습니다."):
        self.image = image
        self.region = normalized_region(region) if image is not None else None
        self.notice = notice
        self.strip.delete("all")
        self._line = None
        if self.region:
            zoomed = line_detail(image, self.region)
            self._line = ImageTk.PhotoImage(zoomed, master=self)
            self.strip.create_image(0, 34, image=self._line, anchor="w")
            self.strip.configure(scrollregion=(0, 0, zoomed.width, 68))
            self.strip.xview_moveto(0)
            self.detail.grid()
        else:
            self.detail.grid_remove()
        self._paint()

    def _paint(self, _event=None):
        width, height = self.page.winfo_width(), self.page.winfo_height()
        if min(width, height) < 5:
            return
        self.page.delete("all")
        if self.image is None:
            self._page = None
            self.page.create_text(width//2, height//2, text=self.notice, width=width-4)
            return
        scale = min((width-4) / self.image.width, (height-4) / self.image.height)
        size = (max(1, round(self.image.width*scale)), max(1, round(self.image.height*scale)))
        preview = self.image.resize(size, Image.Resampling.LANCZOS, reducing_gap=2).convert("RGB")
        if self.region:
            left, top, right, bottom = self.region
            ImageDraw.Draw(preview).rectangle((max(0, left*size[0]-2), max(0, top*size[1]-2),
                                               min(size[0]-1, right*size[0]+1),
                                               min(size[1]-1, bottom*size[1]+1)), outline="#c4470f", width=2)
        self._page = ImageTk.PhotoImage(preview, master=self)
        self.page.create_image(width//2, height//2, image=self._page)
