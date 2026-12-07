from __future__ import annotations

from .label_media import write_config_atomic

import argparse
import json
import math
import os
import sys
import tkinter as tk
from configparser import ConfigParser
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import messagebox, ttk

from .barcode_catalog import BARCODE_TYPES as CATALOG_TYPES, BARCODE_1D_TYPES
from .brand_assets import apply_window_icon, load_header_logo
from .config import (
    DEFAULTS,
    read_media_number,
    read_gap_offset,
    read_encoder_options,
    SUPPORTED_BARCODE_TYPES,
    SUPPORTED_MEDIA_HANDLING,
    SUPPORTED_MEDIA_TYPES,
    SUPPORTED_PRINT_METHODS,
    SUPPORTED_PRINT_ORIENTATIONS,
    is_printer_model_approved,
    supported_media_handling_for_brand,
)
from .errors import ConfigError, PrinterError
from .printers.network import check_connection as check_network_connection
from .runtime_paths import executable_dir, runtime_base_dir
from .ui_tokens import COLORS, SPACING, TYPOGRAPHY
from .ui_style import configure_suite_style
from .ui_window import set_initial_window_size
from .printer_offsets import validate_offsets


BRAND_LABELS = {
    "bixolon": "BIXOLON / \ube45\uc194\ub860",
    "tsc": "TSC",
    "zebra": "Zebra / \uc81c\ube0c\ub77c",
    "sewoo": "SEWOO / \uc138\uc6b0\ud14c\ud06c",
}
MODE_LABELS = {
    "network": "LAN / \ub124\ud2b8\uc6cc\ud06c",
    "windows_raw": "USB / Windows",
}
PRINT_METHOD_LABELS = {
    "direct_thermal": "\uac10\uc5f4 / \ub9ac\ubcf8 \uc5c6\uc74c",
    "thermal_transfer": "\uc5f4\uc804\uc0ac / \ub9ac\ubcf8",
}
PRINT_ORIENTATION_LABELS = {
    "normal": "세로",
    "landscape": "가로",
    "rotate_180": "세로 180도",
    "landscape_180": "가로 180도",
}
MEDIA_HANDLING_LABELS = {
    "tear_off": "뜯어내기",
    "cutter": "커터",
    "peeler": "필러",
    "printer_default": "본체 설정 유지",
}
MEDIA_TYPE_LABELS = {
    "gap": "갭 용지",
    "black_mark": "블랙마크 용지",
    "continuous": "연속 용지",
}
BARCODE_TYPE_LABELS = {key: ("1D - " if key in BARCODE_1D_TYPES else "2D - ") + label for key, label in CATALOG_TYPES.items()}

BRAND_VALUES = {label: value for value, label in BRAND_LABELS.items()}
MODE_VALUES = {label: value for value, label in MODE_LABELS.items()}
PRINT_METHOD_VALUES = {label: value for value, label in PRINT_METHOD_LABELS.items()}
PRINT_ORIENTATION_VALUES = {label: value for value, label in PRINT_ORIENTATION_LABELS.items()}
MEDIA_HANDLING_VALUES = {label: value for value, label in MEDIA_HANDLING_LABELS.items()}
MEDIA_TYPE_VALUES = {label: value for value, label in MEDIA_TYPE_LABELS.items()}
BARCODE_TYPE_VALUES = {label: value for value, label in BARCODE_TYPE_LABELS.items()}


@dataclass(frozen=True)
class SettingsValidationReport:
    errors: tuple[str, ...]
    warnings: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass(frozen=True)
class PrinterSettings:
    brand: str
    mode: str
    print_method: str
    ip: str
    port: int
    windows_printer_name: str
    width_mm: float
    height_mm: float
    dpi: int
    gap_mm: float
    offset_x_mm: float = 0.0
    offset_y_mm: float = 0.0
    gap_offset_mm: float | None = None
    feed_offset_mm: float | None = None
    bixolon_extended_stop: bool = False
    model: str = ""
    media_type: str = "gap"
    media_handling: str = "tear_off"
    print_orientation: str = "normal"
    print_speed: int = 4
    print_density: int = 8
    barcode_type: str = "code128"
    barcode_auto_layout: bool = True
    barcode_x: int = 130
    barcode_y: int = 115
    barcode_rotation: int = 0
    one_d_height: int = 80
    one_d_narrow: int = 2
    one_d_wide: int = 2
    one_d_human_readable: bool = True
    qr_model: int = 2
    qr_ecc: str = "M"
    qr_cell_size: int = 4
    datamatrix_cell_size: int = 4
    pdf417_rows: int = 30
    pdf417_columns: int = 5
    pdf417_security_level: int = 2
    pdf417_module_width: int = 3
    pdf417_module_height: int = 10
    encoder_options: dict[str, object] = field(default_factory=dict)


def app_base_dir() -> Path:
    return runtime_base_dir(executable_dir())


def config_path_for_app() -> Path:
    return app_base_dir() / "config.ini"


def load_settings(path: str | Path) -> PrinterSettings:
    config_path = Path(path)
    parser = _read_parser(config_path)
    brand = parser.get("printer", "brand", fallback="bixolon").strip().lower()
    model = parser.get("printer", "model", fallback="").strip()
    mode = parser.get("printer", "mode", fallback="network").strip().lower()
    print_method = parser.get("printer", "print_method", fallback="direct_thermal").strip().lower()
    print_orientation = parser.get("printer", "print_orientation", fallback="normal").strip().lower()
    media_handling = parser.get("printer", "media_handling", fallback="tear_off").strip().lower()
    media_type = parser.get("label", "media_type", fallback="gap").strip().lower()
    print_speed = _read_setting_print_tuning(parser, "speed", brand, {"bixolon": 3, "tsc": 4, "zebra": 4, "sewoo": 4}, 1, 20)
    print_density = _read_setting_print_tuning(parser, "density", brand, {"bixolon": 20, "tsc": 8, "zebra": 10, "sewoo": 10}, 0, 30)
    barcode_type = parser.get("barcode", "type", fallback="code128").strip().lower()
    if barcode_type == "qrcode":
        barcode_type = "qr"
    if barcode_type in {"data_matrix", "dmatrix", "dm"}:
        barcode_type = "datamatrix"
    return PrinterSettings(
        brand=brand if brand in BRAND_LABELS else "bixolon",
        model=model,
        mode=mode if mode in MODE_LABELS else "network",
        print_method=print_method if print_method in SUPPORTED_PRINT_METHODS else "direct_thermal",
        print_orientation=print_orientation if print_orientation in SUPPORTED_PRINT_ORIENTATIONS else "normal",
        media_handling=media_handling if media_handling in SUPPORTED_MEDIA_HANDLING else "tear_off",
        ip=parser.get("printer", "ip", fallback="192.168.0.50").strip(),
        port=parser.getint("printer", "port", fallback=9100),
        windows_printer_name=parser.get("printer", "windows_printer_name", fallback="auto").strip(),
        width_mm=parser.getfloat("label", "width_mm", fallback=50),
        height_mm=parser.getfloat("label", "height_mm", fallback=30),
        dpi=parser.getint("label", "dpi", fallback=203),
        gap_mm=parser.getfloat("label", "gap_mm", fallback=3),
        offset_x_mm=read_media_number(parser, "offset_x_mm", default="0"),
        offset_y_mm=read_media_number(parser, "offset_y_mm", default="0"),
        gap_offset_mm=read_gap_offset(parser, brand),
        feed_offset_mm=read_media_number(parser, "feed_offset_mm"),
        bixolon_extended_stop=parser.getboolean("label", "bixolon_extended_stop", fallback=False),
        media_type=media_type if media_type in SUPPORTED_MEDIA_TYPES else "gap",
        print_speed=print_speed,
        print_density=print_density,
        barcode_type=barcode_type if barcode_type in SUPPORTED_BARCODE_TYPES else "code128",
        barcode_auto_layout=parser.getboolean("barcode", "auto_layout", fallback=True),
        barcode_x=parser.getint("barcode", "x", fallback=130),
        barcode_y=parser.getint("barcode", "y", fallback=115),
        barcode_rotation=parser.getint("barcode", "rotation", fallback=0),
        one_d_height=parser.getint("barcode.1d", "height", fallback=80),
        one_d_narrow=parser.getint("barcode.1d", "narrow", fallback=2),
        one_d_wide=_read_setting_one_d_wide(parser, brand),
        one_d_human_readable=parser.getboolean("barcode.1d", "human_readable", fallback=True),
        qr_model=parser.getint("barcode.qr", "model", fallback=2),
        qr_ecc=parser.get("barcode.qr", "ecc", fallback="M").strip().upper(),
        qr_cell_size=parser.getint("barcode.qr", "cell_size", fallback=4),
        datamatrix_cell_size=parser.getint("barcode.datamatrix", "cell_size", fallback=4),
        pdf417_rows=parser.getint("barcode.pdf417", "rows", fallback=30),
        pdf417_columns=parser.getint("barcode.pdf417", "columns", fallback=5),
        pdf417_security_level=parser.getint("barcode.pdf417", "security_level", fallback=2),
        pdf417_module_width=parser.getint("barcode.pdf417", "module_width", fallback=3),
        pdf417_module_height=parser.getint("barcode.pdf417", "module_height", fallback=10),
        encoder_options=read_encoder_options(parser, barcode_type),
    )


