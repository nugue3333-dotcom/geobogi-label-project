"""Scrollable form with a persistent command row for short or scaled displays."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .ui_style import DIALOG_BG


def scrolling_body(dialog: tk.Toplevel) -> ttk.Frame:
    dialog.rowconfigure(0, weight=1)
    dialog.columnconfigure(0, weight=1)
    view = tk.Canvas(dialog, width=1, height=1, borderwidth=0,
                     highlightthickness=0, background=DIALOG_BG, takefocus=False)
    view.grid(row=0, column=0, sticky="nsew")
    vertical = ttk.Scrollbar(dialog, orient="vertical", command=view.yview)
    horizontal = ttk.Scrollbar(dialog, orient="horizontal", command=view.xview)
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    view.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
    body = ttk.Frame(view, style="Dialog.TFrame", padding=16)
    window = view.create_window(0, 0, anchor="nw", window=body)
    buttons = ttk.Frame(dialog, style="Dialog.TFrame", padding=(12, 6, 12, 12))
    buttons.grid(row=2, column=0, columnspan=2, sticky="ew")
    dialog._fixed_actions = buttons

    def layout(_event):
        # Resolve both scrollbars from the full available area, so they can
        # disappear again after a resize even when each consumes the other's room.
        width = dialog.winfo_width()
        height = dialog.winfo_height() - buttons.winfo_reqheight()
        if width <= 1 or height <= 1:
            return
        needed_w, needed_h = body.winfo_reqwidth(), body.winfo_reqheight()
        y = needed_h > height
        x = needed_w > width - (vertical.winfo_reqwidth() if y else 0)
        y = y or (x and needed_h > height - horizontal.winfo_reqheight())
        for bar, needed in ((horizontal, x), (vertical, y)):
            if needed and not bar.winfo_manager():
                bar.grid()
            elif not needed and bar.winfo_manager():
                bar.grid_remove()
        actual_w = max(needed_w, width - (vertical.winfo_reqwidth() if y else 0))
        view.itemconfigure(window, width=actual_w)
        view.configure(scrollregion=(0, 0, actual_w, needed_h))
        if not x:
            view.xview_moveto(0)
        if not y:
            view.yview_moveto(0)

    def reveal(event):
        child = event.widget
        if not str(child).startswith(str(body) + "."):
            return
        for start, size, extent, total, offset, move in (
            (child.winfo_rooty() - body.winfo_rooty(), child.winfo_height(),
             view.winfo_height(), body.winfo_height(), view.canvasy(0), view.yview_moveto),
            (child.winfo_rootx() - body.winfo_rootx(), child.winfo_width(),
             view.winfo_width(), body.winfo_width(), view.canvasx(0), view.xview_moveto),
        ):
            if extent >= total or total <= 1:
                continue
            if start < offset:
                move(max(0, start - 6) / total)
            elif start + size > offset + extent:
                move(max(0, start + size - extent + 6) / total)

    def wheel(event):
        if event.state & 4 or isinstance(event.widget, (tk.Text, ttk.Treeview, ttk.Combobox, ttk.Spinbox)):
            return
        if event.delta and vertical.winfo_manager():
            view.yview_scroll(-1 if event.delta > 0 else 1, "units")
            return "break"

    for widget in (view, body, buttons):
        widget.bind("<Configure>", layout, add="+")
    dialog.bind("<FocusIn>", reveal, add="+")
    dialog.bind("<MouseWheel>", wheel, add="+")
    return body
