"""Review one printed line in memory. No document writes, approval, API or printing."""
from __future__ import annotations

from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageOps, ImageTk

from . import ai_hri
from .ui_style import classic_dialog_window


def review(parent, image, item, elements, current, base_dir, *, demo=False):
    view = ai_hri.comparison(image, item, elements)
    if view is None:
        messagebox.showwarning("표기 대조", "원본 영역이나 연결된 판독을 확인할 수 없습니다. 사진과 직접 대조하세요.", parent=parent)
        return None
    crop, decoded = view
    selected = []
    win = tk.Toplevel(parent)
    classic_dialog_window(win)
    win.transient(parent)
    win.title("표기 대조 연습" if demo else "바코드 표기 대조")
    width = max(380, min(630, win.winfo_screenwidth()-100))
    panel = ttk.Frame(win, padding=16)
    panel.pack(expand=True, fill="both")
    title = ("연습용 사진  ·  현재 문서는 변경되지 않습니다." if demo else
             f'인식 당시의 원본 표기  ·  현재 위치 X {item["x"]:g}  Y {item["y"]:g} mm')
    ttk.Label(panel, text=title, style="Title.TLabel").pack(anchor="w")
    preview = ImageOps.contain(crop, (width, 108), Image.Resampling.LANCZOS)
    win.detail = ImageTk.PhotoImage(preview, master=win)
    ttk.Label(panel, image=win.detail).pack(pady=(10, 12))
    table = ttk.Frame(panel)
    table.pack(fill="x")
    table.columnconfigure(1, weight=1)
    for row, (name, value) in enumerate((("현재 입력", current), ("바코드 판독", decoded))):
        ttk.Label(table, text=name).grid(row=row, column=0, sticky="w", padx=(0,12), pady=3)
        entry = ttk.Entry(table, font=("Consolas", 14), width=26)
        entry.insert(0, value)
        entry.configure(state="readonly")
        entry.grid(row=row, column=1, sticky="ew")
    ttk.Label(panel, text=ai_hri.difference(current, decoded), wraplength=width).pack(anchor="w", pady=6)
    hint = tk.StringVar(master=win, value="확대 영역에서 영문과 숫자를 다시 읽고 있습니다.")
    ttk.Label(panel, textvariable=hint, wraplength=width, justify="left").pack(anchor="w")
    ttk.Separator(panel).pack(fill="x", pady=10)
    ttk.Label(panel, wraplength=width,
              text="표기가 원래 다를 수도 있습니다. 사진을 확인하고 선택한 행만 수정하세요. "
                   "실제 도안에서는 ‘선택 값 수정·확인’을 눌러야 반영됩니다.").pack(anchor="w")

    def choose():
        check = ai_hri.comparison(image, item, elements)
        if check is None or check[1] != decoded:
            messagebox.showwarning("표기 대조", "도안이 변경되었습니다. 다시 대조하세요.", parent=win)
            return
        selected.append(decoded)
        win.destroy()

    buttons = ttk.Frame(panel)
    buttons.pack(fill="x", pady=(12, 0))
    ttk.Button(buttons, text="입력 유지", command=win.destroy).pack(side="left")
    ttk.Button(buttons, text="판독값을 이 행에 입력", command=choose, style="Primary.TButton",
               state="disabled" if current == decoded else "normal").pack(side="right")

    # The worker never calls Tk. A closed window discards late OCR responses.
    results = Queue()
    closed = Event()

    def work():
        try:
            values = ai_hri.reread(crop, base_dir, closed.is_set)
        except Exception:
            values = ()
        results.put(values)

    def poll():
        nonlocal timer
        timer = None
        try:
            values = results.get_nowait()
        except Empty:
            timer = parent.after(80, poll)
            return
        if not values:
            hint.set("다시 읽은 결과가 없습니다. 확대 사진과 직접 대조하세요.")
            return
        lines = ["확대 OCR 결과가 서로 다릅니다." if len(values) > 1 else "확대 OCR 후보"]
        for text in values:
            lines.append(repr(text) + ("   ·   판독값과 일치" if text == decoded else "   ·   판독값과 다름"))
        hint.set("\n".join(lines))

    win.bind("<Escape>", lambda _: win.destroy())
    previous = parent.grab_current()
    win.grab_set()
    Thread(target=work, daemon=True).start()
    timer = parent.after(80, poll)
    try:
        win.wait_window()
    finally:
        closed.set()
        if timer is not None and parent.winfo_exists():
            parent.after_cancel(timer)
        if previous and previous.winfo_exists():
            previous.grab_set()
    return selected[0] if selected else None


def practice_data():
    from scripts.make_ai_demo import sample
    from .ai_import import analyze
    from .label_designer_app import _normalize_element
    image, fixture = sample()
    caption = next(e for e in fixture["elements"] if e.get("part") == "hri" and e.get("role") == "serial")
    caption["text"] = caption["text"].replace("0", "O", 1)
    draft = analyze(image, {"width_mm": 100, "height_mm": 100}, mock_response=fixture)
    elements = [_normalize_element(e) for e in draft.elements]
    return image, next(e for e in elements if e.get("ai_hri_conflict")), elements


def practice(app):
    if app.__dict__.get("_active_background_job"):
        messagebox.showinfo("표기 대조 연습", "진행 중인 분석이 끝난 뒤 다시 실행하세요.", parent=app)
        return
    try:
        image, item, elements = practice_data()
    except Exception:
        messagebox.showerror("표기 대조 연습", "합성 예제와 판독 엔진을 확인하세요.", parent=app)
        return
    value = review(app, image, item, elements, item["text"], app.base_dir, demo=True)
    if value is not None:
        messagebox.showinfo("표기 대조 연습", f'연습 입력   {item["text"]} → {value}\n'
                            "실제 도안은 개별 확인과 배치 검수가 필요합니다. 현재 문서는 그대로입니다.", parent=app)
