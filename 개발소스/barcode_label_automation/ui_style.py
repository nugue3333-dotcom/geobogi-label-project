"""Shared desktop controls for the approved ChaeumLAB white/blue/lime suite."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import font as tkfont, ttk

from .designer_icons import designer_icon
from .ui_tokens import COLORS, TYPOGRAPHY, UI_FONT_FAMILY

# NamuView 0.11 dialog surface: plain light gray, white input fields,
# group boxes, and 확인 (blue border) / 취소 buttons at the bottom right.
DIALOG_BG = "#e9eff6"
DIALOG_BORDER = "#93a9c4"
DIALOG_GROUP_BORDER = "#a9bcd2"
DIALOG_ACCENT = "#2f7fd0"
DIALOG_SELECTION = "#cce4f7"


def classic_dialog_window(dialog: tk.Misc) -> None:
    """Paint a dialog window itself with the classic dialog surface."""
    dialog.configure(bg=DIALOG_BG)


def configure_suite_style(
    root: tk.Misc, style: ttk.Style | None = None, *, classic: bool = False
) -> ttk.Style:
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
    style.configure("DesignerMenuBar.TFrame", background="#cfddee")
    style.configure("DesignerToolbar.TFrame", background="#d7e5f4")
    style.configure("DocumentTabBar.TFrame", background="#cfddee")
    style.configure("DocumentTab.TFrame", background="#ffedbc")
    style.configure("AlignToolbar.TFrame", background="#d7e5f4")
    style.configure("DesignerStatusBar.TFrame", background="#cfddee")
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
    style.configure("DesignerStatus.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_primary, background="#cfddee")
    style.configure("DocumentTab.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_primary, background="#ffedbc")
    style.configure("ToolbarCaption.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_secondary, background="#d7e5f4")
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
    for name in ("Classic.TButton", "Align.TButton", "DocumentTab.TButton", "Icon.TButton"):
        style.configure(name, font=(TYPOGRAPHY.body[0], 9), foreground=COLORS.text_primary, background="#eef3f9",
                        bordercolor="#a9bcd2", lightcolor="#ffffff", darkcolor="#a9bcd2",
                        padding=(7, 4), relief="raised", borderwidth=1)
        style.map(name, background=[("disabled", "#e4e4e4"), ("pressed", "#cce4f7"), ("active", "#ffffff")],
                  foreground=[("disabled", COLORS.text_secondary)],
                  bordercolor=[("focus", COLORS.primary), ("active", COLORS.primary)],
                  relief=[("pressed", "sunken"), ("!pressed", "raised")])
    style.configure("Align.TButton", padding=(4, 6), anchor="center")
    style.configure("Icon.TButton", padding=(1, 2), anchor="center")
    style.configure("DocumentTab.TButton", padding=(5, 2), relief="flat", borderwidth=0, background="#ffedbc")
    style.configure("DesignerMenu.TMenubutton", font=TYPOGRAPHY.body, foreground=COLORS.text_primary,
                    background="#cfddee", bordercolor="#cfddee", lightcolor="#cfddee",
                    darkcolor="#cfddee", padding=(10, 4), relief="flat", borderwidth=0)
    style.map("DesignerMenu.TMenubutton", background=[("active", "#cce4f7"), ("pressed", "#b8d6f0")])
    style.layout("DesignerMenu.TMenubutton", [
        ("Menubutton.border", {"children": [
            ("Menubutton.focus", {"children": [
                ("Menubutton.padding", {"children": [
                    ("Menubutton.label", {"side": "left", "expand": 1}),
                ]}),
            ]}),
        ]}),
    ])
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
    # Classic dialog styles, available to every suite program.
    style.configure("Dialog.TFrame", background=DIALOG_BG)
    style.configure("Dialog.TLabel", font=TYPOGRAPHY.body, foreground=COLORS.text_primary, background=DIALOG_BG)
    style.configure("DialogTitle.TLabel", font=TYPOGRAPHY.section_title, foreground=COLORS.text_primary, background=DIALOG_BG)
    style.configure("DialogHint.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_secondary, background=DIALOG_BG)
    style.configure("Dialog.TLabelframe", background=DIALOG_BG, bordercolor=DIALOG_GROUP_BORDER, relief="groove", borderwidth=1)
    style.configure("Dialog.TLabelframe.Label", font=TYPOGRAPHY.body, foreground=COLORS.text_primary, background=DIALOG_BG)
    for name, border in (("Dialog.TButton", DIALOG_BORDER), ("DialogPrimary.TButton", DIALOG_ACCENT)):
        style.configure(name, font=TYPOGRAPHY.body, foreground=COLORS.text_primary, background="#fbfbfb",
                        bordercolor=border, lightcolor="#ffffff", darkcolor=DIALOG_BORDER,
                        padding=(14, 5), relief="raised", borderwidth=1, width=10)
        style.map(name, background=[("disabled", "#e4e4e4"), ("pressed", DIALOG_SELECTION), ("active", "#ffffff")],
                  foreground=[("disabled", COLORS.text_secondary)],
                  bordercolor=[("focus", DIALOG_ACCENT), ("active", DIALOG_ACCENT)],
                  relief=[("pressed", "sunken"), ("!pressed", "raised")])
    if classic:
        _apply_classic_dialog_theme(root, style)
    return style


def _apply_classic_dialog_theme(root: tk.Misc, style: ttk.Style) -> None:
    """Restyle the shared controls to the NamuView dialog appearance.

    Only the label designer opts in: its dialogs (and the side panels that
    share their controls) become plain gray forms instead of white/blue
    cards, while the manager and settings programs keep the suite theme.
    """
    root.option_add("*Menu.background", DIALOG_BG)
    root.option_add("*Menu.activeBackground", DIALOG_SELECTION)
    root.option_add("*Menu.activeForeground", COLORS.text_primary)
    style.configure(".", background=DIALOG_BG)
    for name in ("App", "Body", "Workbench", "Surface", "Header", "Toolbar", "Ribbon",
                 "SidePanel", "RibbonGroup", "RibbonGroupBody", "PropertyGroup"):
        style.configure(f"{name}.TFrame", background=DIALOG_BG)
    for name in ("TLabel", "Title.TLabel", "HeaderTitle.TLabel", "HeaderLogo.TLabel",
                 "HeaderSub.TLabel", "SidePanelBody.TLabel", "RibbonCaption.TLabel",
                 "RibbonGroupTitle.TLabel", "Status.TLabel", "Hint.TLabel"):
        style.configure(name, background=DIALOG_BG)
    for name in ("SidePanelTitle", "PanelTitle", "CardTitle", "PropertyGroupTitle"):
        style.configure(f"{name}.TLabel", font=TYPOGRAPHY.section_title,
                        foreground=COLORS.text_primary, background=DIALOG_BG, padding=(0, 4))
    style.configure("StatusPill.TLabel", background="#ffffff")
    for name in ("TButton", "Ribbon.TButton", "Tool.TButton", "Secondary.TButton", "TMenubutton"):
        style.configure(name, font=TYPOGRAPHY.body, foreground=COLORS.text_primary, background="#fbfbfb",
                        bordercolor=DIALOG_BORDER, lightcolor="#ffffff", darkcolor=DIALOG_BORDER,
                        padding=(10, 5), relief="raised", borderwidth=1)
        style.map(name, background=[("disabled", "#e4e4e4"), ("pressed", DIALOG_SELECTION), ("active", "#ffffff")],
                  foreground=[("disabled", COLORS.text_secondary)],
                  bordercolor=[("focus", DIALOG_ACCENT), ("active", DIALOG_ACCENT)],
                  relief=[("pressed", "sunken"), ("!pressed", "raised")])
    style.configure("Primary.TButton", font=TYPOGRAPHY.body, foreground=COLORS.text_primary, background="#fbfbfb",
                    bordercolor=DIALOG_ACCENT, lightcolor="#ffffff", darkcolor=DIALOG_BORDER,
                    padding=(14, 5), relief="raised", borderwidth=1)
    style.map("Primary.TButton", background=[("disabled", "#e4e4e4"), ("pressed", DIALOG_SELECTION), ("active", "#ffffff")],
              foreground=[("disabled", COLORS.text_secondary)],
              bordercolor=[("focus", DIALOG_ACCENT), ("active", DIALOG_ACCENT)],
              relief=[("pressed", "sunken"), ("!pressed", "raised")])
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, padding=(4, 3), fieldbackground="#ffffff",
                        bordercolor=DIALOG_BORDER, lightcolor="#ffffff", darkcolor="#ffffff")
        style.map(name, bordercolor=[("focus", DIALOG_ACCENT)],
                  fieldbackground=[("disabled", "#e4e4e4"), ("readonly", "#ffffff")])
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, background=DIALOG_BG)
        style.map(name, background=[("active", DIALOG_BG)])
    style.configure("Treeview", rowheight=24, bordercolor=DIALOG_BORDER)
    style.configure("Treeview.Heading", font=TYPOGRAPHY.body, foreground=COLORS.text_primary,
                    background="#e8e8e8", bordercolor=DIALOG_BORDER, padding=(6, 4), relief="raised")
    style.map("Treeview.Heading", background=[("active", "#f2f2f2")])
    style.map("Treeview", background=[("selected", DIALOG_ACCENT)], foreground=[("selected", "#ffffff")])
    style.configure("TNotebook", background=DIALOG_BG, borderwidth=1)
    style.configure("TNotebook.Tab", padding=(10, 4), font=TYPOGRAPHY.body,
                    background="#e8e8e8", foreground=COLORS.text_primary)
    style.map("TNotebook.Tab", background=[("selected", "#ffffff")], foreground=[("selected", COLORS.text_primary)])
    style.configure("TLabelframe", background=DIALOG_BG, bordercolor=DIALOG_GROUP_BORDER, relief="groove", borderwidth=1)
    style.configure("TLabelframe.Label", font=TYPOGRAPHY.body, foreground=COLORS.text_primary, background=DIALOG_BG)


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

    registry: dict[tuple[str, ...], tuple[tk.Menu, int]] = {}

    def add_entries(menu: tk.Menu, entries: Sequence[tuple[str | None, object]], path: tuple[str, ...]) -> None:
        for entry in entries:
            label = entry[0]
            command = entry[1] if len(entry) > 1 else None
            end = menu.index("end")
            index = 0 if end is None else int(end) + 1
            if label is None:
                menu.add_separator()
            elif isinstance(command, (list, tuple)):
                submenu = tk.Menu(menu, tearoff=False)
                add_entries(submenu, command, (*path, label))  # type: ignore[arg-type]
                menu.add_cascade(label=label, menu=submenu)
                registry[(*path, label)] = (menu, index)
            elif len(entry) > 2 and not isinstance(entry[2], str):
                menu.add_checkbutton(label=label, command=command, variable=entry[2])  # type: ignore[arg-type]
                registry[(*path, label)] = (menu, index)
            else:
                kwargs: dict[str, object] = {"label": label}
                if len(entry) > 2 and isinstance(entry[2], str):
                    kwargs["image"] = designer_icon(entry[2], menu)
                    kwargs["compound"] = "left"
                if len(entry) > 3 and isinstance(entry[3], str):
                    kwargs["accelerator"] = entry[3]
                if command is None:
                    menu.add_command(state="disabled", **kwargs)  # type: ignore[arg-type]
                else:
                    menu.add_command(command=command, **kwargs)  # type: ignore[arg-type]
                registry[(*path, label)] = (menu, index)

    bar = ttk.Frame(parent, style="DesignerMenuBar.TFrame", padding=(4, 0))
    for title, entries in menus:
        if not entries:
            continue
        button = ttk.Menubutton(
            bar,
            text=title,
            takefocus=True,
            style="DesignerMenu.TMenubutton",
        )
        menu = tk.Menu(button, tearoff=False)
        add_entries(menu, entries, (title,))
        button.configure(menu=menu)
        try:
            button.configure(indicatoron=False)
        except Exception:
            pass
        button.pack(side="left", padx=(0, 2))
    bar._menu_entries = registry  # type: ignore[attr-defined]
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