def save_settings(
    path: str | Path, settings: PrinterSettings, *,
    printer_profiles: dict[str, dict[str, object]] | None = None,
    use_document_media: bool = False,
) -> None:
    _validate_settings(settings)
    config_path = Path(path)
    parser = _read_parser(config_path)
    _ensure_sections(parser)

    brand_changed = parser.get("printer", "brand", fallback="") != settings.brand
    parser.set("printer", "brand", settings.brand)
    if settings.model.strip():
        parser.set("printer", "model", settings.model.strip())
    else:
        parser.remove_option("printer", "model")
    parser.set("printer", "mode", settings.mode)
    parser.set("printer", "print_method", settings.print_method)
    parser.set("printer", "print_orientation", settings.print_orientation)
    parser.set("printer", "media_handling", settings.media_handling)
    parser.set("printer", "speed", str(settings.print_speed))
    parser.set("printer", "density", str(settings.print_density))
    if printer_profiles is None or brand_changed:
        parser.set("printer", "language", "auto")
        parser.set("printer", "command_encoding", "auto")
    parser.set("printer", "ip", settings.ip)
    parser.set("printer", "port", str(settings.port))
    parser.set("printer", "windows_printer_name", settings.windows_printer_name or "auto")

    parser.set("label", "width_mm", str(settings.width_mm))
    parser.set("label", "height_mm", str(settings.height_mm))
    parser.set("label", "dpi", str(settings.dpi))
    parser.set("label", "gap_mm", _format_float(settings.gap_mm))
    for key in ("offset_x_mm", "offset_y_mm", "gap_offset_mm", "feed_offset_mm"):
        value = getattr(settings, key)
        parser.set("label", key, "auto" if value is None else _format_float(value))
    parser.set("label", "offsets_profile", settings.brand)
    if printer_profiles is None or brand_changed:
        parser.remove_option("label", "bixolon_extended_stop")
    parser.set("label", "media_type", settings.media_type)

    parser.set("barcode", "type", settings.barcode_type)
    parser.set("barcode", "options_json", json.dumps(settings.encoder_options, ensure_ascii=True))
    parser.set("barcode", "auto_layout", "yes" if settings.barcode_auto_layout else "no")
    parser.set("barcode", "x", str(settings.barcode_x))
    parser.set("barcode", "y", str(settings.barcode_y))
    parser.set("barcode", "rotation", str(settings.barcode_rotation))
    parser.set("barcode.1d", "height", str(settings.one_d_height))
    parser.set("barcode.1d", "narrow", str(settings.one_d_narrow))
    parser.set("barcode.1d", "wide", str(settings.one_d_wide))
    parser.set("barcode.1d", "human_readable", "yes" if settings.one_d_human_readable else "no")
    parser.set("barcode.qr", "model", str(settings.qr_model))
    parser.set("barcode.qr", "ecc", settings.qr_ecc)
    parser.set("barcode.qr", "cell_size", str(settings.qr_cell_size))
    parser.set("barcode.datamatrix", "cell_size", str(settings.datamatrix_cell_size))
    parser.set("barcode.pdf417", "rows", str(settings.pdf417_rows))
    parser.set("barcode.pdf417", "columns", str(settings.pdf417_columns))
    parser.set("barcode.pdf417", "security_level", str(settings.pdf417_security_level))
    parser.set("barcode.pdf417", "module_width", str(settings.pdf417_module_width))
    parser.set("barcode.pdf417", "module_height", str(settings.pdf417_module_height))

    if not parser.has_section("data"):
        parser.add_section("data")
    if not parser.has_option("data", "excel_file"):
        parser.set("data", "excel_file", DEFAULTS["data"]["excel_file"])
    if not parser.has_option("data", "output_dir"):
        parser.set("data", "output_dir", DEFAULTS["data"]["output_dir"])

    if printer_profiles is not None:
        if not parser.has_section("windows_printer_profiles"):
            parser.add_section("windows_printer_profiles")
        parser.set("windows_printer_profiles", "profiles_json", json.dumps(printer_profiles, ensure_ascii=True))
    if use_document_media:
        if not parser.has_section("designer"):
            parser.add_section("designer")
        parser.set("designer", "use_document_media", "yes")
    write_config_atomic(config_path, parser)


def installed_printers() -> list[str]:
    try:
        import win32print
    except ImportError:
        return []
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    names = [printer[2] for printer in win32print.EnumPrinters(flags)]
    return sorted({name for name in names if name})


def check_network(ip: str, port: int, timeout: float = 2.0) -> None:
    check_network_connection(ip, port, timeout=timeout)


def validate_settings(settings: PrinterSettings) -> SettingsValidationReport:
    errors: list[str] = []
    warnings: list[str] = []

    if settings.brand not in BRAND_LABELS:
        errors.append("프린터 브랜드를 선택하세요.")
    elif not is_printer_model_approved(settings.brand, settings.model):
        errors.append(
            "SEWOO는 제조사 ZPL 근거와 실제 출력 확인 후 docs/PRODUCT_PACKAGES.md에 승인된 모델만 저장할 수 있습니다."
        )
    if settings.mode not in MODE_LABELS:
        errors.append("연결 방식을 선택하세요.")
    if settings.print_method not in SUPPORTED_PRINT_METHODS:
        errors.append("인쇄 방식을 선택하세요.")
    if settings.print_orientation not in SUPPORTED_PRINT_ORIENTATIONS:
        errors.append("인쇄 방향은 세로, 가로, 세로 180도, 가로 180도 중 하나를 선택하세요.")
    if settings.media_handling not in SUPPORTED_MEDIA_HANDLING:
        errors.append("인쇄후작업을 선택하세요.")
    if settings.media_handling in SUPPORTED_MEDIA_HANDLING:
        if settings.media_handling not in supported_media_handling_for_brand(settings.brand):
            if settings.brand == "sewoo":
                errors.append("SEWOO는 공식 모델별 근거가 승인될 때까지 인쇄후작업을 뜯어내기만 사용할 수 있습니다.")
            elif settings.brand == "bixolon" and settings.media_handling == "peeler":
                errors.append("BIXOLON/SLCS 필러 명령은 아직 지원하지 않습니다. 인쇄후작업을 뜯어내기 또는 커터로 선택하세요.")
            else:
                errors.append("선택한 브랜드에서 지원하지 않는 인쇄후작업입니다.")
    if settings.barcode_type not in SUPPORTED_BARCODE_TYPES:
        errors.append("바코드 종류를 선택하세요.")
    try:
        option_parser = ConfigParser(interpolation=None)
        option_parser.add_section("barcode")
        option_parser.set("barcode", "options_json", json.dumps(settings.encoder_options))
        read_encoder_options(option_parser, settings.barcode_type)
    except (ConfigError, ValueError, TypeError) as exc:
        errors.append(str(exc))
    for dimension in (settings.width_mm, settings.height_mm):
        if isinstance(dimension, bool) or not math.isfinite(dimension) or not 0 < dimension <= 300:
            errors.append("용지 가로·세로는 0보다 크고 300mm 이하인 숫자로 입력하세요.")
        elif round(dimension / 25.4 * settings.dpi) < 1:
            errors.append("용지 규격은 현재 DPI에서 최소 1도트여야 합니다.")
    for value in (settings.offset_x_mm, settings.offset_y_mm):
        if isinstance(value, bool) or not math.isfinite(value) or abs(value) > 300:
            errors.append("좌우·상하 보정은 -300부터 300mm 사이 유한한 숫자로 입력하세요.")
    if settings.media_handling == "printer_default" and (
        settings.gap_offset_mm is not None or settings.feed_offset_mm is not None
    ):
        errors.append("본체 커터·센서 설정 유지에서는 두 오프셋을 현재 프린터 설정 사용(auto)으로 선택하세요.")
    try:
        validate_offsets({"bixolon": "slcs", "tsc": "tspl", "zebra": "zpl", "sewoo": "zpl"}.get(settings.brand),
                         settings.media_type, settings.height_mm, settings.dpi,
                         settings.gap_offset_mm, settings.feed_offset_mm,
                         brand=settings.brand, model=settings.model,
                         extended_stop=settings.bixolon_extended_stop)
    except ValueError as exc:
        errors.append(str(exc))
    if settings.dpi not in {203, 300, 600}:
        errors.append("DPI는 203, 300, 600 중 하나로 입력하세요.")
    if not math.isfinite(settings.gap_mm) or settings.gap_mm < 0:
        errors.append("라벨 간격은 0 이상이어야 합니다.")
    if settings.media_type not in SUPPORTED_MEDIA_TYPES:
        errors.append("용지 유형을 선택하세요.")
    if settings.media_type in {"gap", "black_mark"} and settings.gap_mm <= 0:
        errors.append("갭 용지와 블랙마크 용지는 간격(mm)을 0보다 크게 입력하세요.")
    if settings.media_type == "continuous" and settings.gap_mm > 0:
        warnings.append("연속 용지는 간격(mm)을 0으로 두는 것을 권장합니다.")
    if settings.print_speed < 1 or settings.print_speed > 20:
        errors.append("인쇄속도는 1부터 20 사이로 입력하세요.")
    if settings.print_density < 0 or settings.print_density > 30:
        errors.append("농도는 0부터 30 사이로 입력하세요.")
    if settings.barcode_rotation not in {0, 90, 180, 270}:
        errors.append("바코드 회전은 0, 90, 180, 270 중 하나입니다.")
    if min(settings.barcode_x, settings.barcode_y) < 0:
        errors.append("바코드 X/Y 좌표는 0 이상이어야 합니다.")
    if min(settings.one_d_height, settings.one_d_narrow, settings.one_d_wide) <= 0:
        errors.append("1D 바코드 높이/너비 설정은 1 이상이어야 합니다.")
    if settings.qr_ecc not in {"L", "M", "Q", "H"}:
        errors.append("QR ECC는 L, M, Q, H 중 하나입니다.")
    if settings.mode == "network":
        if not settings.ip.strip():
            errors.append("LAN 연결은 프린터 IP가 필요합니다.")
        elif any(char.isspace() for char in settings.ip.strip()):
            errors.append("프린터 IP 또는 호스트명에는 공백을 넣을 수 없습니다.")
        if settings.port <= 0 or settings.port > 65535:
            errors.append("포트는 1부터 65535 사이로 입력하세요.")
        elif settings.port != 9100:
            warnings.append("RAW LAN 프린터는 보통 9100 포트를 사용합니다. 장비 설정이 다를 때만 변경하세요.")
    if settings.mode == "windows_raw" and not _usable_printer_name(settings.windows_printer_name):
        errors.append("USB 연결은 Windows 프린터 이름이 필요합니다.")

    return SettingsValidationReport(tuple(errors), tuple(warnings))


