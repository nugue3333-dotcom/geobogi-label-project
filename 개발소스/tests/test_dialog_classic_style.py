import tkinter as tk
from tkinter import ttk

from barcode_label_automation.ui_style import DIALOG_BG, configure_suite_style


def test_classic_dialog_theme_restyles_shared_controls():
    root = tk.Tk()
    root.withdraw()
    try:
        style = configure_suite_style(root, classic=True)
        assert style.lookup("Surface.TFrame", "background") == DIALOG_BG
        assert style.lookup("TLabel", "background") == DIALOG_BG
        assert style.lookup("PanelTitle.TLabel", "background") == DIALOG_BG
        assert style.lookup("Primary.TButton", "background") == "#fbfbfb"
        assert style.lookup("Primary.TButton", "bordercolor") == "#2f7fd0"
        assert style.lookup("Treeview.Heading", "background") == "#e8e8e8"
        assert style.lookup("DialogPrimary.TButton", "bordercolor") == "#2f7fd0"
        assert style.lookup("Dialog.TLabelframe", "background") == DIALOG_BG
    finally:
        root.destroy()


def test_suite_theme_unchanged_without_classic():
    root = tk.Tk()
    root.withdraw()
    try:
        style = configure_suite_style(root)
        assert style.lookup("Surface.TFrame", "background") == "#ffffff"
        assert style.lookup("Primary.TButton", "background") == "#a3d900"
        # Dialog styles stay available for shared dialogs in every program.
        assert style.lookup("Dialog.TFrame", "background") == DIALOG_BG
    finally:
        root.destroy()
