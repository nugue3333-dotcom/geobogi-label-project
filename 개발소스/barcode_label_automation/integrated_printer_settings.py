"""In-app printer setup using the same validation and RAW output settings as the suite."""
from __future__ import annotations

import json
import re
import threading
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from queue import Empty, Queue
from time import monotonic
from tkinter import colorchooser, messagebox, ttk

from .errors import ConfigError
from .media_geometry import logical_size
from .settings_app import (
    BRAND_LABELS,
    BRAND_VALUES,
    MODE_LABELS,
    MEDIA_HANDLING_LABELS,
    MEDIA_TYPE_LABELS,
    PRINT_METHOD_LABELS,
    load_settings,
    PrinterSettings,
    SettingsWindow,
    _read_parser,
    validate_settings,
    save_settings,
)
from .ui_style import classic_dialog_window
from .ui_window import set_initial_window_size

PROFILE_FIELDS = (
    "brand", "model", "dpi", "print_speed", "print_density", "print_method",
    "media_handling", "media_type", "gap_mm", "offset_x_mm", "offset_y_mm",
    "gap_offset_mm", "feed_offset_mm",
)


@dataclass(frozen=True)
class WindowsPrinter:
    name: str
    driver: str
    port: str
    dpi: int | None


def enumerate_windows_printers() -> list[WindowsPrinter]:
    try:
        import win32print
        from pywintypes import error
    except ImportError:
        return []
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    printers = []
    try:
        entries = win32print.EnumPrinters(flags, None, 2)
    except error as exc:
        raise OSError(str(exc)) from exc
    for entry in entries:
        mode = entry.get("pDevMode")
        width = getattr(mode, "PrintQuality", None)
        height = getattr(mode, "YResolution", None)
        # Negative PrintQuality values are quality presets, not resolutions.
        dpi = width if width in {203, 300, 600} and height in {None, 0, width} else None
        if entry.get("pPrinterName"):
            printers.append(WindowsPrinter(entry["pPrinterName"], entry.get("pDriverName") or "",
                                           entry.get("pPortName") or "", dpi))
    return sorted(printers, key=lambda printer: printer.name.casefold())


def _driver_brand(driver: str) -> str:
    prefix = driver.casefold().replace("zdesigner", "zebra")
    return next((brand for brand in BRAND_LABELS if re.search(rf"\b{brand}\b", prefix)), "")


