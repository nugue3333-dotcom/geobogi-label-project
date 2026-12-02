"""Shared desktop controls for the approved ChaeumLAB white/blue/lime suite."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import font as tkfont, ttk

from .ui_tokens import COLORS, TYPOGRAPHY, UI_FONT_FAMILY


def configure_suite_style(root: tk.Misc, style: ttk.Style | None = None) -> ttk.Style:
    style = style or ttk.Style(root)
    style.theme_use("clam")
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        tkfont.nametofont(name, root=root).configure(family=UI_FONT_FAMILY, size=10)
    root.option_add("*Font", TYPOGRAPHY.body)
    root.option_add("*Menu.Font", TYPOGRAPHY.body)
    root.option_add("*TCombobox*Listbox.font", TYPOGRAPHY.body)
    root.option_add("*Menu.background", COLORS.surface)
    root.option_add("*Menu.foreground", COLORS.text_primary)
    root.option_add("*Menu.activeBackground", COLORS.primary)
    root.option_add("*Menu.activeForeground", "#ffffff")
    style.configure(".", font=TYPOGRAPHY.body, background=COLORS.background)
    for name in ("App", "Body", "Workbench"):
        style.configure(f"{name}.TFrame", background=COLORS.background)
    for name in ("Surface", "Header", "Toolbar", "Ribbon", "SidePanel", "RibbonGroup", "RibbonGroupBody", "PropertyGroup"):
        style.configure(f"{name}.TFrame", background=COLORS.surface)
    style.configure("StatusBar.TFrame", background=COLORS.primary)
    style.configure("DesignerMenuBar.TFrame", background="#e8e4dc")
    style.configure("DesignerToolbar.TFrame", background="#e8e4dc")
    style.configure("DocumentTabBar.TFrame", background="#d8d2c8")
    style.configure("DocumentTab.TFrame", background="#ffffff")
    style.configure("AlignToolbar.TFrame", background="#e8e4dc")
    style.configure("DesignerStatusBar.TFrame", background="#e8e4dc")
    style.configure("TLabel", font=TYPOGRAPHY.body, foreground=COLORS.text_primary, background=COLORS.surface)
    style.configure("Title.TLabel", font=TYPOGRAPHY.section_title, foreground=COLORS.text_primary, background=COLORS.surface)
    style.configure("HeaderLogo.TLabel", background=COLORS.surface)
    style.configure("HeaderTitle.TLabel", font=TYPOGRAPHY.section_title, foreground=COLORS.text_primary, background=COLORS.surface)
    style.configure("HeaderSub.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_secondary, background=COLORS.surface)
    for name in ("SidePanelTitle", "PanelTitle", "CardTitle", "PropertyGroupTitle"):
        style.configure(f"{name}.TLabel", font=TYPOGRAPHY.section_title, foreground="#ffffff", background=COLORS.primary, padding=(10, 8))
    for name in ("SidePanelBody", "RibbonCaption", "RibbonGroupTitle", "Status"):
        style.configure(f"{name}.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_secondary, background=COLORS.surface)
    style.configure("Hint.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_secondary, background=COLORS.surface)
    style.configure("FooterStatus.TLabel", font=TYPOGRAPHY.caption, foreground="#ffffff", background=COLORS.primary)
    style.configure("StatusPill.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.primary, background=COLORS.accent_soft, padding=(8, 4))
    style.configure("DesignerStatus.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_primary, background="#e8e4dc")
    style.configure("DocumentTab.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_primary, background="#ffffff")
    style.configure("ToolbarCaption.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_secondary, background="#e8e4dc")
    style.configure("TSeparator", background=COLORS.border_subtle)
    for name in ("TButton", "Ribbon.TButton", "Tool.TButton", "Secondary.TButton", "Primary.TButton", "Danger.TButton", "TMenubutton"):
        primary = name == "Primary.TButton"
        danger = name == "Danger.TButton"
        fill = COLORS.accent if primary else COLORS.danger if danger else COLORS.surface
        foreground = "#ffffff" if danger else COLORS.text_primary
        style.configure(name, font=TYPOGRAPHY.button_text, foreground=foreground, background=fill,
                        bordercolor=COLORS.primary if not danger else COLORS.danger,
                        lightcolor=fill, darkcolor=fill, padding=(10, 6), relief="flat", borderwidth=1)
        hover = COLORS.accent_hover if primary else "#941e14" if danger else COLORS.surface_muted
        style.map(name, background=[("disabled", COLORS.surface_muted), ("pressed", hover), ("active", hover)],
                  foreground=[("disabled", COLORS.text_secondary)],
                  bordercolor=[("focus", COLORS.primary), ("active", COLORS.primary)],
                  relief=[("pressed", "sunken"), ("!pressed", "flat")])
    style.configure("Tool.TButton", anchor="w")
    style.configure("Blue.TButton", font=TYPOGRAPHY.button_text, foreground="#ffffff", background=COLORS.primary,
                    bordercolor=COLORS.primary, lightcolor=COLORS.primary, darkcolor=COLORS.primary, padding=(10, 6))
    style.map("Blue.TButton", background=[("active", COLORS.primary_hover)], bordercolor=[("focus", COLORS.accent)])
    for name in ("Classic.TButton", "Align.TButton", "DocumentTab.TButton"):
        style.configure(name, font=(TYPOGRAPHY.body[0], 9), foreground=COLORS.text_primary, background="#f4f1ec",
                        bordercolor="#a79f92", lightcolor="#ffffff", darkcolor="#a79f92",
                        padding=(7, 4), relief="raised", borderwidth=1)
        style.map(name, background=[("disabled", "#ddd8cf"), ("pressed", "#d8e6f5"), ("active", "#ffffff")],
                  foreground=[("disabled", COLORS.text_secondary)],
                  bordercolor=[("focus", COLORS.primary), ("active", COLORS.primary)],
                  relief=[("pressed", "sunken"), ("!pressed", "raised")])
    style.configure("Align.TButton", padding=(4, 6), anchor="center")
    style.configure("DocumentTab.TButton", padding=(5, 2), relief="flat", borderwidth=0, background="#ffffff")
    style.configure("DesignerMenu.TMenubutton", font=TYPOGRAPHY.body, foreground=COLORS.text_primary,
                    background="#e8e4dc", bordercolor="#e8e4dc", lightcolor="#e8e4dc",
                    darkcolor="#e8e4dc", padding=(8, 4), relief="flat", borderwidth=0)
    style.map("DesignerMenu.TMenubutton", background=[("active", "#d8e6f5"), ("pressed", "#c9dcef")])
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, padding=(8, 5), fieldbackground=COLORS.surface, foreground=COLORS.text_primary,
                        bordercolor=COLORS.border_strong, lightcolor=COLORS.surface, darkcolor=COLORS.surface)
        style.map(name, bordercolor=[("focus", COLORS.primary)],
                  fieldbackground=[("disabled", COLORS.surface_muted), ("readonly", COLORS.surface)],
                  foreground=[("disabled", COLORS.text_secondary)])
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, background=COLORS.surface, foreground=COLORS.text_primary, font=TYPOGRAPHY.body)
        style.map(name, background=[("active", COLORS.surface)], foreground=[("disabled", COLORS.text_secondary)])
    style.configure("Treeview", background=COLORS.surface, fieldbackground=COLORS.surface, foreground=COLORS.text_primary,
                    rowheight=32, font=TYPOGRAPHY.table_text, bordercolor=COLORS.border)
    style.configure("Treeview.Heading", font=TYPOGRAPHY.button_text, foreground="#ffffff", background=COLORS.primary,
                    bordercolor=COLORS.primary, padding=(8, 7), relief="flat")
    style.map("Treeview.Heading", background=[("active", COLORS.primary_hover)])
    style.map("Treeview", background=[("selected", COLORS.primary)], foreground=[("selected", "#ffffff")])
    style.configure("TNotebook", background=COLORS.background, borderwidth=0)
    style.configure("TNotebook.Tab", padding=(12, 7), font=TYPOGRAPHY.button_text, background=COLORS.surface, foreground=COLORS.text_primary)
    style.map("TNotebook.Tab", background=[("selected", COLORS.primary)], foreground=[("selected", "#ffffff")])
    return style


def build_suite_menu_bar(
    parent: tk.Misc,
    menus: Sequence[tuple[str, Sequence[tuple[str | None, object]]]],
) -> ttk.Frame:
    """Build a menu bar with optional cascades, check items and disabled items.

    Entry forms:
    - ``(None, None)``: separator
    - ``(label, callable)``: command
    - ``(label, None)``: disabled command
    - ``(label, entries)``: cascade submenu
    - ``(label, callable, variable)``: check item
    """

    def add_entries(menu: tk.Menu, entries: Sequence[tuple[str | None, object]]) -> None:
        for entry in entries:
            label = entry[0]
            command = entry[1] if len(entry) > 1 else None
            if label is None:
                menu.add_separator()
            elif isinstance(command, (list, tuple)):
                submenu = tk.Menu(menu, tearoff=False)
                add_entries(submenu, command)  # type: ignore[arg-type]
                menu.add_cascade(label=label, menu=submenu)
            elif len(entry) > 2:
                menu.add_checkbutton(label=label, command=command, variable=entry[2])  # type: ignore[arg-type]
            elif command is None:
                menu.add_command(label=label, state="disabled")
            else:
                menu.add_command(label=label, command=command)  # type: ignore[arg-type]

    bar = ttk.Frame(parent, style="DesignerMenuBar.TFrame", padding=(4, 0))
    for title, entries in menus:
        if not entries:
            continue
        button = ttk.Menubutton(
            bar,
            text=title,
            takefocus=True,
            style="DesignerMenu.TMenubutton",
            width=max(4, len(title) + 2),
        )
        menu = tk.Menu(button, tearoff=False)
        add_entries(menu, entries)
        button.configure(menu=menu)
        button.pack(side="left", padx=(0, 2))
    return bar


def build_command_bar(
    parent: tk.Misc,
    commands: Sequence[tuple[str, Callable[[], object], str]],
) -> ttk.Frame:
    """Wrap a finite set of real commands using measured widget widths."""
    bar = ttk.Frame(parent, style="Toolbar.TFrame")
    buttons = [
        ttk.Button(bar, text=label, command=command, style=style, width=max(3, len(label) * 2 + 1))
        for label, command, style in commands
    ]
    previous: list[tuple[int, int]] = []

    def layout(event: tk.Event | None = None) -> None:
        nonlocal previous
        width = max(1, event.width if event is not None else bar.winfo_width())
        positions = []
        row = 0
        column = 0
        used = 0
        for button in buttons:
            requested = button.winfo_reqwidth() + 6
            if used and used + requested > width:
                row += 1
                column = 0
                used = 0
            positions.append((row, column))
            used += requested
            column += 1
        if positions == previous:
            return
        previous = positions
        for button, (row, column) in zip(buttons, positions):
            button.grid(row=row, column=column, padx=(0, 6), pady=3, sticky="w")
    bar.bind("<Configure>", layout)
    for column, button in enumerate(buttons):
        button.grid(row=0, column=column, padx=(0, 6), pady=3, sticky="w")
    return bar


def build_grouped_command_bar(parent, groups):
    """Wrap complete command groups so roles stay visible at larger scaling."""
    bar = ttk.Frame(parent, style="Toolbar.TFrame")
    frames = []
    for title, commands in groups:
        frame = ttk.Frame(bar, padding=(8, 0, 12, 0), style="Toolbar.TFrame")
        ttk.Label(frame, text=title, style="Hint.TLabel").pack(anchor="w")
        buttons = ttk.Frame(frame, style="Toolbar.TFrame")
        buttons.pack(fill="x", pady=(3, 0))
        for label, command, style in commands:
            ttk.Button(buttons, text=label, command=command, style=style, width=0).pack(side="left", padx=(0, 4))
        frames.append(frame)
    def layout(event=None):
        width = max(1, event.width if event else bar.winfo_width())
        x = y = row_height = 0
        for frame in frames:
            requested = frame.winfo_reqwidth() + 8
            if x and x + requested > width:
                y += row_height + 6
                x = row_height = 0
            frame.place(x=x, y=y + 3)
            x += requested
            row_height = max(row_height, frame.winfo_reqheight())
        bar.configure(height=y + row_height + 6)
    bar.bind("<Configure>", layout)
    bar.after_idle(layout)
    return bar