def _read_parser(path: Path) -> ConfigParser:
    parser = ConfigParser(interpolation=None)
    parser.read_dict(DEFAULTS)
    if path.exists():
        parser.read(path, encoding="utf-8-sig")
    return parser


def _ensure_sections(parser: ConfigParser) -> None:
    for section, values in DEFAULTS.items():
        if not parser.has_section(section):
            parser.add_section(section)
        for option, value in values.items():
            if not parser.has_option(section, option):
                parser.set(section, option, value)


def _read_setting_one_d_wide(parser: ConfigParser, brand: str) -> int:
    raw_wide = parser.get("barcode.1d", "wide", fallback="auto").strip().lower()
    if raw_wide in {"", "auto"}:
        return 6 if brand == "bixolon" else 2
    return int(raw_wide)


def _read_setting_print_tuning(
    parser: ConfigParser,
    option: str,
    brand: str,
    defaults: dict[str, int],
    minimum: int,
    maximum: int,
) -> int:
    raw_value = parser.get("printer", option, fallback="auto").strip().lower()
    if raw_value in {"", "auto"}:
        return defaults.get(brand, defaults["bixolon"])
    value = int(raw_value)
    return max(minimum, min(maximum, value))


def _validate_settings(settings: PrinterSettings) -> None:
    report = validate_settings(settings)
    if report.errors:
        raise ValueError("\n".join(report.errors))


def _parse_int_field(text: str, label: str, *, default: int | None = None) -> int:
    value = text.strip()
    if not value:
        if default is not None:
            return default
        raise ValueError(f"{label}을 입력하세요.")
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{label}은 숫자로 입력하세요.") from exc


def _parse_float_field(text: str, label: str, *, default: float | None = None) -> float:
    value = text.strip()
    if not value:
        if default is not None:
            return default
        raise ValueError(f"{label}을 입력하세요.")
    try:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("유한한 숫자가 필요합니다.")
        return number
    except ValueError as exc:
        raise ValueError(f"{label}은 숫자로 입력하세요.") from exc


def _usable_printer_name(name: str) -> bool:
    return bool(name.strip()) and name.strip().lower() != "auto"


def _format_float(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)