class PrinterSettingsDialog(SettingsWindow, tk.Toplevel):
    def __init__(
        self, parent: tk.Misc, config_path: Path, *, start_tab: str = "connection",
        document: dict | None = None,
        prepare_document: Callable[[dict, tk.Misc], bool] | None = None,
        on_apply: Callable[[dict | None], None],
    ) -> None:
        super().__init__(parent)
        self.transient(parent)
        self._previous_grab = parent.grab_current()
        self._document = document
        self._prepare_document = prepare_document
        self._on_apply = on_apply
        self._start_tab = start_tab
        self._queues: dict[str, WindowsPrinter] = {}
        self._scan_after = None
        self._scan_succeeded = False
        self._profiles: dict[str, dict[str, object]] = {}
        try:
            self._initialize_settings(config_path)
            self._base_title = "프린터·용지 설정"
            self._set_settings_dirty(False)
            self._footer_save_button.configure(state="normal" if hasattr(self, "_defaults") else "disabled")
            self.grab_set()
            self.refresh_printers()
        except Exception:
            self.destroy()
            raise

    def _initial_printer_names(self) -> list[str]:
        return []

    def _configure_style(self) -> None:
        # The parent has already configured the suite's shared ttk styles.
        classic_dialog_window(self)

    def _build_ui(self) -> None:
        set_initial_window_size(self, preferred_width=760, preferred_height=720, minimum_width=660, minimum_height=560)
        footer = ttk.Frame(self, padding=(16, 10), style="Dialog.TFrame")
        footer.pack(side="bottom", fill="x")
        buttons = ttk.Frame(footer, style="Dialog.TFrame")
        buttons.pack(side="right")
        self._cancel_button = ttk.Button(buttons, text="취소", command=self.destroy, style="Dialog.TButton")
        self._cancel_button.pack(side="right")
        self._footer_save_button = ttk.Button(buttons, text="적용", command=self.save_to_file, style="DialogPrimary.TButton")
        self._footer_save_button.pack(side="right", padx=(0, 8))
        ttk.Label(footer, textvariable=self.status_var, style="DialogHint.TLabel", wraplength=410).pack(side="left", fill="x")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(12, 0))
        connection = self._add_tab("프린터 연결")
        paper = self._add_tab("용지·레이아웃")
        advanced = self._add_tab("고급 설정")

        self._build_connection_section(connection, 0, title="연결 방식과 프린터")
        self.printer_box.bind("<<ComboboxSelected>>", self._select_queue)
        device = self._section_card(connection, 1, "장비와 해상도")
        device.columnconfigure(0, weight=1)
        self.driver_var = tk.StringVar(master=self)
        self.driver_dpi_var = tk.StringVar(master=self)
        self.model_var = tk.StringVar(master=self)
        fields = [
            ("Windows 드라이버 / 포트", ttk.Label(device, textvariable=self.driver_var, wraplength=450)),
            ("제조사", ttk.Combobox(device, textvariable=self.brand_var, values=list(BRAND_VALUES), state="readonly")),
            ("모델", ttk.Entry(device, textvariable=self.model_var)),
            ("출력 해상도(DPI)", ttk.Combobox(device, textvariable=self.dpi_var, values=(203, 300, 600), state="readonly")),
            ("해상도 확인", ttk.Label(device, textvariable=self.driver_dpi_var, wraplength=460)),
        ]
        for row, (label, field) in enumerate(fields):
            self._labeled_widget(device, row * 2, 0, label, field)
        fields[1][1].bind("<<ComboboxSelected>>", self._sync_media_handling_state)
        self.model_var.trace_add("write", self._mark_settings_dirty)
        self.notebook.select(paper.master.master if self._start_tab == "paper" else connection.master.master)

        self._build_label_section(paper, 0, show_dpi=False)
        self._paper_controls(paper)
        # Reuse the tuning/method/handling controls. Brand is selected on the connection tab.
        self._build_printer_section(advanced, 0, show_brand=False)
        self._barcode_options = ttk.Frame(advanced, style="Body.TFrame")
        self._barcode_options.columnconfigure(0, weight=1)
        self._barcode_toggle = ttk.Button(advanced, text="자동 배치용 바코드 설정 펼치기",
                                           command=self._toggle_barcode_options)
        self._barcode_toggle.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self._build_barcode_section(self._barcode_options, 0)
        ttk.Label(advanced, textvariable=self.validation_var, wraplength=560, style="DialogHint.TLabel").grid(
            row=3, column=0, sticky="ew", pady=6)
        ttk.Button(advanced, text="고객용 매뉴얼", command=self.open_manual).grid(row=4, column=0, sticky="w")

    def _add_tab(self, name: str) -> ttk.Frame:
        page = ttk.Frame(self.notebook)
        self.notebook.add(page, text=name)
        canvas = tk.Canvas(page, highlightthickness=0)
        scrollbar = ttk.Scrollbar(page, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        body = ttk.Frame(canvas, padding=(12, 12), style="Body.TFrame")
        body.columnconfigure(0, weight=1)
        item = canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
        body.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        self.bind("<MouseWheel>", lambda event: canvas.yview_scroll(-int(event.delta / 120), "units")
                  if self.notebook.select() == str(page) else None, add="+")
        return body

    def _paper_controls(self, parent: ttk.Frame) -> None:
        self.use_as_default_var = tk.BooleanVar(master=self, value=self._document is None)
        self.layout_vars: dict[str, tk.Variable] = {}
        if self._document is None:
            return
        frame = self._section_card(parent, 1, "현재 도안 레이아웃")
        for column in (0, 1):
            frame.columnconfigure(column, weight=1)
        fields = (
            ("margin_left_mm", "왼쪽 여백(mm)", 0), ("margin_right_mm", "오른쪽 여백(mm)", 0),
            ("margin_top_mm", "위 여백(mm)", 0), ("margin_bottom_mm", "아래 여백(mm)", 0),
            ("columns", "라벨 열 수", 1), ("column_gap_mm", "열 사이 간격(mm)", 0),
            ("corner_radius_mm", "모서리 반경(mm)", 3.18), ("paper_background", "배경 색", ""),
        )
        for index, (key, label, fallback) in enumerate(fields):
            row, column = divmod(index, 2)
            variable = self.layout_vars[key] = tk.StringVar(master=self, value=self._document.get(key, fallback))
            self._labeled_widget(frame, row * 2, column, label, ttk.Entry(frame, textvariable=variable, width=10))
        shape = self.layout_vars["paper_shape"] = tk.StringVar(master=self, value=self._document.get("paper_shape", "rounded"))
        shapes = ttk.Frame(frame, style="Surface.TFrame")
        shapes.grid(row=8, column=0, columnspan=2, sticky="w")
        for key, text in (("rect", "직사각형"), ("rounded", "둥근 직사각형"), ("ellipse", "타원형")):
            ttk.Radiobutton(shapes, variable=shape, value=key, text=text).pack(side="left", padx=(0, 8))
        background = self.layout_vars["print_background"] = tk.BooleanVar(master=self, value=bool(self._document.get("print_background")))
        ttk.Checkbutton(frame, text="배경 인쇄", variable=background).grid(row=9, column=0, sticky="w")
        ttk.Button(frame, text="색 선택", command=self._choose_color).grid(row=9, column=1, sticky="w")
        ttk.Checkbutton(frame, text="크기와 방향을 새 도안 기본값에도 사용", variable=self.use_as_default_var).grid(
            row=10, column=0, columnspan=2, sticky="w", pady=(8, 0))
        for variable in (*self.layout_vars.values(), self.use_as_default_var):
            variable.trace_add("write", self._mark_settings_dirty)

    def _choose_color(self) -> None:
        variable = self.layout_vars["paper_background"]
        current = variable.get()
        _, color = colorchooser.askcolor(color=current if re.fullmatch(r"#[0-9a-fA-F]{6}", current) else "#ffffff", parent=self)
        if color:
            variable.set(color)

    def _read_settings(self) -> PrinterSettings:
        self._config_before = self.config_path.read_bytes() if self.config_path.is_file() else None
        self._defaults = original = load_settings(self.config_path)
        parser = _read_parser(self.config_path)
        self._profiles = json.loads(parser.get("windows_printer_profiles", "profiles_json", fallback="{}"))
        if original.mode == "windows_raw" and original.windows_printer_name not in {"", "auto"}:
            self._profiles[original.windows_printer_name.casefold()] = {
                name: getattr(original, name) for name in PROFILE_FIELDS
            }
        size = logical_size(original.width_mm, original.height_mm, original.print_orientation)
        if self._document is None:
            return replace(original, width_mm=size[0], height_mm=size[1])
        return replace(original, width_mm=float(self._document["width_mm"]),
                       height_mm=float(self._document["height_mm"]),
                       print_orientation=str(self._document.get("print_orientation", "normal")))

    def _populate_settings(self, settings: PrinterSettings) -> None:
        self.model_var.set(settings.model)
        super()._populate_settings(settings)

    def _collect_settings(self) -> PrinterSettings:
        self._saved_model = self.model_var.get().strip()
        return super()._collect_settings()

    def _validate_collected_settings(self, settings: PrinterSettings) -> None:
        width, height = logical_size(settings.width_mm, settings.height_mm, settings.print_orientation)
        report = validate_settings(replace(settings, width_mm=width, height_mm=height))
        if report.errors:
            raise ConfigError("\n".join(report.errors))

    def _sync_connection_state(self) -> None:
        super()._sync_connection_state()
        self.printer_box.configure(state="readonly")
        self.printer_label.configure(state="normal")
        self._show_queue_info()

    def _show_queue_info(self) -> None:
        if self.mode_var.get() != MODE_LABELS["windows_raw"]:
            self.driver_var.set("LAN 직접 연결")
            self.driver_dpi_var.set("장비에 표시된 해상도를 선택하세요.")
            return
        queue = self._queues.get(self.printer_name_var.get())
        self.driver_var.set(f"{queue.driver or '—'} / {queue.port or '—'}" if queue else "목록에서 프린터를 선택하세요.")
        self.driver_dpi_var.set(f"드라이버 {queue.dpi} DPI · 장비 해상도와 대조하세요." if queue and queue.dpi
                                else "장비 해상도를 확인해 203 / 300 / 600 중 선택하세요.")

    def refresh_printers(self) -> None:
        self.refresh_button.configure(state="disabled")
        self.status_var.set("Windows 프린터 목록을 확인하는 중입니다.")
        results: Queue = Queue()

        def scan() -> None:
            try:
                results.put((enumerate_windows_printers(), ""))
            except OSError as exc:
                results.put(([], str(exc)))

        threading.Thread(target=scan, daemon=True).start()
        deadline = monotonic() + 5

        def poll() -> None:
            self._scan_after = None
            try:
                found, error = results.get_nowait()
            except Empty:
                if monotonic() < deadline:
                    self._scan_after = self.after(60, poll)
                    return
                found, error = [], "Windows 인쇄 서비스 응답 시간이 초과되었습니다."
            self.refresh_button.configure(state="normal")
            self._scan_succeeded = not error
            if error:
                self.status_var.set(f"목록 확인 실패 · {error}")
                return
            self._queues = {item.name: item for item in found}
            self.printer_names = list(self._queues)
            self.printer_box.configure(values=self.printer_names)
            self._show_queue_info()
            self.status_var.set(f"설치된 프린터 {len(found)}개" if found else "설치된 프린터가 없습니다. Windows에서 드라이버를 설치하세요.")

        self._scan_after = self.after(0, poll)

    def _select_queue(self, _event: object = None) -> None:
        queue = self._queues.get(self.printer_name_var.get())
        if queue is None:
            return
        profile = self._profiles.get(queue.name.casefold())
        brand = _driver_brand(queue.driver)
        if profile:
            settings = replace(self._defaults, **{name: profile[name] for name in PROFILE_FIELDS if name in profile})
        else:
            model = re.sub(r"^(BIXOLON|TSC|ZDesigner|Zebra|SEWOO)\s+", "", queue.driver, flags=re.I)
            settings = replace(
                self._defaults, brand=brand or "bixolon", model=model if brand else "",
                dpi=queue.dpi or 203, print_speed=3 if brand == "bixolon" else 4,
                print_density={"bixolon": 20, "tsc": 8}.get(brand, 10),
                print_method="direct_thermal", media_handling="tear_off", offset_x_mm=0, offset_y_mm=0,
                gap_offset_mm=0 if brand == "tsc" else None, feed_offset_mm=None,
            )
        self._offset_context = None
        self._offset_drafts = {}
        self._suspend_dirty_tracking = True
        try:
            self.mode_var.set(MODE_LABELS["windows_raw"])
            self.brand_var.set(BRAND_LABELS[settings.brand] if profile or brand else "")
            self.model_var.set(settings.model)
            self.dpi_var.set(str(settings.dpi) if profile or queue.dpi else "")
            self.print_speed_var.set(str(settings.print_speed))
            self.print_density_var.set(str(settings.print_density))
            self.media_handling_var.set(MEDIA_HANDLING_LABELS[settings.media_handling])
            self.media_type_var.set(MEDIA_TYPE_LABELS[settings.media_type])
            self.print_method_var.set(PRINT_METHOD_LABELS[settings.print_method])
            self.gap_var.set(str(settings.gap_mm))
            for key in ("offset_x", "offset_y", "gap_offset", "feed_offset"):
                value = getattr(settings, f"{key}_mm")
                getattr(self, f"{key}_var").set("현재 프린터 설정 사용" if value is None else str(value))
            self._sync_media_handling_state()
        finally:
            self._suspend_dirty_tracking = False
        self._mark_settings_dirty()
        self._sync_connection_state()

    def check_connection(self) -> None:
        if self.mode_var.get() == MODE_LABELS["windows_raw"]:
            name = self.printer_name_var.get()
            self.status_var.set(f"Windows 등록 확인 · {name} / {self._queues[name].port}"
                                if name in self._queues else "목록을 새로고침한 뒤 프린터를 선택하세요.")
            return
        super().check_connection()

    def save_to_file(self) -> bool:
        try:
            if not hasattr(self, "_defaults"):
                raise ConfigError("현재 설정을 읽을 수 없습니다.")
            current = self.config_path.read_bytes() if self.config_path.is_file() else None
            if current != self._config_before:
                raise ConfigError("다른 창에서 설정을 변경했습니다. 이 창을 닫고 다시 열어 주세요.")
            settings = self._collect_settings()
            physical = logical_size(settings.width_mm, settings.height_mm, settings.print_orientation)
            if settings.mode == "windows_raw" and settings.windows_printer_name not in self._queues:
                unchanged = (self._defaults.mode == settings.mode
                             and self._defaults.windows_printer_name == settings.windows_printer_name)
                if not unchanged or self._scan_succeeded:
                    raise ConfigError("Windows 목록에서 설치된 프린터를 선택하세요.")
            document = None
            if self._document is not None:
                changed = dict(self._document, **{key: var.get() for key, var in self.layout_vars.items()})
                changed["paper_background"] = changed["paper_background"].strip()
                changed.update(width_mm=settings.width_mm, height_mm=settings.height_mm,
                               print_orientation=settings.print_orientation)
                if self._prepare_document is not None and not self._prepare_document(changed, self):
                    return False
                document = changed
            if self.use_as_default_var.get():
                stored = replace(settings, width_mm=physical[0], height_mm=physical[1])
            else:
                stored = replace(settings, width_mm=self._defaults.width_mm, height_mm=self._defaults.height_mm,
                                 print_orientation=self._defaults.print_orientation)
            if settings.mode == "windows_raw":
                self._profiles[settings.windows_printer_name.casefold()] = {
                    key: getattr(settings, key) for key in PROFILE_FIELDS
                }
            save_settings(self.config_path, stored, printer_profiles=self._profiles,
                          use_document_media=self._document is not None)
        except (ConfigError, OSError, ValueError) as exc:
            self.status_var.set("설정을 적용하지 못했습니다.")
            messagebox.showwarning("설정 확인", str(exc), parent=self)
            return False
        self.destroy()
        self._on_apply(document)
        return True

    def _confirm_close(self) -> None:
        self.destroy()

    def destroy(self) -> None:
        if self._scan_after is not None:
            self.after_cancel(self._scan_after)
        super().destroy()
        if self._previous_grab is not None and self._previous_grab.winfo_exists():
            self._previous_grab.grab_set()
