"""Resolve a code without guessing a symbology or reactivating external data."""
import tkinter as tk
from tkinter import ttk

from .barcode_catalog import BARCODE_TYPES, BARCODE_1D_TYPES, option_definitions
from .barcode_engine import validate_barcode


def resolved_symbol(element, kind, value, primary=""):
    if kind not in BARCODE_TYPES or not value.strip():
        raise ValueError("원본과 같은 바코드 종류와 값을 지정하세요.")
    if any(delimiter in value for delimiter in ("{{", "}}")):
        raise ValueError("고정값을 입력하세요. 데이터 연결은 속성 창에서 설정합니다.")
    options = {"human_readable": kind in BARCODE_1D_TYPES}
    if "primary" in option_definitions(kind) and primary:
        options["primary"] = primary
    validate_barcode(kind, value, options)
    return dict(element, barcode_type=kind, text=value, field="", review_confirmed=False,
                type="qr" if kind == "qr" else "barcode", barcode_options=options)


def review_symbol(app, element, *, then_print=False):
    window = tk.Toplevel(app)
    source = "Label Artist-II" if element.get("review_source") == "lafx" else "BarTender"
    window.title(f"{source} · 바코드 확인")
    window.transient(app)
    window.bind("<Control-KeyPress>", lambda event: "break")
    window.bind("<Escape>", lambda event: window.destroy())
    panel = ttk.Frame(window, padding=22)
    panel.pack(fill="both", expand=True)
    hint = element.get("source_field_hint")
    ttk.Label(panel, text="원본과 같은 바코드 종류를 선택하세요", style="Title.TLabel").pack(anchor="w")
    ttk.Label(panel, text=(f"원본 필드 {hint}은 연결되지 않았습니다. " if hint else "")
              + "값만으로 종류를 판단할 수 없습니다. DB 연결은 확인 후 개체 속성에서 설정하세요.",
              wraplength=410).pack(anchor="w", pady=(8, 16))
    choices = {label: key for key, label in BARCODE_TYPES.items()}
    box = ttk.Combobox(panel, values=tuple(choices), state="readonly", width=48, height=14)
    box.pack(fill="x", pady=(0, 12))
    ttk.Label(panel, text="인쇄할 바코드 값").pack(anchor="w")
    val = ttk.Entry(panel)
    val.insert(0, element["text"])
    val.pack(fill="x", pady=(4, 10))
    extra = ttk.Frame(panel)
    extra.pack(fill="x")
    ttk.Label(extra, text="주 메시지 / 선형 구성 데이터").pack(anchor="w")
    primary = ttk.Entry(extra)
    primary.pack(fill="x", pady=(4, 10))
    agree = tk.BooleanVar(master=window)
    ttk.Checkbutton(panel, text="표시된 값을 고정값으로 사용합니다.", variable=agree).pack(anchor="w")
    status = tk.StringVar(master=window)
    ttk.Label(panel, textvariable=status, wraplength=405, foreground="#922800").pack(anchor="w", pady=8)

    def select(event=None):
        active = "primary" in option_definitions(choices.get(box.get(), ""))
        primary.configure(state="normal" if active else "disabled")
        agree.set(False)
        status.set("")

    def apply():
        try:
            if not agree.get():
                raise ValueError("고정값 사용 여부를 확인하세요.")
            draft = resolved_symbol(element, choices.get(box.get()), val.get(), primary.get())
        except (OSError, ValueError) as exc:
            status.set(str(exc))
            return
        element.update(draft)
        window.destroy()
        app.load_selected_properties()
        app.redraw()
        if then_print:
            app.open_print_dialog()

    select()
    box.bind("<<ComboboxSelected>>", select)
    ttk.Button(panel, text="확인", command=apply).pack(side="right")
    ttk.Button(panel, text="취소", command=window.destroy).pack(side="right", padx=8)
    window.update_idletasks()
    x = app.winfo_rootx() + (app.winfo_width() - window.winfo_reqwidth()) // 2
    y = app.winfo_rooty() + (app.winfo_height() - window.winfo_reqheight()) // 2
    window.geometry(f"+{max(0, x)}+{max(0, y)}")
    window.grab_set()
    box.focus_set()