class SettingsWindow:
    def _initialize_settings(self, config_path: Path) -> None:
        self._display_scale = self._resolve_display_scale()
        self._base_title = "채움랩 프린터 설정"
        self._settings_dirty = False
        self._suspend_dirty_tracking = False
        self.config_path = config_path
        self.base_dir = config_path.parent
        self.install_dir = executable_dir() if getattr(sys, "frozen", False) else self.base_dir
        self.printer_names = self._initial_printer_names()
        self.title(self._base_title)
        apply_window_icon(self, base_dir=self.base_dir, install_dir=self.install_dir, app_role="settings")
        set_initial_window_size(
            self,
            preferred_width=1280,
            preferred_height=860,
            minimum_width=900,
            minimum_height=680,
        )
        self.configure(bg=COLORS.background)

        self.brand_var = tk.StringVar()
        self._saved_model = ""
        self.mode_var = tk.StringVar()
        self.print_method_var = tk.StringVar()
        self.print_orientation_var = tk.StringVar()
        self.media_handling_var = tk.StringVar()
        self.print_speed_var = tk.StringVar()
        self.print_density_var = tk.StringVar()
        self.ip_var = tk.StringVar()
        self.port_var = tk.StringVar()
        self.printer_name_var = tk.StringVar()
        self.width_var = tk.StringVar()
        self.height_var = tk.StringVar()
        self.dpi_var = tk.StringVar()
        self.gap_var = tk.StringVar()
        self.offset_x_var = tk.StringVar()
        self.offset_y_var = tk.StringVar()
        self.gap_offset_var = tk.StringVar()
        self.feed_offset_var = tk.StringVar()
        self.media_type_var = tk.StringVar()
        self.encoder_options: dict[str, object] = {}
        self._encoder_options_type = "code128"
        self.barcode_type_var = tk.StringVar()
        self.barcode_auto_layout_var = tk.BooleanVar()
        self.barcode_x_var = tk.StringVar()
        self.barcode_y_var = tk.StringVar()
        self.barcode_rotation_var = tk.StringVar()
        self.one_d_height_var = tk.StringVar()
        self.one_d_narrow_var = tk.StringVar()
        self.one_d_wide_var = tk.StringVar()
        self.one_d_human_readable_var = tk.BooleanVar()
        self.qr_model_var = tk.StringVar()
        self.qr_ecc_var = tk.StringVar()
        self.qr_cell_size_var = tk.StringVar()
        self.datamatrix_cell_size_var = tk.StringVar()
        self.pdf417_rows_var = tk.StringVar()
        self.pdf417_columns_var = tk.StringVar()
        self.pdf417_security_var = tk.StringVar()
        self.pdf417_module_width_var = tk.StringVar()
        self.pdf417_module_height_var = tk.StringVar()
        self.status_var = tk.StringVar()
        self.document_state_var = tk.StringVar(value="불러오는 중")
        self.validation_var = tk.StringVar()
        self.brand_logo = load_header_logo(
            self,
            base_dir=self.base_dir,
            install_dir=self.install_dir,
            max_width=self._scaled(148),
            max_height=self._scaled(40),
        )

        self._configure_style()
        self._build_ui()
        self.load_from_file(confirm_discard=False)
        self._install_dirty_tracking()
        self.bind("<Control-s>", self._save_shortcut)
        self.bind("<Escape>", lambda _event: self._confirm_close())
        self.protocol("WM_DELETE_WINDOW", self._confirm_close)

    def _initial_printer_names(self) -> list[str]:
        return installed_printers()

    def _resolve_display_scale(self) -> float:
        try:
            scale = float(self.winfo_fpixels("1i")) / 96.0
        except (tk.TclError, TypeError, ValueError):
            return 1.0
        return max(1.0, min(2.0, scale))

    def _scaled(self, value: int) -> int:
        return max(1, round(value * self._display_scale))

    def _configure_style(self) -> None:
        style = configure_suite_style(self)
        style.configure("Ribbon.TFrame", background=COLORS.surface)
        style.configure("Overview.TFrame", background=COLORS.surface_subtle)
        style.configure("Brand.TLabel", font=TYPOGRAPHY.button_text, foreground=COLORS.surface,
                        background=COLORS.primary, padding=(9, 4))
        style.configure("HeaderField.TLabel", font=TYPOGRAPHY.button_text, foreground=COLORS.text_primary,
                        background=COLORS.surface)
        style.configure("Subtitle.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_secondary,
                        background=COLORS.surface)
        style.configure("OverviewTitle.TLabel", font=TYPOGRAPHY.button_text, foreground=COLORS.primary,
                        background=COLORS.surface_subtle)
        for name in ("OverviewBody", "Validation", "ValidationMuted"):
            style.configure(f"{name}.TLabel", font=TYPOGRAPHY.caption, foreground=COLORS.text_secondary,
                            background=COLORS.surface_subtle)
        style.configure("Menu.TMenubutton", font=TYPOGRAPHY.button_text, foreground=COLORS.text_primary,
                        background=COLORS.surface, padding=(10, 6))

    def _build_ui(self) -> None:
        header = ttk.Frame(self, style="Header.TFrame", padding=(16, 8))
        header.pack(fill="x")
        header.columnconfigure(1, weight=1)
        if self.brand_logo is not None:
            ttk.Label(header, image=self.brand_logo, style="HeaderLogo.TLabel").grid(
                row=0, column=0, rowspan=2, sticky="w", padx=(0, 18))
        else:
            ttk.Label(header, text="채움랩", style="Brand.TLabel").grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 18))
        self._settings_path_label = ttk.Label(header, text=self.config_path.name, style="HeaderField.TLabel")
        self._settings_path_label.grid(row=0, column=1, sticky="w")
        self._settings_status_label = ttk.Label(header, textvariable=self.document_state_var,
                                               style="Subtitle.TLabel")
        self._settings_status_label.grid(row=1, column=1, sticky="w")
        ttk.Label(header, text="프린터설정", style="HeaderTitle.TLabel").grid(row=0, column=2, rowspan=2, sticky="e")
        self._build_menu_surface()
        footer = ttk.Frame(self, style="StatusBar.TFrame", padding=(16, 6))
        footer.pack(side="bottom", fill="x")
        footer.columnconfigure(0, weight=1)
        self._footer_status_label = ttk.Label(
            footer, textvariable=self.status_var, style="FooterStatus.TLabel", wraplength=300,
        )
        self._footer_status_label.grid(row=0, column=0, sticky="w")
        self._footer_save_button = ttk.Button(
            footer, text="설정 저장", command=self.save_to_file, style="Primary.TButton",
        )
        self._footer_save_button.grid(row=0, column=1, sticky="e", padx=(12, 0))
        self._cancel_button = ttk.Button(
            footer, text="닫기", command=self._confirm_close, style="Secondary.TButton",
        )
        self._cancel_button.grid(row=0, column=2, sticky="e", padx=(12, 0))

        def resize_footer(_event: tk.Event) -> None:
            available = footer.winfo_width() - self._footer_save_button.winfo_reqwidth() - self._cancel_button.winfo_reqwidth() - 70
            wraplength = max(120, available)
            if int(self._footer_status_label.cget("wraplength")) != wraplength:
                self._footer_status_label.configure(wraplength=wraplength)

        footer.bind("<Configure>", resize_footer)

        container = tk.Frame(self, bg=COLORS.background)
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(0, weight=1)
        canvas = tk.Canvas(container, bg=COLORS.background, highlightthickness=0)
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        main = ttk.Frame(canvas, padding=(12, 10), style="Body.TFrame")
        main_window = canvas.create_window((0, 0), window=main, anchor="nw")
        self._settings_canvas = canvas
        self._settings_scrollbar = scrollbar
        self._settings_main = main
        self._settings_main_window = main_window
        main.bind("<Configure>", self._on_settings_content_configure)
        canvas.bind("<Configure>", self._on_settings_canvas_configure)
        canvas.bind_all("<MouseWheel>", lambda event: canvas.yview_scroll(int(-1 * (event.delta / 120)), "units"))
        main.columnconfigure(0, weight=1)
        overview_card = tk.Frame(
            main,
            bg=COLORS.surface_subtle,
            highlightbackground=COLORS.border,
            highlightthickness=1,
            bd=0,
        )
        overview_card.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        overview_card.columnconfigure(0, weight=1)
        overview = ttk.Frame(overview_card, style="Overview.TFrame")
        overview.grid(row=0, column=0, sticky="ew")
        self._settings_overview = overview

        flow_inner = ttk.Frame(overview, style="Overview.TFrame", padding=(12, 6))
        flow_inner.columnconfigure(0, weight=1)
        self._settings_flow_panel = flow_inner
        self._build_settings_flow(flow_inner)

        validation_inner = ttk.Frame(overview, style="Overview.TFrame", padding=(12, 6))
        validation_inner.columnconfigure(0, weight=1)
        self._settings_validation_panel = validation_inner
        self._build_validation_section(validation_inner, 0)
        self._layout_settings_overview(compact=False)

        self._settings_workbench = ttk.Frame(main, style="Body.TFrame")
        self._settings_workbench.grid(row=1, column=0, sticky="nsew")

        self._settings_primary_column = ttk.Frame(self._settings_workbench, style="Body.TFrame")
        self._settings_primary_column.columnconfigure(0, weight=1)
        self._build_printer_section(self._settings_primary_column, 0)
        self._build_connection_section(self._settings_primary_column, 1)

        self._settings_secondary_column = ttk.Frame(self._settings_workbench, style="Body.TFrame")
        self._settings_secondary_column.columnconfigure(0, weight=1)
        self._build_label_section(self._settings_secondary_column, 0)
        self._barcode_options = ttk.Frame(self._settings_secondary_column, style="Body.TFrame")
        self._barcode_options.columnconfigure(0, weight=1)
        self._barcode_toggle = ttk.Button(
            self._settings_secondary_column, text="자동 배치용 바코드 설정 펼치기",
            command=self._toggle_barcode_options, style="Secondary.TButton")
        self._barcode_toggle.grid(row=1, column=0, sticky="ew", pady=(4, 8))
        self._build_barcode_section(self._barcode_options, 0)

        self._layout_settings_workbench(compact=False)

    def _toggle_barcode_options(self) -> None:
        if self._barcode_options.winfo_manager():
            self._barcode_options.grid_remove()
            self._barcode_toggle.configure(text="자동 배치용 바코드 설정 펼치기")
        else:
            self._barcode_options.grid(row=2, column=0, sticky="ew")
            self._barcode_toggle.configure(text="자동 배치용 바코드 설정 접기")

    def _build_menu_surface(self) -> None:
        bar = ttk.Frame(self, style="Toolbar.TFrame", padding=(16, 0))
        bar.pack(fill="x")
        definitions = (
            ("파일", (("설정 다시 불러오기", self.load_from_file), ("닫기", self._confirm_close))),
            ("도움말", (("고객용 매뉴얼", self.open_manual),)),
        )
        self.suite_menus = {}
        for name, commands in definitions:
            button = ttk.Menubutton(bar, text=name, style="Menu.TMenubutton")
            menu = tk.Menu(button, tearoff=0)
            for label, command in commands:
                menu.add_command(label=label, command=command)
            button.configure(menu=menu)
            button.pack(side="left", padx=(0, 4))
            self.suite_menus[name] = menu

    def open_manual(self) -> None:
        names = ("채움랩_프린터설정_고객용_매뉴얼.pdf", "채움LAB_프린터설정_고객용_매뉴얼.pdf")
        candidates = [root / folder / name for root in (self.base_dir, self.install_dir)
                      for folder in (Path("고객용_매뉴얼"), Path("docs/고객용_매뉴얼"), Path(".")) for name in names]
        candidates.insert(0, self.install_dir / "docs" / "Next_고객_사용설명서.pdf")
        path = next((candidate for candidate in candidates if candidate.is_file()), None)
        if path is None:
            messagebox.showwarning("고객 매뉴얼", "프린터설정 고객 매뉴얼을 찾을 수 없습니다. 고객 배포 폴더 전체를 확인하세요.", parent=self)
            return
        try:
            os.startfile(path)
        except OSError as exc:
            messagebox.showerror("고객 매뉴얼 열기 실패", str(exc), parent=self)

    def _on_settings_content_configure(self, _event: tk.Event | None = None) -> None:
        bounds = self._settings_canvas.bbox("all")
        self._settings_canvas.configure(scrollregion=bounds)
        if bounds is not None and bounds[3] - bounds[1] > self._settings_canvas.winfo_height():
            self._settings_scrollbar.grid()
            return
        self._settings_scrollbar.grid_remove()
        self._settings_canvas.yview_moveto(0)

    def _on_settings_canvas_configure(self, event: tk.Event) -> None:
        viewport_width = max(1, int(event.width))
        self._settings_canvas.itemconfigure(self._settings_main_window, width=viewport_width)
        compact = viewport_width < 900
        self._layout_settings_overview(compact=compact)
        self._layout_settings_workbench(compact=compact)
        self.after_idle(self._on_settings_content_configure)

    def _layout_settings_overview(self, *, compact: bool) -> None:
        overview = self._settings_overview
        viewport_width = max(600, self._settings_canvas.winfo_width())
        panel_width = (viewport_width - 24) // (1 if compact else 2)
        summary_width = max(120, panel_width - self._settings_validation_heading.winfo_reqwidth()
                            - self._settings_validate_button.winfo_reqwidth() - 48)
        if int(self._settings_validation_summary.cget("wraplength")) != summary_width:
            self._settings_validation_summary.configure(wraplength=summary_width)
        for column in range(2):
            overview.columnconfigure(column, weight=0, minsize=0)
        if compact:
            overview.columnconfigure(0, weight=1)
            self._settings_flow_panel.grid(row=0, column=0, sticky="ew")
            self._settings_validation_panel.grid(row=1, column=0, sticky="ew")
            return
        overview.columnconfigure(0, weight=1, uniform="settings_overview")
        overview.columnconfigure(1, weight=1, uniform="settings_overview")
        self._settings_flow_panel.grid(row=0, column=0, sticky="nsew")
        self._settings_validation_panel.grid(row=0, column=1, sticky="nsew")

    def _layout_settings_workbench(self, *, compact: bool) -> None:
        workbench = self._settings_workbench
        workbench.columnconfigure(0, weight=1, minsize=0, uniform="settings_columns")
        workbench.columnconfigure(1, weight=1, minsize=0, uniform="settings_columns")
        workbench.rowconfigure(0, weight=1)
        workbench.rowconfigure(1, weight=0)
        if compact:
            self._settings_primary_column.grid(row=0, column=0, columnspan=2, sticky="nsew")
            self._settings_secondary_column.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(8, 0))
            return
        self._settings_primary_column.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        self._settings_secondary_column.grid(row=0, column=1, sticky="nsew", padx=(4, 0))

    def _build_settings_flow(self, parent: ttk.Frame) -> None:
        ttk.Label(
            parent,
            text="장비·연결 선택 → 용지·보정 설정 → 저장",
            style="OverviewTitle.TLabel",
            wraplength=430,
        ).grid(row=0, column=0, sticky="w")

    def _build_printer_section(self, parent: ttk.Frame, row: int, *, show_brand: bool = True) -> None:
        frame = self._section_card(parent, row, "1. 장비와 출력" if show_brand else "장비와 출력")
        frame.columnconfigure(1, weight=1)
        if show_brand:
            ttk.Label(frame, text="제조사").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=3)
            self.brand_box = ttk.Combobox(
                frame, textvariable=self.brand_var, values=list(BRAND_VALUES), state="readonly", width=18
            )
            self.brand_box.grid(row=0, column=1, sticky="ew", pady=3)
            self.brand_box.bind("<<ComboboxSelected>>", self._sync_media_handling_state)
        ttk.Label(frame, text="\uc778\uc1c4 \ubc29\uc2dd").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=3)
        method_frame = ttk.Frame(frame, style="Surface.TFrame")
        method_frame.grid(row=1, column=1, sticky="ew", pady=3)
        method_buttons = [ttk.Radiobutton(method_frame, text=label, value=label, variable=self.print_method_var)
                          for label in PRINT_METHOD_VALUES]
        self._wrap_radio_choices(method_frame, method_buttons)
        ttk.Label(frame, text="인쇄후작업").grid(row=2, column=0, sticky="w", padx=(0, 12), pady=3)
        handling_frame = ttk.Frame(frame, style="Surface.TFrame")
        handling_frame.grid(row=2, column=1, sticky="w", pady=3)
        self.media_handling_buttons: dict[str, ttk.Radiobutton] = {}
        for label, value in MEDIA_HANDLING_VALUES.items():
            button = ttk.Radiobutton(handling_frame, text=label, value=label, variable=self.media_handling_var)
            button.pack(side="left", padx=(0, 12))
            self.media_handling_buttons[value] = button
        ttk.Label(frame, text="\ucd9c\ub825 \uac15\ub3c4").grid(row=4, column=0, sticky="w", padx=(0, 12), pady=3)
        tuning_frame = ttk.Frame(frame, style="Surface.TFrame")
        tuning_frame.grid(row=4, column=1, sticky="ew", pady=3)
        for col in range(2):
            tuning_frame.columnconfigure(col, weight=1)
        for column, (label, variable, minimum, maximum) in enumerate(
            (
                ("속도", self.print_speed_var, 1, 20),
                ("농도", self.print_density_var, 0, 30),
            )
        ):
            control = ttk.Frame(tuning_frame, style="Surface.TFrame")
            control.grid(row=0, column=column, sticky="ew", padx=(0, 8) if column == 0 else 0)
            control.columnconfigure(1, weight=1)
            ttk.Label(control, text=label).grid(row=0, column=0, sticky="w", padx=(0, 5))
            self._number_stepper(control, variable, minimum, maximum).grid(row=0, column=1, sticky="ew")

    def _build_connection_section(self, parent: ttk.Frame, row: int, *, title: str = "2. 연결") -> None:
        frame = self._section_card(parent, row, title)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="\ubc29\uc2dd").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=3)
        mode_frame = ttk.Frame(frame, style="Surface.TFrame")
        mode_frame.grid(row=0, column=1, sticky="ew", pady=3)
        mode_buttons = [ttk.Radiobutton(mode_frame, text=label, value=label, variable=self.mode_var,
                                       command=self._sync_connection_state) for label in MODE_VALUES]
        self._wrap_radio_choices(mode_frame, mode_buttons)

        network_row = ttk.Frame(frame, style="Surface.TFrame")
        network_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 2))
        network_row.columnconfigure(0, weight=3)
        network_row.columnconfigure(1, weight=1)
        self.ip_label = ttk.Label(network_row, text="\ud504\ub9b0\ud130 IP")
        self.ip_label.grid(row=0, column=0, sticky="w", pady=(0, 2))
        self.ip_entry = ttk.Entry(network_row, textvariable=self.ip_var, width=15)
        self.ip_entry.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self.port_label = ttk.Label(network_row, text="\ud3ec\ud2b8")
        self.port_label.grid(row=0, column=1, sticky="w", pady=(0, 2))
        self.port_entry = ttk.Entry(network_row, textvariable=self.port_var, width=6)
        self.port_entry.grid(row=1, column=1, sticky="ew")

        printer_group = ttk.Frame(frame, style="Surface.TFrame")
        printer_group.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        printer_group.columnconfigure(0, weight=1)
        self.printer_label = ttk.Label(printer_group, text="Windows \ud504\ub9b0\ud130 \uc774\ub984")
        self.printer_label.grid(row=0, column=0, sticky="w", pady=(0, 2))
        printer_row = ttk.Frame(printer_group, style="Surface.TFrame")
        printer_row.grid(row=1, column=0, sticky="ew")
        printer_row.columnconfigure(0, weight=1)
        self.printer_box = ttk.Combobox(
            printer_row, textvariable=self.printer_name_var, values=self.printer_names, width=14
        )
        self.printer_box.grid(row=0, column=0, sticky="ew")
        self.refresh_button = ttk.Button(printer_row, text="목록 새로고침", command=self.refresh_printers, style="Secondary.TButton")
        self.refresh_button.grid(row=0, column=1, padx=(8, 0))
        self._connection_check_button = ttk.Button(
            frame, text="연결 확인", command=self.check_connection, style="Secondary.TButton",
        )
        self._connection_check_button.grid(row=3, column=0, columnspan=2, sticky="w", pady=(9, 0))

    def _build_label_section(self, parent: ttk.Frame, row: int, *, show_dpi: bool = True) -> None:
        frame = self._section_card(parent, row, "3. 용지" if show_dpi else "용지와 보정")
        for col in range(4):
            frame.columnconfigure(col, weight=1)
        entries = [
            ("\uac00\ub85c(mm)", self.width_var),
            ("\uc138\ub85c(mm)", self.height_var),
            ("갭/마크 크기(mm)", self.gap_var),
            ("DPI", self.dpi_var),
        ]
        for idx, (label, var) in enumerate(entries if show_dpi else entries[:-1]):
            ttk.Label(frame, text=label).grid(row=0, column=idx, sticky="w", padx=(0 if idx == 0 else 8, 2), pady=(0, 2))
            widget = (
                ttk.Combobox(frame, textvariable=var, values=["203", "300", "600"], width=6)
                if label == "DPI"
                else ttk.Spinbox(frame, textvariable=var, from_=0.1 if idx < 2 else 0, to=300, increment=0.1, width=6)
            )
            widget.grid(row=1, column=idx, sticky="ew", padx=(0 if idx == 0 else 8, 2))
        ttk.Label(frame, text="용지 유형").grid(row=2, column=0, sticky="w", pady=(8, 2))
        self._media_type_box = ttk.Combobox(
            frame,
            textvariable=self.media_type_var,
            values=list(MEDIA_TYPE_VALUES),
            state="readonly",
            width=16,
        )
        self._media_type_box.grid(row=3, column=0, columnspan=4, sticky="ew")

        sensor_frame = ttk.Frame(frame, style="Surface.TFrame")
        sensor_frame.columnconfigure(1, weight=1)
        sensor_frame.grid(row=9, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        sensor_label = ttk.Label(sensor_frame, text="감지 기준 → 절취선(mm)")
        sensor_label.grid(row=0, column=0, sticky="w", padx=(0, 8))
        sensor_widget = ttk.Combobox(
            sensor_frame,
            textvariable=self.gap_offset_var,
            values=["현재 프린터 설정 사용", "0"],
            width=18,
        )
        sensor_widget.grid(row=0, column=1, sticky="ew")
        self._primary_sensor_hint = ttk.Label(
            sensor_frame,
            text="",
            wraplength=420,
            style="Hint.TLabel",
        )
        self._primary_sensor_hint.grid(row=1, column=0, columnspan=2, sticky="w", pady=(3, 0))
        self._sensor_offset_frame = sensor_frame

        ttk.Label(frame, text="인쇄 방향").grid(row=5, column=0, columnspan=4, sticky="w", pady=(8, 2))
        orientation_frame = ttk.Frame(frame, style="Surface.TFrame")
        orientation_frame.grid(row=6, column=0, columnspan=4, sticky="ew")
        self._wrap_radio_choices(orientation_frame, [
            ttk.Radiobutton(orientation_frame, text=label, value=label, variable=self.print_orientation_var)
            for label in PRINT_ORIENTATION_VALUES
        ])
        for column, (label, variable) in enumerate((("좌우 보정(mm) +오른쪽", self.offset_x_var), ("상하 보정(mm) +아래쪽", self.offset_y_var))):
            ttk.Label(frame, text=label).grid(row=7, column=column * 2, columnspan=2, sticky="w", pady=(8, 2))
            ttk.Spinbox(frame, textvariable=variable, from_=-300, to=300, increment=0.1, width=10).grid(row=8, column=column * 2, columnspan=2, sticky="ew", padx=(0, 8))
        advanced = ttk.Frame(frame, style="Surface.TFrame")
        advanced.columnconfigure(1, weight=1)
        self._advanced_offset_container = advanced
        advanced.grid(row=10, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        feed_label = ttk.Label(advanced, text="출력 후 정지 보정(mm)")
        feed_label.grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        feed_widget = ttk.Combobox(
            advanced,
            textvariable=self.feed_offset_var,
            values=["현재 프린터 설정 사용", "0"],
            width=22,
        )
        feed_widget.grid(row=0, column=1, sticky="ew")
        self._advanced_offset_widgets = [sensor_widget, feed_widget]
        self._advanced_offset_labels = [sensor_label, feed_label]
        self._advanced_offset_hint = ttk.Label(advanced, text="", wraplength=340)
        self._advanced_offset_hint.grid(row=1, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Button(frame, text="방향·위치 미리보기", command=self._show_media_preview, style="Secondary.TButton").grid(row=11, column=0, columnspan=4, sticky="w", pady=(8, 2))

    def _show_media_preview(self) -> None:
        """Preview a reference marker through the same physical-page transform as printing."""
        from PIL import Image, ImageDraw, ImageTk
        from .media_geometry import logical_size, transform_page
        try:
            settings = self._collect_settings()
            report = validate_settings(settings)
            if report.errors:
                raise ValueError("\n".join(report.errors))
            scale = min(360 / settings.width_mm, 280 / settings.height_mm)
            physical = (max(1, round(settings.width_mm * scale)), max(1, round(settings.height_mm * scale)))
            logical = logical_size(*physical, settings.print_orientation)
            sample = Image.new("RGB", logical, "white")
            draw = ImageDraw.Draw(sample)
            cx, cy = logical[0] // 2, logical[1] // 2
            arm = max(2, min(logical) // 6)
            draw.line((cx, cy + arm, cx, cy - arm), fill=COLORS.primary, width=3)
            draw.polygon([(cx, cy - arm), (cx - arm // 2, cy), (cx + arm // 2, cy)], fill=COLORS.primary)
            draw.text((cx + 5, cy), "TOP", fill=COLORS.primary)
            rendered = transform_page(sample, physical, settings.print_orientation, settings.offset_x_mm * scale, settings.offset_y_mm * scale)
        except (ValueError, ConfigError) as exc:
            messagebox.showwarning("미리보기 확인", str(exc), parent=self)
            return
        window = tk.Toplevel(self)
        window.title("방향·위치 미리보기")
        window.transient(self)
        picture = ImageTk.PhotoImage(rendered, master=window)
        label = ttk.Label(window, image=picture, relief="solid")
        label.image = picture
        label.pack(padx=20, pady=15)
        ttk.Label(window, text=f"용지 {settings.width_mm:g} × {settings.height_mm:g} mm · {PRINT_ORIENTATION_LABELS[settings.print_orientation]}\n방향 확인용 예시입니다. 실제 도안은 라벨 디자이너에서 확인하세요.", justify="center").pack(padx=12, pady=6)
        ttk.Button(window, text="닫기", command=window.destroy).pack(pady=12)
        window.bind("<Escape>", lambda _event: window.destroy())

    def _build_barcode_section(self, parent: ttk.Frame, row: int) -> None:
        frame = self._section_card(parent, row, "4. 자동 기본 배치용 바코드")
        for col in range(3):
            frame.columnconfigure(col, weight=1)

        self._labeled_widget(
            frame,
            0,
            0,
            "\uc885\ub958",
            ttk.Combobox(
                frame,
                textvariable=self.barcode_type_var,
                values=list(BARCODE_TYPE_VALUES),
                state="readonly",
                width=14,
            ),
        )
        ttk.Checkbutton(
            frame,
            text="자동 가운데 배치",
            variable=self.barcode_auto_layout_var,
            command=self._sync_barcode_layout_state,
        ).grid(row=1, column=1, columnspan=2, sticky="w", padx=(8, 2), pady=(0, 4))
        ttk.Label(
            frame,
            text="사용자 도안의 바코드는 디자이너 개체 옵션을 사용합니다. 아래 기본값은 자동 기본 배치에 적용됩니다. 자동 가운데 배치에서는 X/Y를 사용하지 않습니다.",
            style="Status.TLabel",
            wraplength=300,
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 2))
        self.barcode_x_entry = ttk.Entry(frame, textvariable=self.barcode_x_var, width=7)
        self.barcode_y_entry = ttk.Entry(frame, textvariable=self.barcode_y_var, width=7)
        self._labeled_widget(frame, 3, 1, "X (도트)", self.barcode_x_entry)
        self._labeled_widget(frame, 3, 2, "Y (도트)", self.barcode_y_entry)
        coordinates = tk.StringVar()
        def coordinate_help(*_args: object) -> None:
            try:
                dpi = int(self.dpi_var.get())
                if dpi <= 0:
                    raise ValueError('DPI')
                x, y = int(self.barcode_x_var.get()), int(self.barcode_y_var.get())
                coordinates.set(f'라벨 왼쪽 위 기준 · {dpi} DPI · X {x*25.4/dpi:.2f}mm / Y {y*25.4/dpi:.2f}mm')
            except (ValueError, tk.TclError):
                coordinates.set('좌표는 도트입니다. DPI와 X/Y를 입력하면 mm로도 표시합니다.')
        for variable in (self.dpi_var, self.barcode_x_var, self.barcode_y_var):
            variable.trace_add('write', coordinate_help)
        coordinate_help()
        ttk.Label(frame, textvariable=coordinates, style='Status.TLabel', wraplength=300).grid(row=5,column=0,columnspan=3,sticky='w',pady=4)
        ttk.Button(frame, text="바코드 상세 옵션", command=self._edit_barcode_options).grid(row=6, column=0, columnspan=3, sticky="ew", pady=(8, 2))

    def _edit_barcode_options(self) -> None:
        from .barcode_options_dialog import edit_barcode_options
        code_type = BARCODE_TYPE_VALUES.get(self.barcode_type_var.get(), "code128")
        options = self.encoder_options if code_type == self._encoder_options_type else {}
        def applied(value: dict[str, object]) -> None:
            self.encoder_options = dict(value)
            self._encoder_options_type = code_type
            self._set_settings_dirty(True)
            self._update_validation_summary()
        try:
            dpi = int(self.dpi_var.get())
        except ValueError:
            dpi = 203
        edit_barcode_options(self, code_type, options, applied, dpi=dpi)

    def _build_validation_section(self, parent: ttk.Frame, row: int) -> None:
        frame = ttk.Frame(parent, style="Overview.TFrame")
        frame.grid(row=row, column=0, sticky="ew")
        frame.columnconfigure(1, weight=1)
        heading = ttk.Frame(frame, style="Overview.TFrame")
        self._settings_validation_heading = heading
        heading.grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Label(heading, text="저장 전 점검", style="OverviewTitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(heading, text="설정 점검 결과", style="OverviewBody.TLabel").grid(row=1, column=0, sticky="w")
        self._settings_validation_summary = ttk.Label(
            frame,
            textvariable=self.validation_var,
            style="Validation.TLabel",
            wraplength=340,
        )
        self._settings_validation_summary.grid(row=0, column=1, sticky="ew")
        self._settings_validate_button = ttk.Button(
            frame, text="설정 점검", command=self.validate_current_settings, style="Secondary.TButton",
        )
        self._settings_validate_button.grid(row=0, column=2, sticky="e", padx=(8, 0))

    def _wrap_radio_choices(self, parent: ttk.Frame, buttons: list[ttk.Radiobutton]) -> None:
        previous: list[tuple[int, int]] = []

        def layout(event: tk.Event | None = None) -> None:
            nonlocal previous
            available = max(1, event.width if event is not None else parent.winfo_width())
            positions = []
            row = column = used = 0
            for button in buttons:
                requested = button.winfo_reqwidth() + 10
                if column and used + requested > available:
                    row += 1
                    column = used = 0
                positions.append((row, column))
                used += requested
                column += 1
            if positions == previous:
                return
            previous = positions
            for button, (row, column) in zip(buttons, positions):
                button.grid(row=row, column=column, sticky="w", padx=(0, 10), pady=2)

        parent.bind("<Configure>", layout)
        for column, button in enumerate(buttons):
            button.grid(row=0, column=column, sticky="w", padx=(0, 10), pady=2)
        self.after_idle(layout)

    def _labeled_widget(self, parent: ttk.Frame, row: int, column: int, text: str, widget: tk.Widget) -> None:
        ttk.Label(parent, text=text).grid(row=row, column=column, sticky="w", padx=(0 if column == 0 else 8, 2), pady=(0, 2))
        widget.grid(row=row + 1, column=column, sticky="ew", padx=(0 if column == 0 else 8, 2), pady=(0, 4))

    def _number_stepper(self, parent: ttk.Frame, variable: tk.StringVar, minimum: int, maximum: int) -> tk.Widget:
        if hasattr(ttk, "Spinbox"):
            return ttk.Spinbox(
                parent,
                from_=minimum,
                to=maximum,
                increment=1,
                textvariable=variable,
                width=5,
            )
        return tk.Spinbox(
            parent,
            from_=minimum,
            to=maximum,
            increment=1,
            textvariable=variable,
            width=5,
            bg=COLORS.surface,
            fg=COLORS.text_primary,
            relief="solid",
            bd=1,
        )

    def _section_card(self, parent: ttk.Frame, row: int, title: str) -> ttk.Frame:
        card = tk.Frame(parent, bg=COLORS.surface, highlightbackground=COLORS.border, highlightthickness=1, bd=0)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        card.columnconfigure(0, weight=1)
        title_bar = tk.Frame(card, bg=COLORS.primary, height=30)
        title_bar.grid(row=0, column=0, sticky="ew")
        title_bar.columnconfigure(0, weight=1)
        tk.Label(
            title_bar,
            text=title,
            bg=COLORS.primary,
            fg=COLORS.surface,
            font=TYPOGRAPHY.section_title,
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=12, pady=4)
        inner = ttk.Frame(card, style="Surface.TFrame", padding=(12, 6, 12, 7))
        inner.grid(row=1, column=0, sticky="ew")
        inner.columnconfigure(0, weight=0)
        return inner

    def load_from_file(self, *, confirm_discard: bool = True) -> None:
        if confirm_discard and self._settings_dirty:
            should_reload = messagebox.askyesno(
                "현재 설정 다시 불러오기",
                "저장하지 않은 변경사항이 있습니다. 현재 파일의 설정으로 되돌릴까요?",
                parent=self,
            )
            if not should_reload:
                return
        try:
            settings = self._read_settings()
        except Exception as exc:
            messagebox.showerror("설정 읽기 실패", str(exc), parent=self)
            return
        self._populate_settings(settings)
        self._set_settings_dirty(False)
        self.status_var.set("현재 설정을 불러왔습니다.")
        self._update_validation_summary()

    def _read_settings(self) -> PrinterSettings:
        return load_settings(self.config_path)

    def _populate_settings(self, settings: PrinterSettings) -> None:
        self._suspend_dirty_tracking = True
        self._offset_context = None
        self._offset_drafts = {}
        self.brand_var.set(BRAND_LABELS[settings.brand])
        self._saved_model = settings.model
        self.mode_var.set(MODE_LABELS[settings.mode])
        self.print_method_var.set(PRINT_METHOD_LABELS[settings.print_method])
        self.print_orientation_var.set(PRINT_ORIENTATION_LABELS[settings.print_orientation])
        self.media_handling_var.set(MEDIA_HANDLING_LABELS[settings.media_handling])
        self.ip_var.set(settings.ip)
        self.port_var.set(str(settings.port))
        self.printer_name_var.set("" if settings.windows_printer_name == "auto" else settings.windows_printer_name)
        self.width_var.set(str(settings.width_mm))
        self.height_var.set(str(settings.height_mm))
        self.dpi_var.set(str(settings.dpi))
        self.gap_var.set(_format_float(settings.gap_mm))
        self.offset_x_var.set(_format_float(settings.offset_x_mm))
        self.offset_y_var.set(_format_float(settings.offset_y_mm))
        self.gap_offset_var.set(("별도 보정 없음" if settings.brand == "bixolon" else "현재 프린터 설정 사용") if settings.gap_offset_mm is None else _format_float(settings.gap_offset_mm))
        self.feed_offset_var.set("현재 프린터 설정 사용" if settings.feed_offset_mm is None else _format_float(settings.feed_offset_mm))
        self.media_type_var.set(MEDIA_TYPE_LABELS[settings.media_type])
        self.print_speed_var.set(str(settings.print_speed))
        self.print_density_var.set(str(settings.print_density))
        self.encoder_options = dict(settings.encoder_options)
        self._encoder_options_type = settings.barcode_type
        self.barcode_type_var.set(BARCODE_TYPE_LABELS[settings.barcode_type])
        self.barcode_auto_layout_var.set(settings.barcode_auto_layout)
        self.barcode_x_var.set(str(settings.barcode_x))
        self.barcode_y_var.set(str(settings.barcode_y))
        self.barcode_rotation_var.set(str(settings.barcode_rotation))
        self.one_d_height_var.set(str(settings.one_d_height))
        self.one_d_narrow_var.set(str(settings.one_d_narrow))
        self.one_d_wide_var.set(str(settings.one_d_wide))
        self.one_d_human_readable_var.set(settings.one_d_human_readable)
        self.qr_model_var.set(str(settings.qr_model))
        self.qr_ecc_var.set(settings.qr_ecc)
        self.qr_cell_size_var.set(str(settings.qr_cell_size))
        self.datamatrix_cell_size_var.set(str(settings.datamatrix_cell_size))
        self.pdf417_rows_var.set(str(settings.pdf417_rows))
        self.pdf417_columns_var.set(str(settings.pdf417_columns))
        self.pdf417_security_var.set(str(settings.pdf417_security_level))
        self.pdf417_module_width_var.set(str(settings.pdf417_module_width))
        self.pdf417_module_height_var.set(str(settings.pdf417_module_height))
        self._sync_media_handling_state()
        self._sync_connection_state()
        self._sync_barcode_layout_state()
        self._suspend_dirty_tracking = False
        self._sync_advanced_media_state()

    def _save_shortcut(self, _event: tk.Event | None = None) -> str:
        self.save_to_file()
        return "break"

    def save_to_file(self) -> bool:
        try:
            settings = self._collect_settings()
            save_settings(self.config_path, settings)
        except Exception as exc:
            self.validation_var.set(f"저장 전 점검 필요: {exc}")
            messagebox.showwarning("설정 확인", str(exc), parent=self)
            return False
        self._update_validation_summary(settings)
        self._set_settings_dirty(False)
        self.status_var.set("설정 파일을 저장했습니다. 이 폴더의 프로그램에서 다음 인쇄부터 적용됩니다.")
        return True

    def _install_dirty_tracking(self) -> None:
        for variable in self._settings_variables():
            variable.trace_add("write", self._mark_settings_dirty)

    def _settings_variables(self) -> tuple[tk.Variable, ...]:
        return (
            self.brand_var,
            self.mode_var,
            self.print_method_var,
            self.print_orientation_var,
            self.media_handling_var,
            self.print_speed_var,
            self.print_density_var,
            self.ip_var,
            self.port_var,
            self.printer_name_var,
            self.width_var,
            self.height_var,
            self.dpi_var,
            self.gap_var,
            self.offset_x_var,
            self.offset_y_var,
            self.gap_offset_var,
            self.feed_offset_var,
            self.media_type_var,
            self.barcode_type_var,
            self.barcode_auto_layout_var,
            self.barcode_x_var,
            self.barcode_y_var,
            self.barcode_rotation_var,
            self.one_d_height_var,
            self.one_d_narrow_var,
            self.one_d_wide_var,
            self.one_d_human_readable_var,
            self.qr_model_var,
            self.qr_ecc_var,
            self.qr_cell_size_var,
            self.datamatrix_cell_size_var,
            self.pdf417_rows_var,
            self.pdf417_columns_var,
            self.pdf417_security_var,
            self.pdf417_module_width_var,
            self.pdf417_module_height_var,
        )

    def _mark_settings_dirty(self, *_args: object) -> None:
        if self._suspend_dirty_tracking:
            return
        self._set_settings_dirty(True)
        self.status_var.set("변경사항 있음 · 저장 필요")
        self._sync_advanced_media_state()

    def _sync_advanced_media_state(self) -> None:
        widgets = getattr(self, "_advanced_offset_widgets", ())
        if not widgets:
            return
        if self._suspend_dirty_tracking:
            return
        brand = BRAND_VALUES.get(self.brand_var.get())
        media = MEDIA_TYPE_VALUES.get(self.media_type_var.get())
        context = (brand, media)
        previous = getattr(self, "_offset_context", None)
        drafts = getattr(self, "_offset_drafts", {})
        if previous is not None and previous != context:
            drafts[previous] = (self.gap_offset_var.get(), self.feed_offset_var.get())
            self._offset_context = context
            self._offset_drafts = drafts
            default_gap = "0" if brand == "tsc" else ("별도 보정 없음" if brand == "bixolon" else "현재 프린터 설정 사용")
            gap, feed = drafts.get(context, (default_gap, "현재 프린터 설정 사용"))
            self._suspend_dirty_tracking = True
            try:
                self.gap_offset_var.set(gap)
                self.feed_offset_var.set(feed)
            finally:
                self._suspend_dirty_tracking = False
        self._offset_context = context
        has_media_distance = (
            brand == "bixolon" and media in {"gap", "black_mark"}
        ) or (
            brand == "tsc" and media in {"gap", "black_mark"}
        )
        supported_feed = brand in {"tsc", "bixolon", "zebra"}
        if has_media_distance:
            self._sensor_offset_frame.grid()
        else:
            self._sensor_offset_frame.grid_remove()
        widgets[0].configure(state="normal" if has_media_distance else "disabled")
        for widget in (widgets[1], self._advanced_offset_labels[1]):
            widget.grid() if supported_feed else widget.grid_remove()
        widgets[1].configure(state="normal" if supported_feed else "disabled")
        self._advanced_offset_labels[1].configure(
            text={
                "bixolon": "절단·배출 위치 보정(mm)",
                "tsc": "출력 후 위치·복귀 보정(mm)",
                "zebra": "절취 위치 보정(mm)",
            }.get(brand, "출력 후 정지 보정(mm)")
        )
        try:
            dpi = int(self.dpi_var.get())
            if dpi not in {203, 300, 600}: raise ValueError
        except ValueError:
            dpi = 203
        from .printer_offsets import bixolon_offset_limit
        limit = bixolon_offset_limit(dpi)
        if brand == "bixolon":
            sensor_caption = "용지 감지 보정(mm)"
            sensor_hint = f"허용 범위 -{limit:g}~{limit:g}mm. ‘별도 보정 없음’은 용지의 기본 감지 기준을 사용합니다."
        elif brand == "tsc":
            sensor_caption = "감지 후 추가 배출(mm)"
            sensor_hint = (
                "GAP/BLINE은 감지 방식과 추가 배출을 함께 설정합니다. 숫자를 입력하면 선택한 방식이 적용되고, "
                "0은 추가 배출 없이 설정합니다. ‘현재 프린터 설정 사용’은 이 명령 전체를 생략합니다. "
                "출력 후 위치는 아래 절단·배출 위치 보정에서 조정합니다."
            )
        else:
            sensor_caption = "감지 기준 → 절취선 거리(mm)"
            sensor_hint = "이 제조사에서 같은 용지 거리 명령을 확인하지 못해 입력을 숨겼습니다."
        self._advanced_offset_labels[0].configure(text=sensor_caption)
        self._primary_sensor_hint.configure(text=sensor_hint)
        for widget in widgets:
            widget.configure(values=["현재 프린터 설정 사용", "0", "-1", "1"])
        if brand == "bixolon":
            widgets[0].configure(values=["별도 보정 없음", "0", "-1", "1"])
        hints = {
            "bixolon": f"허용 범위 -{limit:g}~{limit:g}mm ({dpi} DPI). 절단·배출 위치를 미세 조정합니다. 커터 사용 여부는 ‘인쇄 후 작업’에서 선택하세요.",
            "tsc": "TSC TSPL · GAP/BLINE 추가 이송은 용지 길이 이내입니다. OFFSET은 ±25.4mm이며 다음 인쇄 전 복귀에 사용됩니다. 두 항목에 같은 거리값을 중복 입력하지 마세요.",
            "zebra": f"Zebra ZPL · 배출 보정 ±120단계(±{120*25.4/dpi*(2 if dpi == 600 else 1):.2f}mm). 600 DPI는 1단계 2도트입니다. 센서 위치는 장비에서 설정합니다.",
            "sewoo": "세우테크는 모델별 보정 명령 확인이 필요합니다. 센서·배출 위치는 장비에서 설정하세요. 좌우·상하 내용 보정은 위에서 조정합니다.",
        }
        self._advanced_offset_hint.configure(text=hints.get(brand, "제조사를 선택하세요.") + "\n0: 기본 위치 / 저장 후 다음 인쇄부터 적용됩니다.")

    def _set_settings_dirty(self, dirty: bool) -> None:
        self._settings_dirty = dirty
        self.title(f"{self._base_title}{' *' if dirty else ''}")
        self.document_state_var.set("변경사항 있음 · 저장 필요" if dirty else "저장됨")

    def _confirm_close(self) -> None:
        if self._settings_dirty:
            choice = messagebox.askyesnocancel(
                "저장하지 않은 변경사항",
                "변경한 프린터 설정을 저장하고 닫을까요?\n\n"
                "예: 저장 후 닫기\n아니요: 저장하지 않고 닫기\n취소: 계속 편집",
                parent=self,
            )
            if choice is None:
                return
            if choice and not self.save_to_file():
                return
        self.destroy()

    def refresh_printers(self) -> None:
        self.printer_names = installed_printers()
        self.printer_box.configure(values=self.printer_names)
        self.status_var.set(f"프린터 목록 새로고침 · {len(self.printer_names)}개 발견")

    def check_connection(self) -> None:
        try:
            settings = self._collect_settings()
        except Exception as exc:
            self.validation_var.set(f"연결 확인 전 설정 수정 필요: {exc}")
            messagebox.showwarning("설정 확인", str(exc))
            return
        if settings.mode == "network":
            try:
                check_network(settings.ip, settings.port)
            except PrinterError as exc:
                messagebox.showerror("\uc5f0\uacb0 \uc2e4\ud328", f"{settings.ip}:{settings.port} \uc5f0\uacb0\uc5d0 \uc2e4\ud328\ud588\uc2b5\ub2c8\ub2e4.\n{exc}")
                return
            self.status_var.set(f"LAN 연결 성공 · {settings.ip}:{settings.port}")
            return
        printers = installed_printers()
        if settings.windows_printer_name in printers:
            self.status_var.set(f"Windows 프린터 확인 · {settings.windows_printer_name}")
        else:
            messagebox.showwarning("\ud504\ub9b0\ud130 \ud655\uc778 \ud544\uc694", "\uc785\ub825\ud55c \ud504\ub9b0\ud130 \uc774\ub984\uc774 Windows \ud504\ub9b0\ud130 \ubaa9\ub85d\uc5d0\uc11c \ubcf4\uc774\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4.")

    def validate_current_settings(self) -> None:
        try:
            settings = self._collect_settings()
        except Exception as exc:
            self.validation_var.set(f"수정 필요: {exc}")
            messagebox.showwarning("설정 확인", str(exc))
            return
        self._update_validation_summary(settings)
        self.status_var.set("설정 점검을 완료했습니다.")

    def _update_validation_summary(self, settings: PrinterSettings | None = None) -> None:
        if settings is None:
            try:
                settings = self._collect_settings()
            except Exception as exc:
                self.validation_var.set(f"수정 필요: {exc}")
                return
        report = validate_settings(settings)
        if report.errors:
            self.validation_var.set("수정 필요: " + " / ".join(report.errors))
            return
        if report.warnings:
            self.validation_var.set("저장 가능, 확인 필요: " + " / ".join(report.warnings))
            return
        self.validation_var.set("저장 가능: 필수 설정이 정상입니다.")

    @staticmethod
    def _advanced_offset(value: str, label: str) -> float | None:
        if value.strip() in {"", "auto", "현재 프린터 설정 사용", "별도 보정 없음"}:
            return None
        return _parse_float_field(value, label)

    def _collect_settings(self) -> PrinterSettings:
        settings = PrinterSettings(
            brand=BRAND_VALUES.get(self.brand_var.get(), ""),
            model=self._saved_model,
            mode=MODE_VALUES.get(self.mode_var.get(), ""),
            print_method=PRINT_METHOD_VALUES.get(self.print_method_var.get(), ""),
            print_orientation=PRINT_ORIENTATION_VALUES.get(self.print_orientation_var.get(), ""),
            media_handling=MEDIA_HANDLING_VALUES.get(self.media_handling_var.get(), ""),
            ip=self.ip_var.get().strip(),
            port=_parse_int_field(self.port_var.get(), "포트", default=9100),
            windows_printer_name=self.printer_name_var.get().strip(),
            width_mm=_parse_float_field(self.width_var.get(), "용지 가로(mm)"),
            height_mm=_parse_float_field(self.height_var.get(), "용지 세로(mm)"),
            dpi=_parse_int_field(self.dpi_var.get(), "DPI"),
            gap_mm=_parse_float_field(self.gap_var.get(), "간격(mm)", default=0),
            offset_x_mm=_parse_float_field(self.offset_x_var.get(), "좌우 보정", default=0),
            offset_y_mm=_parse_float_field(self.offset_y_var.get(), "상하 보정", default=0),
            gap_offset_mm=self._advanced_offset(self.gap_offset_var.get(), "간격 오프셋"),
            feed_offset_mm=self._advanced_offset(self.feed_offset_var.get(), "용지 공급 오프셋"),
            bixolon_extended_stop=False,
            media_type=MEDIA_TYPE_VALUES.get(self.media_type_var.get(), ""),
            print_speed=_parse_int_field(self.print_speed_var.get(), "인쇄속도"),
            print_density=_parse_int_field(self.print_density_var.get(), "농도"),
            barcode_type=BARCODE_TYPE_VALUES.get(self.barcode_type_var.get(), ""),
            barcode_auto_layout=bool(self.barcode_auto_layout_var.get()),
            barcode_x=_parse_int_field(self.barcode_x_var.get(), "바코드 X", default=0),
            barcode_y=_parse_int_field(self.barcode_y_var.get(), "바코드 Y", default=0),
            barcode_rotation=0,
            one_d_height=80,
            one_d_narrow=2,
            one_d_wide=6 if BRAND_VALUES.get(self.brand_var.get(), "") == "bixolon" else 2,
            one_d_human_readable=True,
            qr_model=2,
            qr_ecc="M",
            qr_cell_size=4,
            datamatrix_cell_size=4,
            pdf417_rows=30,
            pdf417_columns=5,
            pdf417_security_level=2,
            pdf417_module_width=3,
            pdf417_module_height=10,
            encoder_options=dict(self.encoder_options) if BARCODE_TYPE_VALUES.get(self.barcode_type_var.get()) == self._encoder_options_type else {},
        )
        self._validate_collected_settings(settings)
        return settings

    def _validate_collected_settings(self, settings: PrinterSettings) -> None:
        _validate_settings(settings)

    def _sync_connection_state(self) -> None:
        mode = MODE_VALUES.get(self.mode_var.get(), "network")
        network_state = "normal" if mode == "network" else "disabled"
        usb_state = "normal" if mode == "windows_raw" else "disabled"
        for widget in (self.ip_entry, self.port_entry):
            widget.configure(state=network_state)
        self.printer_box.configure(state=usb_state)
        for label in (self.ip_label, self.port_label):
            label.configure(state=network_state)
        self.printer_label.configure(state=usb_state)

    def _sync_media_handling_state(self, _event: object | None = None) -> None:
        brand = BRAND_VALUES.get(self.brand_var.get(), "")
        supported = supported_media_handling_for_brand(brand)
        current = MEDIA_HANDLING_VALUES.get(self.media_handling_var.get(), "")
        if current not in supported:
            self.media_handling_var.set(MEDIA_HANDLING_LABELS["tear_off"])
        for value, button in self.media_handling_buttons.items():
            if value in supported and value != "printer_default":
                button.configure(state="normal")
                button.pack(side="left", padx=(0, 12))
            else:
                button.pack_forget()

    def _sync_barcode_layout_state(self) -> None:
        state = "disabled" if self.barcode_auto_layout_var.get() else "normal"
        for widget in (self.barcode_x_entry, self.barcode_y_entry):
            widget.configure(state=state)


class SettingsApp(SettingsWindow, tk.Tk):
    def __init__(self, config_path: Path) -> None:
        super().__init__()
        self._initialize_settings(config_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Edit label printer settings.")
    parser.add_argument("--config", default=None, help="Path to config.ini")
    parser.add_argument("--base-dir", default=None, help="Folder containing config.ini")
    parser.add_argument("--show-config-path", action="store_true", help="Print the config path and exit")
    parser.add_argument("--smoke-test", action="store_true", help="Load settings and exit without showing the UI")
    parser.add_argument("--ui-smoke-test", action="store_true", help="Create the Tk UI once and exit")
    args = parser.parse_args(argv)

    if args.config:
        config_path = Path(args.config)
    elif args.base_dir:
        config_path = Path(args.base_dir).resolve() / "config.ini"
    else:
        config_path = config_path_for_app()
    if args.show_config_path:
        print(config_path)
        return 0
    if args.smoke_test:
        load_settings(config_path)
        return 0
    if args.ui_smoke_test:
        app = SettingsApp(config_path)
        app.update_idletasks()
        app.destroy()
        return 0

    app = SettingsApp(config_path)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
