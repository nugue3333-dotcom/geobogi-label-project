from __future__ import annotations

import argparse
import copy
import hashlib
import io
from contextvars import ContextVar
import math
import os
import re
import shutil
from configparser import ConfigParser, Error as ConfigParserError
import json
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import winreg
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from time import monotonic
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from uuid import uuid4

import qrcode
import zxingcpp
from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageTk

from . import __version__ as APP_VERSION
from .brand_assets import apply_window_icon, load_header_logo
from .designer_clipboard import encode_objects, decode_objects, clone_objects
from .barcode_layout import render_barcode_first, symbol_geometry, measure_barcode_first
from .designer_print_dispatch import PrintSendResult, send_prepared_jobs
from .label_media import element_boundary_problem, read_label_size, save_label_size, outside_elements, read_document_media, save_document_media, write_config_atomic
from .media_geometry import logical_size, transform_image, needs_host_transform, ORIENTATIONS
from .job_profile import data_profile, describe_profile, normalize_data_profile, profile_problem, workbook_sheets, default_sheet
from .print_quantity import parse_print_quantity
from .tool_icons import TOOL_ICON_NAMES, render_tool_icon
from .file_association import ensure_label_file_association, restore_file_association
from .config import DEFAULTS
from .config import SUPPORTED_BARCODE_TYPES as PRINT_SUPPORTED_BARCODE_TYPES
from .config import SUPPORTED_MEDIA_HANDLING_BY_LANGUAGE
from .config import load_config, supported_media_handling_for_brand
from .errors import ConfigError
from .data_store import DB_HEADERS, LABEL_HEADERS, canonical_db_field, load_db_rows, load_db_source
from .printers.network import send_raw as send_network_raw
from .printers.windows_raw import get_port_name as get_windows_printer_port
from .printers.windows_raw import send_raw as send_windows_raw
from .print_progress import (
    DESIGNER_PROGRESS_FILE_NAME,
    NewPrintJobRequired,
    PrintProgress,
)
from .portable_project import PROJECT_EXTENSION, export_portable_project, import_portable_project
from .runtime_paths import executable_dir, runtime_base_dir, release_channel
from .sanitizer import sanitize_barcode, sanitize_slcs_text
from .templates import mm_to_dots, print_orientation_command
from .ui_tokens import COLORS, SPACING, TYPOGRAPHY
from .bartender_preview import read_bartender_preview
from .font_assets import APP_FONT_FAMILY, bundled_font_path, font_asset_candidates
from .ui_window import set_initial_window_size
from .designer_icons import designer_icon
from .dialog_body import scrolling_body
from . import ocr_layout
from .ocr_review import ReviewPicture, ambiguous_words, normalized_region, review_state, second_reading
from .ui_style import DIALOG_BG, build_suite_menu_bar, classic_dialog_window, configure_suite_style
from .label_file_types import (
    LABEL_FILE_EXTENSION, LABEL_OPEN_FILE_TYPES, LABEL_SAVE_FILE_TYPES,
    PROJECT_OPEN_FILE_TYPES, PROJECT_SAVE_FILE_TYPES, is_label_file, is_project_file,
)


FIELDS = ("item_code", "item_name", "barcode", "lot_no", "qty", "print_qty")
FIELD_LABELS = {
    "item_code": "품목 코드",
    "item_name": "품목명",
    "barcode": "바코드",
    "lot_no": "LOT 번호",
    "qty": "수량",
    "print_qty": "출력 매수",
}
ELEMENT_TYPES = {
    "text": "텍스트",
    "field": "텍스트",
    "multiline_text": "여러줄 텍스트",
    "barcode": "1D 바코드",
    "qr": "QR",
    "box": "박스",
    "line": "선",
    "table": "표",
    "image": "그림",
}
ALIGNMENTS = {"left": "왼쪽", "center": "가운데", "right": "오른쪽"}
ARRANGE_MODES = {"normal": "일반", "front": "글 앞으로", "behind": "글 뒤로", "through": "어울림"}
ELEMENT_ROTATION_LABELS = {
    0: "0도 (기본)",
    90: "90도 시계 방향",
    180: "180도",
    270: "270도 시계 방향",
}
ELEMENT_ROTATION_VALUES = {label: value for value, label in ELEMENT_ROTATION_LABELS.items()}
VISIBLE_ELEMENT_TYPE_KEYS = ("text", "multiline_text", "barcode", "qr", "image", "box", "line", "table")
TEXT_ELEMENT_TYPES = {"text", "field", "multiline_text"}
DB_MAPPABLE_ELEMENT_TYPES = TEXT_ELEMENT_TYPES | {"barcode", "qr"}
from .barcode_catalog import (BARCODE_TYPES, BARCODE_1D_TYPES, BARCODE_2D_TYPES,
                              GS1_TYPES, option_definitions)
from .barcode_engine import render_barcode as encode_barcode_image
from .barcode_editor_preview import BarcodeEditorPreview
from .gs1 import build_gs1, parse_gs1
from .barcode_options_dialog import edit_barcode_options
from .gs1_editor import edit_gs1_data, build_gs1_editor
from .udi_editor import build_udi_editor, resolve_udi_value
from .hibc import resolve_hibc, hibc_hri

BARCODE_2D_BITMAP_TYPES = set(BARCODE_2D_TYPES)
BARCODE_1D_BITMAP_TYPES = set(BARCODE_1D_TYPES)
DESIGNER_PRINT_SUPPORTED_BARCODE_TYPES = BARCODE_1D_BITMAP_TYPES | BARCODE_2D_BITMAP_TYPES
BARCODE_CHECK_DIGIT_LABELS = {"auto": "자동", "on": "사용", "off": "미사용",
    "none": "체크숫자 없음", "mod10": "Mod 10", "mod11": "Mod 11",
    "mod1010": "Mod 10/10", "mod1110": "Mod 11/10", "mod43": "Mod 43", "mod16":"Mod 16", "mod11ncr":"Mod 11 NCR", "mod11ncr10":"Mod 11 NCR/10"}
BARCODE_CHECK_DIGIT_VALUES = {label: key for key, label in BARCODE_CHECK_DIGIT_LABELS.items()}
QR_ERROR_CORRECTION = {
    "L": ERROR_CORRECT_L,
    "M": ERROR_CORRECT_M,
    "Q": ERROR_CORRECT_Q,
    "H": ERROR_CORRECT_H,
}
ZXING_2D_FORMATS = {
    "microqr": zxingcpp.BarcodeFormat.MicroQRCode,
    "datamatrix": zxingcpp.BarcodeFormat.DataMatrix,
    "pdf417": zxingcpp.BarcodeFormat.PDF417,
    "micropdf417": zxingcpp.BarcodeFormat.MicroPDF417,
    "aztec": zxingcpp.BarcodeFormat.Aztec,
    "maxicode": zxingcpp.BarcodeFormat.MaxiCode,
}
BARCODE_OPTION_DEFAULTS = {
    "module_width": 0,
    "wide_ratio": 2.5,
    "quiet_zone": 10,
    "human_readable": True,
    "check_digit": "auto",
    "cell_size": 0,
    "qr_ecc": "M",
    "pdf417_rows": 0,
    "pdf417_columns": 0,
    "pdf417_security": 2,
}
RESIZE_HANDLES = ("nw", "ne", "sw", "se")
HANDLE_SIZE = 7
MIN_ELEMENT_MM = 1.0
DESIGNER_MAX_SCALE = 24.0
DESIGNER_LAYOUT_PADDING = 8.0
DESIGNER_BG = "#abc2dc"
WORKBENCH_BORDER = "#87a3c1"
RULER_BG = "#cfddee"
RULER_OUTLINE = "#93a9c4"
RULER_TICK_COLOR = "#666666"
RULER_LABEL_COLOR = "#333333"
RULER_SIZE = 32
GRID_COLOR = "#e8eef5"
LABEL_SHADOW_COLOR = "#6f8cae"
LABEL_SHADOW_OFFSET = 7.0
LABEL_SURFACE_COLOR = "#ffffff"
LABEL_OUTLINE_COLOR = "#93a9c4"
LABEL_CORNER_RADIUS = 3.0
ELEMENT_GUIDE_COLOR = "#9aa9b7"
SELECT_COLOR = "#3da35d"
DEFAULT_FONT_NAME = APP_FONT_FAMILY
# Old templates used localized Windows family names and the PostScript name.
_LEGACY_ROUNDED_NAMES = {
    "moneygraphyttfrounded", "머니그라피ttfrounded",
    "moneygraphyrounded", "머니그라피rounded",
}
LABEL_FILE_TYPES = list(LABEL_OPEN_FILE_TYPES)
DESIGNER_OPEN_TYPES = [
    ("라벨 도안 · BarTender · Label Artist-II", "*.cllabel *.gblabel *.btw *.lafx *.json"),
    ("Label Artist-II 도안", "*.lafx"),
    ("BarTender 도안", "*.btw"),
    ("보조 자료 · 읽기 전용 및 연결 안내", "*.txt *.csv *.dat *.xml *.dtd *.btin *.accdb *.xlsx"),
    *LABEL_FILE_TYPES,
]
DIRECT_FORMATS = {".btw": "BarTender", ".lafx": "Label Artist-II"}
ARTIST_EDIT_NOTICE = "Label Artist-II 편집용 사본 · 엑셀 미연결 · 바코드 규격과 값을 확인하세요. Ctrl+P 인쇄 · Ctrl+S 새 도안 저장"
BTW_EDIT_NOTICE = "BarTender 편집용 사본 · 저장값 기준 · DB·자동 강조 미연결 · 서식과 위치 확인 후 Ctrl+S로 새 도안 저장"
IMAGE_FILE_TYPES = [
    ("Photoshop/사진 파일", "*.psd *.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"),
    ("Photoshop", "*.psd"),
    ("사진 파일", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"),
    ("모든 파일", "*.*"),
]
DESIGN_REFERENCE_ROLE = "design_reference"
DESIGN_TEXT_PLACEHOLDER = "텍스트"
OCR_ENGINE_DIR = Path("tools") / "ocr"
OCR_TESSERACT_ENV_VARS = ("GEBOGI_TESSERACT_EXE", "TESSERACT_EXE")
BARCODE_FALLBACK_VALUE = "12345678"
BARCODE_VALUE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
TEMPLATE_FIELD_RE = re.compile(r"\{\{([^{}]+)\}\}")
PRINTER_SETTINGS_EXE_NAMES = ("프린터설정.exe",)
DEFAULT_LABEL_WIDTH_MM = 50
DEFAULT_LABEL_HEIGHT_MM = 40
STROKE_ELEMENT_TYPES = {"box", "line", "table"}
DEFAULT_STROKE_WIDTH_MM = 0.3
MIN_STROKE_WIDTH_MM = 0.1
MAX_STROKE_WIDTH_MM = 5.0
TABLE_DIVIDER_HIT_PX = 7
TABLE_MIN_CELL_MM = 2.0
RIBBON_REFERENCE_TABLE_TEXT = (
    ("제조사", "WAX(왁스리본)", "Wax Resin(왁스레진)", "RESIN(레진리본)", "Super Ressin(케어리본)", "Super Ressin(케어리본/공단용)"),
    ("SONY(소니리본)", "5408\nTR4085", "4065\nTR4065", "4070\nTR4075", "", ""),
    ("ITW", "6220", "B128\nB112", "B325\nB324", "D321", ""),
    ("RICHO(리코)", "", "B110A\nRFA, RRA", "B110C\nRRC", "D110A\nRRD", "AR401/TPC4"),
    ("GENERAL(제너럴)", "", "", "SD502", "", ""),
    ("AVERY(에이버리)", "", "AG2", "", "", ""),
    ("ARMOR(알모르)", "AWR8\nAWX(FH)", "APR6\nAG3\nAG2(APR600)-EDGE", "AXR7+\nAS1(AXR600)-EDGE", "APR9\n코어리본-EDGE", ""),
    ("DNP(디앤피)", "W-137", "M250", "R-300", "", ""),
    ("FUJI(후지)", "FTR", "TTM80 or TTM81\nFSR", "TM300", "", ""),
    ("유니온", "JT305R", "", "", "", ""),
    ("KORIM(코림)", "KR103", "KR203", "KR301", "", ""),
)

@dataclass(frozen=True)
class FontFace:
    path: Path
    index: int = 0
    variation: bytes | None = None


_FONT_REGISTRY_CACHE: dict[str, FontFace] | None = None
_CODE128_PATTERNS = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
    "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
    "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
    "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
    "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
    "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
    "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
    "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
    "114131", "311141", "411131", "211412", "211214", "211232", "2331112",
)


def app_base_dir() -> Path:
    return runtime_base_dir(executable_dir())


def _designer_print_job_context(config: object) -> dict[str, object]:
    printer = getattr(config, "printer", None)
    mode = str(getattr(printer, "mode", "designer-test"))
    if mode == "network":
        target = f"{getattr(printer, 'ip', '')}:{getattr(printer, 'port', '')}"
    else:
        target = str(getattr(printer, "windows_printer_name", ""))
    return {
        "source": "designer",
        "media": {key: getattr(getattr(config, "label", None), key, None)
                  for key in ("width_mm", "height_mm", "dpi", "gap_mm", "media_type",
                              "offset_x_mm", "offset_y_mm", "gap_offset_mm", "feed_offset_mm")},
        "orientation": str(getattr(printer, "print_orientation", "normal")),
        "mode": mode,
        "target": target,
        "language": str(getattr(printer, "language", "")),
        "encoding": str(getattr(printer, "command_encoding", "utf-8")),
    }


def _ask_unknown_resolution(parent: tk.Misc, item_index: int) -> str | None:
    dialog = tk.Toplevel(parent)
    dialog.title("출력 상태 확인")
    classic_dialog_window(dialog)
    dialog.transient(parent)
    dialog.grab_set()
    dialog.resizable(False, False)
    frame = ttk.Frame(dialog, padding=(20, 18))
    frame.grid(row=0, column=0, sticky="nsew")
    ttk.Label(frame, text=f"{item_index}번 항목의 실제 출력 여부를 확인하세요.", style="Title.TLabel").grid(
        row=0, column=0, columnspan=3, sticky="w"
    )
    ttk.Label(
        frame,
        text="RAW 전송 오류만으로 물리 라벨 출력 여부를 알 수 없습니다. 프린터와 라벨을 직접 확인하세요.",
        style="Hint.TLabel",
        wraplength=480,
    ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 18))
    result: dict[str, str | None] = {"value": None}

    def finish(value: str | None) -> None:
        result["value"] = value
        dialog.destroy()

    ttk.Button(frame, text="출력됨", command=lambda: finish("sent"), style="Primary.TButton").grid(
        row=2, column=0, padx=(0, 8)
    )
    ttk.Button(frame, text="출력 안 됨", command=lambda: finish("pending"), style="Secondary.TButton").grid(
        row=2, column=1, padx=(0, 8)
    )
    ttk.Button(frame, text="취소", command=lambda: finish(None), style="Secondary.TButton").grid(row=2, column=2)
    dialog.protocol("WM_DELETE_WINDOW", lambda: finish(None))
    dialog.bind("<Escape>", lambda _event: finish(None))
    parent.wait_window(dialog)
    return result["value"]


def _resolve_unknown_items_for_explicit_print(progress: PrintProgress, parent: tk.Misc) -> bool:
    """Ask about uncertain physical output before allowing another send."""
    for item_index in list(progress.unknown_indexes):
        choice = _ask_unknown_resolution(parent, item_index)
        if choice is None:
            return False
        progress.resolve_unknown(item_index, was_printed=(choice == "sent"))
    return True


def pyinstaller_bundle_dir() -> Path | None:
    bundle_dir = getattr(sys, "_MEIPASS", None)
    if not bundle_dir:
        return None
    return Path(str(bundle_dir)).resolve()


def default_template(width_mm: int | float = DEFAULT_LABEL_WIDTH_MM, height_mm: int | float = DEFAULT_LABEL_HEIGHT_MM) -> dict[str, object]:
    return {
        "version": 1,
        "label": {"width_mm": width_mm, "height_mm": height_mm},
        "elements": [],
    }


def configured_label_size(config_path: str | Path) -> tuple[float, float]:
    try:
        config = load_config(config_path)
        return logical_size(config.label.width_mm, config.label.height_mm, config.printer.print_orientation)
    except Exception:
        return DEFAULT_LABEL_WIDTH_MM, DEFAULT_LABEL_HEIGHT_MM


def default_template_from_config(config_path: str | Path) -> dict[str, object]:
    width_mm, height_mm = configured_label_size(config_path)
    template = default_template(width_mm, height_mm)
    try:
        orientation = load_config(config_path).printer.print_orientation
        if orientation != "normal":
            template["label"]["print_orientation"] = orientation
    except (OSError, ValueError, ConfigError):
        return template
    return template


def ensure_blank_default_template(template_path: str | Path, config_path: str | Path) -> tuple[dict[str, object], Path | None]:
    path = Path(template_path)
    recovery_path: Path | None = None
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            elements = existing.get("elements") if isinstance(existing, dict) else None
            needs_recovery = not isinstance(elements, list) or bool(elements)
        except (OSError, UnicodeError, json.JSONDecodeError):
            needs_recovery = True
        if needs_recovery:
            recovery_path = path.with_name(f"복구_기본템플릿_{uuid4().hex[:8]}{LABEL_FILE_EXTENSION}")
            shutil.copy2(path, recovery_path)

    template = default_template_from_config(config_path)
    _atomic_write_json(path, template)
    return template, recovery_path


def _atomic_write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _template_signature(label: object, elements: object, metadata: dict | None = None) -> str:
    payload = {"label": label, "elements": elements}
    if metadata:
        payload.update({key: value for key, value in metadata.items() if key in {"data_source", "value_rules", "value_profile_id"} and value})
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


def _new_code_element_values(*, data_source_connected: bool) -> tuple[str, str]:
    if data_source_connected:
        return "{{barcode}}", "barcode"
    return BARCODE_FALLBACK_VALUE, ""


def _preview_code_value(value: str) -> str:
    return value.strip() or BARCODE_FALLBACK_VALUE


def apply_configured_label_size(template: dict[str, object], config_path: str | Path) -> dict[str, object]:
    normalized = normalize_template(template)
    width_mm, height_mm = configured_label_size(config_path)
    normalized["label"] = dict(default_template_from_config(config_path)["label"])
    return normalized


def _printer_settings_command(
    base_dir: Path,
    install_dir: Path,
    *,
    frozen: bool | None = None,
) -> list[str]:
    for directory in (install_dir, base_dir):
        for exe_name in PRINTER_SETTINGS_EXE_NAMES:
            candidate = directory / exe_name
            if candidate.is_file():
                return [str(candidate), "--config", str(base_dir / "config.ini")]
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if is_frozen:
        names = ", ".join(PRINTER_SETTINGS_EXE_NAMES)
        raise FileNotFoundError(f"{names} 파일을 찾을 수 없습니다.")
    return [sys.executable, "-m", "barcode_label_automation.settings_app", "--config", str(base_dir / "config.ini")]


def load_template_file(path: str | Path) -> dict[str, object]:
    return normalize_template(json.loads(Path(path).read_text(encoding="utf-8")))


def _element(
    element_type: str,
    text: str,
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    field: str = "",
    font_size: int = 10,
    font_name: str = DEFAULT_FONT_NAME,
    align: str = "left",
    barcode_type: str | None = None,
) -> dict[str, object]:
    element = {
        "id": uuid4().hex,
        "type": element_type,
        "text": text,
        "field": field,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "font_size": font_size,
        "font_name": font_name,
        "align": align,
        "arrange": "behind" if element_type == "table" else "normal",
        "rotation": 0,
    }
    if element_type in {"barcode", "qr"}:
        element["barcode_type"] = barcode_type or ("qr" if element_type == "qr" else "code128")
        element["barcode_options"] = dict(BARCODE_OPTION_DEFAULTS)
        if element["barcode_type"] in BARCODE_2D_TYPES:
            element["barcode_options"].update(quiet_zone=0,human_readable=False)
            element["barcode_layout"] = _new_barcode_layout(width, height)
    if element_type == "table":
        element["table_rows"] = 3
        element["table_cols"] = 3
        element["table_row_positions"] = _even_table_positions(3)
        element["table_col_positions"] = _even_table_positions(3)
    if element_type in STROKE_ELEMENT_TYPES:
        element["stroke_width"] = DEFAULT_STROKE_WIDTH_MM
    return element


def _new_barcode_layout(width: float, height: float) -> dict[str, object]:
    return {"version": 2, "size_mode": "size",
            "symbol_width_mm": width, "symbol_height_mm": height,
            "hri_position": "right", "hri_gap_mm": 1.0, "hri_font_mode": "auto"}


def _normalize_barcode_layout(raw: object) -> dict[str, object]:
    if not isinstance(raw, dict) or raw.get("version") != 2:
        raise ValueError("2D 바코드 배치 정보의 버전을 확인하세요.")
    result = {"version": 2}
    for key, default, allowed in (("size_mode", "size", {"size", "module"}),
                                  ("hri_position", "right", {"right", "below"}),
                                  ("hri_font_mode", "auto", {"auto", "fixed"})):
        value = raw.get(key, default)
        if value not in allowed:
            raise ValueError(f"2D 바코드 {key} 설정이 올바르지 않습니다.")
        result[key] = value
    for key, default in (("symbol_width_mm", 0), ("symbol_height_mm", 0), ("hri_gap_mm", 1)):
        try:
            value = float(raw.get(key, default))
        except (ValueError, TypeError) as exc:
            raise ValueError("바코드 크기와 문자 간격은 숫자로 입력하세요.") from exc
        if not math.isfinite(value) or value < 0:
            raise ValueError("바코드 크기와 문자 간격은 0 이상으로 입력하세요.")
        result[key] = value
    if raw.get("auto_bounds"):
        result["auto_bounds"] = True
    return result


def _barcode_first(element: dict[str, object]) -> bool:
    return (_barcode_type(element) in BARCODE_2D_TYPES
            and isinstance(element.get("barcode_layout"), dict)
            and element["barcode_layout"].get("version") == 2)


def render_template_text(template_text: str, row: dict[str, str]) -> str:
    return TEMPLATE_FIELD_RE.sub(lambda match: str(row.get(match.group(1).strip(), "")), template_text)


def _label_margins(label: dict) -> tuple[float, float, float, float]:
    margins = tuple(float(label.get(f"margin_{side}_mm", 0))
                    for side in ("left", "top", "right", "bottom"))
    left, top, right, bottom = margins
    if (any(not math.isfinite(value) or value < 0 for value in margins)
            or left + right >= float(label["width_mm"])
            or top + bottom >= float(label["height_mm"])):
        raise ValueError("여백은 0 이상이고 용지 크기보다 작아야 합니다.")
    return left, top, right, bottom


def _normalize_paper_appearance(label: dict) -> dict:
    result = {f"margin_{side}_mm": value for side, value in
              zip(("left", "top", "right", "bottom"), _label_margins(label)) if value}
    shape = label.get("paper_shape", "rounded")
    radius = float(label.get("corner_radius_mm", 3.18))
    color = str(label.get("paper_background", ""))
    if shape not in {"rect", "rounded", "ellipse"} or not math.isfinite(radius) or radius < 0:
        raise ValueError("라벨 모양과 모서리 반경을 확인하세요.")
    if color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("배경색 형식이 올바르지 않습니다.")
    for key in ("paper_shape", "corner_radius_mm", "paper_background", "print_background"):
        if key in label:
            result[key] = label[key]
    if "corner_radius_mm" in label:
        result["corner_radius_mm"] = radius
    return result


def _paper_background_image(label: dict, size: tuple[int, int], dots_per_mm: float) -> Image.Image:
    page = Image.new("RGB", size, "white")
    color = label.get("paper_background")
    if not color or not label.get("print_background"):
        return page
    draw = ImageDraw.Draw(page)
    bounds = (0, 0, size[0] - 1, size[1] - 1)
    shape = label.get("paper_shape", "rounded")
    if shape == "ellipse":
        draw.ellipse(bounds, fill=color)
    elif shape == "rounded":
        draw.rounded_rectangle(bounds, radius=float(label.get("corner_radius_mm", 3.18)) * dots_per_mm, fill=color)
    else:
        draw.rectangle(bounds, fill=color)
    return page


def _label_columns(label: dict) -> tuple[int, float, float]:
    """Return count, gap and usable label width in millimetres."""
    left, _, right, _ = _label_margins(label) if "height_mm" in label else (0, 0, 0, 0)
    width = float(label["width_mm"]) - left - right
    count = int(str(label.get("columns", 1)))
    gap = float(label.get("column_gap_mm", 0))
    usable = (width - (count - 1) * gap) / count if count else 0
    if not 1 <= count <= 20 or not math.isfinite(gap) or gap < 0 or not math.isfinite(usable) or usable <= 0:
        raise ValueError("열 수는 1~20, 간격은 0 이상이어야 하며 각 열의 너비가 양수여야 합니다.")
    return count, gap, usable


def _column_element_groups(label: dict, elements: list[dict]) -> list[list[dict]]:
    """An explicit full-sheet design is one group. A repeated first-column design is one group per slot."""
    count, gap, usable = _label_columns(label)
    left, top, right, bottom = _label_margins(label) if "height_mm" in label else (0, 0, 0, 0)
    if count == 1 and not any((left, top, right, bottom)):
        return [elements]
    pitch = usable + gap
    first_column_only = True
    for element in elements:
        x = float(element["x"]) - left
        end = x + float(element["width"])
        if top or bottom:
            y = float(element.get("y", 0))
            if y < top - 1e-7 or y + float(element.get("height", 0)) > float(label["height_mm"]) - bottom + 1e-7:
                raise ValueError("개체가 위·아래 여백을 침범합니다.")
        column = next((index for index in range(count)
                       if x >= index * pitch - 1e-7 and end <= index * pitch + usable + 1e-7), None)
        if column is None:
            raise ValueError("개체가 열의 경계나 열 사이 간격에 걸쳐 있습니다.")
        first_column_only &= column == 0
    if not first_column_only:
        return [elements]
    return [[dict(element, x=float(element["x"]) + index * pitch) for element in elements]
            for index in range(count)]


def _column_print_elements(label: dict, elements: list[dict]) -> list[dict]:
    return [element for group in _column_element_groups(label, elements) for element in group]


def render_element_text(element: dict[str, object], row: dict[str, str]) -> str:
    template_text = str(element.get("text", ""))
    field = str(element.get("field", "")).strip()
    if not template_text and field:
        template_text = "{{" + field + "}}"
    value = render_template_text(template_text, row)
    return f"{element.get('prefix', '')}{value}{element.get('suffix', '')}"


SERIALIZATION_MODES = {"off": "일련화하지 않음", "increase": "증가", "decrease": "감소"}


def _normalize_serialization(raw: object) -> dict[str, object]:
    if not isinstance(raw, dict):
        return {}
    mode = str(raw.get("mode", "off"))
    if mode not in SERIALIZATION_MODES or mode == "off":
        return {}
    try:
        step = max(1, int(raw.get("step", 1)))
    except (TypeError, ValueError):
        step = 1
    return {
        "mode": mode,
        "method": str(raw.get("method", "사전순 및/또는 숫자순")),
        "charset": str(raw.get("charset", "대문자 A-Z")),
        "preserve_length": bool(raw.get("preserve_length", False)),
        "step": step,
        "reset": str(raw.get("reset", "never")),
    }


def _serialization_summary(raw: object) -> str:
    config = _normalize_serialization(raw)
    if not config:
        return "<없음>"
    return f"{SERIALIZATION_MODES[str(config['mode'])]} · {config['step']}씩"


def _serialization_examples(base: str, raw: object) -> list[str]:
    """Next values for the R07 example line; print-time issuing stays in value_rules."""
    config = _normalize_serialization(raw)
    if not config:
        return [base] * 5
    step = int(config["step"]) * (1 if config["mode"] == "increase" else -1)
    match = re.search(r"(\d+)(?!.*\d)", base)
    if not match:
        return [base] * 5
    digits = match.group(1)
    start = int(digits)
    values = []
    for offset in range(5):
        number = start + step * offset
        text = str(number).zfill(len(digits)) if config["preserve_length"] and number >= 0 else str(number)
        values.append(base[:match.start(1)] + text + base[match.end(1):])
    return values


def _designer_code_value(element: dict[str, object], row: dict[str, str]) -> str:
    if element.get("barcode_type") == "unconfirmed":
        raise ValueError("바코드 종류 미확인 · 두 번 클릭해 종류와 값을 확인하세요.")
    if isinstance(element.get("udi_data"), dict) and element["udi_data"].get("profile") == "HIBC":
        return resolve_udi_value(element, row)
    if element.get("gs1_elements"):
        if _barcode_type(element) not in GS1_TYPES:
            raise ValueError("GS1 데이터 구성은 GS1 기호에서만 사용할 수 있습니다.")
        return build_gs1(element["gs1_elements"], row=row).hri
    template_text = str(element.get("text", ""))
    field = str(element.get("field", "")).strip()
    if template_text or field:
        value = render_element_text(element, row)
    else:
        value = str(row.get("barcode", ""))
    if not value.strip():
        code_type = "QR" if str(element.get("type")) == "qr" else "바코드"
        raise ValueError(f"{code_type} 값이 비어 있습니다. 템플릿의 DB 연결과 선택 데이터를 확인하세요.")
    return value


def _db_headers_from_rows(rows: list[dict[str, str]]) -> tuple[str, ...]:
    headers: list[str] = []
    for row in rows:
        for header in row:
            normalized = str(header).strip()
            if normalized and normalized not in headers:
                headers.append(normalized)
    return tuple(headers) if headers else tuple(DB_HEADERS)


def _preferred_text_db_field(rows: list[dict[str, str]], headers: tuple[str, ...] | None = None) -> str:
    if not rows:
        return ""
    source_headers = headers if headers is not None else _db_headers_from_rows(rows)

    def has_value(field: str) -> bool:
        return any(str(row.get(field, "")).strip() for row in rows)

    for preferred_field in ("item_name", "item_code", "lot_no", "qty"):
        for field in source_headers:
            if (canonical_db_field(field) or field) == preferred_field and has_value(field):
                return field
    for field in source_headers:
        if (canonical_db_field(field) or field) not in {"barcode", "print_qty"} and has_value(field):
            return field
    for field in source_headers:
        if (canonical_db_field(field) or field) == "barcode" and has_value(field):
            return field
    return ""


def _data_field_option_maps(headers: tuple[str, ...]) -> tuple[dict[str, str], dict[str, str]]:
    option_to_key = {"연결 안 함": ""}
    key_to_option = {"": "연결 안 함"}
    for field in headers:
        option = _db_field_option_label(field)
        option_to_key[option] = field
        key_to_option[field] = option
    return option_to_key, key_to_option


def _filter_data_source_row_indexes(
    rows: list[dict[str, str]],
    headers: tuple[str, ...],
    query: str,
) -> list[int]:
    """Return source row indexes whose values match the query in any DB column."""
    needle = " ".join(query.split()).casefold()
    if not needle:
        return list(range(len(rows)))
    return [
        index
        for index, row in enumerate(rows)
        if any(needle in " ".join(str(row.get(header, "")).split()).casefold() for header in headers)
    ]


def _db_field_option_label(field: str) -> str:
    label = FIELD_LABELS.get(field, field)
    return f"{label} ({field})" if label != field else field


def _element_type_from_label(label: str, fallback: str = "text") -> str:
    for key in VISIBLE_ELEMENT_TYPE_KEYS:
        if ELEMENT_TYPES[key] == label:
            return key
    return fallback


def _normalize_label_mm(value: object, fallback: float) -> int | float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float(fallback)
    if not math.isfinite(number) or number <= 0:
        number = float(fallback)
    if not math.isfinite(number) or number <= 0:
        number = 1.0
    return int(number) if number.is_integer() else number


def _calculate_canvas_label_layout(
    canvas_width: int | float,
    canvas_height: int | float,
    label_width_mm: int | float,
    label_height_mm: int | float,
) -> tuple[float, float, float, float, float]:
    """Return scale, origin and pixel size that keep the label shadow visible."""
    width_mm = float(label_width_mm)
    height_mm = float(label_height_mm)
    if not math.isfinite(width_mm) or not math.isfinite(height_mm) or width_mm <= 0 or height_mm <= 0:
        raise ValueError("라벨 크기는 유한한 양수여야 합니다.")

    width_px = max(1.0, float(canvas_width))
    height_px = max(1.0, float(canvas_height))

    def axis_space(size: float) -> tuple[float, float]:
        padding = min(
            DESIGNER_LAYOUT_PADDING,
            max(0.0, (size - LABEL_SHADOW_OFFSET - 1.0) / 3.0),
        )
        trailing = min(max(0.0, size - 1.0), LABEL_SHADOW_OFFSET + padding)
        leading = min(RULER_SIZE + padding, max(0.0, size - trailing - 1.0))
        return leading, max(0.01, size - leading - trailing)

    left, available_width = axis_space(width_px)
    top, available_height = axis_space(height_px)
    scale = min(
        DESIGNER_MAX_SCALE,
        available_width / width_mm,
        available_height / height_mm,
    )
    label_width_px = width_mm * scale
    label_height_px = height_mm * scale
    origin_x = left + max(0.0, (available_width - label_width_px) / 2.0)
    origin_y = top + max(0.0, (available_height - label_height_px) / 2.0)
    return scale, origin_x, origin_y, label_width_px, label_height_px


def normalize_template(template: dict[str, object]) -> dict[str, object]:
    label = template.get("label") if isinstance(template.get("label"), dict) else {}
    width_mm = _normalize_label_mm(label.get("width_mm", DEFAULT_LABEL_WIDTH_MM), DEFAULT_LABEL_WIDTH_MM)  # type: ignore[union-attr]
    height_mm = _normalize_label_mm(label.get("height_mm", DEFAULT_LABEL_HEIGHT_MM), DEFAULT_LABEL_HEIGHT_MM)  # type: ignore[union-attr]
    elements = template.get("elements") if isinstance(template.get("elements"), list) else []
    normalized = default_template(width_mm, height_mm)
    if label.get("btw_proof"):
        from .artist_picture import decode_picture
        decode_picture(label["btw_proof"])
        normalized["label"]["btw_proof"] = label["btw_proof"]
        if isinstance(label.get("btw_checked"), str):
            normalized["label"]["btw_checked"] = label["btw_checked"][:64]
    if label.get("ocr_preference") in (*OCR_LANGUAGE_OPTIONS.values(), "auto"):
        normalized["label"]["ocr_preference"] = label["ocr_preference"]
    if "print_orientation" in label:
        orientation = str(label["print_orientation"])
        if orientation not in ORIENTATIONS:
            raise ValueError("도안의 인쇄 방향이 올바르지 않습니다.")
        normalized["label"]["print_orientation"] = orientation
    if "columns" in label or "column_gap_mm" in label:
        count, gap, _ = _label_columns(dict(label, width_mm=width_mm))
        if count > 1:
            normalized["label"].update(columns=count, column_gap_mm=gap)
    normalized["label"].update(_normalize_paper_appearance(dict(label, width_mm=width_mm, height_mm=height_mm)))
    normalized["elements"] = [_normalize_element(element) for element in elements if isinstance(element, dict)]
    if template.get("data_source"):
        normalized["data_source"] = normalize_data_profile(template["data_source"])
    if template.get("value_rules"):
        from .value_rules import validate_value_rules
        normalized["value_rules"] = validate_value_rules(template["value_rules"])
    if template.get("value_profile_id"):
        value_id = str(template["value_profile_id"])
        if not re.fullmatch(r"[a-f0-9]{32}", value_id):
            raise ValueError("값 발급 프로파일 ID가 올바르지 않습니다.")
        normalized["value_profile_id"] = value_id
    return normalized


def _font_points(value: object, kind: str, fallback: float = 10) -> float | int:
    points = _float_value(value, fallback)
    if not math.isfinite(points):
        points = fallback
    if kind not in TEXT_ELEMENT_TYPES:
        return max(6, min(48, int(points)))
    points = max(4, min(144, points))
    return int(points) if points == int(points) else points


def _normalize_element(element: dict[str, object]) -> dict[str, object]:
    element_type = str(element.get("type", "text"))
    if element_type not in ELEMENT_TYPES:
        element_type = "text"
    align = str(element.get("align", "left"))
    if align not in ALIGNMENTS:
        align = "left"
    normalized = {
        "id": str(element.get("id") or uuid4().hex),
        "type": element_type,
        "text": str(element.get("text", "")),
        "field": str(element.get("field", "")),
        "x": _float_value(element.get("x"), 5),
        "y": _float_value(element.get("y"), 5),
        "width": max(1.0, _float_value(element.get("width"), 20)),
        "height": max(1.0, _float_value(element.get("height"), 5)),
        "font_size": _font_points(element.get("font_size"), element_type),
        "font_name": str(element.get("font_name") or DEFAULT_FONT_NAME),
        "align": align,
        "reverse": bool(element.get("reverse", False)),
        "rotation": _element_rotation(element),
        "locked": bool(element.get("locked", False)),
    }
    confidence = element.get("ocr_min_confidence")
    if type(confidence) is int and 0 <= confidence <= 100 and element.get("review_source"):
        normalized["ocr_min_confidence"] = confidence
    if element.get("group_id"):
        normalized["group_id"] = str(element["group_id"])
    if element_type in TEXT_ELEMENT_TYPES:
        normalized["fit_text_to_box"] = bool(element.get("fit_text_to_box", True))
        if element.get("fit_source_ink") is True and element.get("review_source") == "btw":
            normalized["fit_source_ink"] = True
        scale = _float_value(element.get("text_scale_x"), 1.0)
        if 0.01 <= scale <= 5 and scale != 1:
            normalized["text_scale_x"] = scale
        normalized["required"] = bool(element.get("required", False))
    if element_type in TEXT_ELEMENT_TYPES | {"barcode", "qr"}:
        for style_key in ("bold", "italic", "underline", "strikethrough"):
            if element.get(style_key):
                normalized[style_key] = True
        if element.get("text_color"):
            normalized["text_color"] = str(element["text_color"])
        for affix_key in ("prefix", "suffix"):
            if element.get(affix_key):
                normalized[affix_key] = str(element[affix_key])
        serialization = _normalize_serialization(element.get("serialization"))
        if serialization:
            normalized["serialization"] = serialization
    if element_type in TEXT_ELEMENT_TYPES | {"barcode", "qr"} and element.get("review_source"):
        normalized["review_source"] = str(element["review_source"])
        normalized["review_confirmed"] = element.get("review_confirmed") is True
        if element.get("source_field_hint"):
            normalized["source_field_hint"] = str(element["source_field_hint"])
        if (element_type == "barcode" and element["review_source"] == "lafx"
                and str(element.get("source_symbol", "")) in BARCODE_TYPES):
            normalized["source_symbol"] = str(element["source_symbol"])
            original_width = _float_value(element.get("source_width_mm"), 0)
            if 0 < original_width < 10000:
                normalized["source_width_mm"] = original_width
        if element.get("ocr_analysis_rotation") in {0, 90, 180, 270}:
            normalized["ocr_analysis_rotation"] = int(element["ocr_analysis_rotation"])
        if element.get("review_image_path"):
            normalized["review_image_path"] = str(element["review_image_path"])
        region = normalized_region(element.get("ocr_source_region"))
        if region and element.get("review_source") in ("ocr_estimate", "code_read", "btw"):
            normalized["ocr_source_region"] = region
        candidate = element.get("region_candidate")
        if (isinstance(candidate, (list, tuple)) and len(candidate) == 2
                and candidate[0] in OCR_LANGUAGE_OPTIONS.values()
                and isinstance(candidate[1], str) and len(candidate[1]) <= 1024):
            normalized["region_candidate"] = tuple(candidate)
        if element.get("ocr_language") in OCR_LANGUAGE_OPTIONS.values():
            normalized["ocr_language"] = element["ocr_language"]
        if (element_type in TEXT_ELEMENT_TYPES and element.get("review_source") == "ocr_estimate"
                and element.get("ocr_language") == "eng+rus"
                and second_reading(str(element.get("text", "")), element.get("ocr_alternative"))):
            normalized["ocr_alternative"] = element["ocr_alternative"]
    arrange = str(element.get("arrange") or ("behind" if element_type == "table" else "normal"))
    normalized["arrange"] = arrange if arrange in ARRANGE_MODES else ("behind" if element_type == "table" else "normal")
    if element_type in {"barcode", "qr"}:
        barcode_type = str(element.get("barcode_type") or ("qr" if element_type == "qr" else "code128"))
        if element_type == "qr" and barcode_type != "qr":
            normalized["type"] = "barcode"
        normalized["barcode_type"] = barcode_type
        normalized["barcode_options"] = _normalize_barcode_options(element.get("barcode_options"))
        if barcode_type in BARCODE_2D_TYPES and "barcode_layout" in element:
            normalized["barcode_layout"] = _normalize_barcode_layout(element["barcode_layout"])
        for metadata_key in ("gs1_elements", "barcode_recognition", "recognition_error", "udi_profile", "barcode_purpose", "udi_data", "udi_market", "udi_packaging"):
            if metadata_key in element:
                normalized[metadata_key] = copy.deepcopy(element[metadata_key])
    if element_type == "table":
        normalized["table_rows"] = max(1, min(20, int(_float_value(element.get("table_rows"), 3))))
        normalized["table_cols"] = max(1, min(20, int(_float_value(element.get("table_cols"), 3))))
        normalized["table_row_positions"] = _normalize_table_axis_positions(element.get("table_row_positions"), normalized["table_rows"])
        normalized["table_col_positions"] = _normalize_table_axis_positions(element.get("table_col_positions"), normalized["table_cols"])
    if element_type in STROKE_ELEMENT_TYPES:
        normalized["stroke_width"] = _normalize_stroke_width(element.get("stroke_width"))
        if element.get("stroke_color"):
            normalized["stroke_color"] = str(element["stroke_color"])
        line_style = str(element.get("line_style", "solid"))
        if line_style in {"dash", "dot", "dashdot"}:
            normalized["line_style"] = line_style
        if element.get("fill_enabled"):
            normalized["fill_enabled"] = True
            normalized["fill_color"] = str(element.get("fill_color") or "#ffffff")
    if element.get("printable") is False:
        normalized["printable"] = False
    if element_type == "image":
        normalized["image_path"] = str(element.get("image_path", ""))
        if "artist_picture_png" in element:
            from .artist_picture import decode_picture
            decode_picture(element["artist_picture_png"])
            normalized["artist_picture_png"] = element["artist_picture_png"]
            normalized["image_path"] = ""
        image_fit = str(element.get("image_fit") or "contain")
        normalized["image_fit"] = image_fit if image_fit in {"contain", "stretch"} else "contain"
        normalized["printable"] = bool(element.get("printable", True))
        if element.get("template_role"):
            normalized["template_role"] = str(element.get("template_role"))
        if element.get("source_path"):
            normalized["source_path"] = str(element.get("source_path"))
        if "analysis_applied" in element:
            normalized["analysis_applied"] = bool(element.get("analysis_applied", False))
    ocr_layout.restore_review(element, normalized)
    return normalized


def _load_editor_document(path: Path, *, config_path: Path | None = None) -> dict:
    """Keep the read-only import in memory. Do not treat BTW as a JSON save format."""
    if path.suffix.lower() == ".lafx":
        from .label_artist import read_label
        from .foreign_barcode import prepare_artist_symbols

        label = read_label(path)
        draft = label.editable_copy(picture_dir=path.parent)
        if any(e.get("source_symbol") for e in draft["elements"]):
            dpi = load_config(config_path).label.dpi if config_path and config_path.is_file() else label.dpi
            prepare_artist_symbols(draft, dpi)
        return normalize_template(draft)
    if path.suffix.lower() != ".btw":
        return load_template_file(path)
    from .bartender_document import read_document
    try:
        with path.open("rb") as stream:
            header = stream.read(8192).split(b"\x1a", 1)[0]
        if b"ArchiveVersion=113002" in header:
            from .bartender_named import read_named
            return normalize_template(read_named(path))
        try:
            return normalize_template(read_document(path).editable_template())
        except ValueError as original:
            from .btw_snapshot import editable_snapshot
            try:
                return normalize_template(editable_snapshot(path))
            except ValueError:
                raise original from None
    except (OSError, ValueError) as exc:
        from .btw_snapshot import failure_details
        raise ValueError("BarTender 원본 열기 실패\n" + failure_details(path)) from exc


def _open_design_image(path: str | Path) -> Image.Image:
    with Path(path).open("rb") as source:
        header = source.read(128)
    if b"Bar Tender Format File" in header:
        raise ValueError(
            "이 파일은 PNG 이미지가 아니라 BarTender 도안(.btw)입니다. "
            "확장자를 바꿔도 이미지로 변환되지 않습니다. 원본 프로그램에서 열어 "
            "실제 이미지로 내보내거나 인쇄 미리보기를 저장해야 합니다."
        )
    with Image.open(path) as opened:
        try:
            opened.seek(0)
        except EOFError:
            pass
        image = ImageOps.exif_transpose(opened)
        return image.convert("RGBA").copy()


def _design_image_on_white(image: Image.Image) -> Image.Image:
    """Analyze transparent exports as ink on a white label, preserving their size."""
    rgba = image.convert("RGBA")
    background = Image.new("RGBA", rgba.size, "white")
    return Image.alpha_composite(background, rgba).convert("RGB")


def _save_design_image_asset(source_path: Path, image_dir: Path, *, reference: bool = False) -> tuple[Path, tuple[int, int]]:
    image_dir.mkdir(parents=True, exist_ok=True)
    if reference and source_path.suffix.lower() == ".btw":
        image = read_bartender_preview(source_path)
    else:
        image = _open_design_image(source_path)
    safe_stem = "".join(char if char.isalnum() or char in {"-", "_"} else "_" for char in source_path.stem).strip("_")
    target = image_dir / f"{uuid4().hex[:8]}_{safe_stem or 'image'}.png"
    image.save(target, format="PNG")
    return target, image.size


def _fit_image_mm_size(image_size: tuple[int, int], max_width_mm: float, max_height_mm: float) -> tuple[float, float]:
    image_width, image_height = image_size
    if image_width <= 0 or image_height <= 0:
        return max(1.0, max_width_mm), max(1.0, max_height_mm)
    ratio = image_width / image_height
    box_ratio = max_width_mm / max_height_mm if max_height_mm else ratio
    if ratio >= box_ratio:
        width = max_width_mm
        height = width / ratio
    else:
        height = max_height_mm
        width = height * ratio
    return round(max(1.0, width), 1), round(max(1.0, height), 1)


def _format_mm_value(value: object) -> str:
    number = _float_value(value, DEFAULT_LABEL_WIDTH_MM)
    return str(number).removesuffix(".0")


def _image_element_for_label(
    image_path: str,
    name: str,
    label: dict[str, object],
    image_size: tuple[int, int],
    *,
    fit_to_label: bool,
    printable: bool = True,
) -> dict[str, object]:
    label_width = float(label.get("width_mm", DEFAULT_LABEL_WIDTH_MM))
    label_height = float(label.get("height_mm", DEFAULT_LABEL_HEIGHT_MM))
    if fit_to_label:
        element = _element("image", name, 0, 0, label_width, label_height, align="center")
        element["arrange"] = "behind"
    else:
        max_w = max(8.0, label_width * 0.55)
        max_h = max(8.0, label_height * 0.45)
        box_w, box_h = _fit_image_mm_size(image_size, max_w, max_h)
        element = _element("image", name, 5, 5, box_w, box_h, align="center")
    element["image_path"] = image_path
    element["image_fit"] = "stretch" if fit_to_label else "contain"
    element["printable"] = printable
    return element


def _analysis_grayscale_image(image: Image.Image, max_side: int = 900) -> Image.Image:
    analysis = ImageOps.grayscale(image.convert("RGB"))
    if max(analysis.size) > max_side:
        scale = max_side / max(analysis.size)
        analysis = analysis.resize((max(1, round(analysis.width * scale)), max(1, round(analysis.height * scale))), Image.Resampling.BILINEAR)
    return analysis


def _image_content_box_mm(image_size: tuple[int, int], label: dict[str, object]) -> tuple[float, float, float, float]:
    label_width = float(label.get("width_mm", DEFAULT_LABEL_WIDTH_MM))
    label_height = float(label.get("height_mm", DEFAULT_LABEL_HEIGHT_MM))
    return 0.0, 0.0, label_width, label_height


def _pixel_box_to_label_mm(
    box: tuple[int, int, int, int],
    image_size: tuple[int, int],
    label: dict[str, object],
    *,
    pad_mm: float = 0.0,
) -> tuple[float, float, float, float]:
    image_width, image_height = image_size
    label_width = float(label.get("width_mm", DEFAULT_LABEL_WIDTH_MM))
    label_height = float(label.get("height_mm", DEFAULT_LABEL_HEIGHT_MM))
    content_x, content_y, content_width, content_height = _image_content_box_mm(image_size, label)
    x1, y1, x2, y2 = box
    left = content_x + (x1 / max(1, image_width)) * content_width - pad_mm
    top = content_y + (y1 / max(1, image_height)) * content_height - pad_mm
    right = content_x + (x2 / max(1, image_width)) * content_width + pad_mm
    bottom = content_y + (y2 / max(1, image_height)) * content_height + pad_mm
    def axis(start: float, end: float, limit: float) -> tuple[float, float]:
        # Place the 1 mm minimum inward and quantize both edges on one grid.
        # Independent rounding of the position and extent can overrun the label.
        last = math.floor(limit * 10 + 1e-9)
        if last < 10:
            raise ValueError("라벨 가로와 세로는 각각 1 mm 이상이어야 합니다.")
        first = max(0, min(last - 10, round(start * 10)))
        stop = max(first + 10, min(last, round(end * 10)))
        return first / 10, (stop - first) / 10

    x, width = axis(left, right, label_width)
    y, height = axis(top, bottom, label_height)
    return x, y, width, height


def _pixel_position_to_label_mm(
    x: int,
    y: int,
    image_size: tuple[int, int],
    label: dict[str, object],
) -> tuple[float, float]:
    image_width, image_height = image_size
    label_width = float(label.get("width_mm", DEFAULT_LABEL_WIDTH_MM))
    label_height = float(label.get("height_mm", DEFAULT_LABEL_HEIGHT_MM))
    content_x, content_y, content_width, content_height = _image_content_box_mm(image_size, label)
    x_mm = content_x + (x / max(1, image_width)) * content_width
    y_mm = content_y + (y / max(1, image_height)) * content_height
    return max(0.0, min(label_width, x_mm)), max(0.0, min(label_height, y_mm))


def _boxes_overlap(first: tuple[int, int, int, int], second: tuple[int, int, int, int], *, pad: int = 0) -> bool:
    return not (
        first[2] + pad <= second[0]
        or second[2] + pad <= first[0]
        or first[3] + pad <= second[1]
        or second[3] + pad <= first[1]
    )


def _scale_pixel_box(box: tuple[int, int, int, int], from_size: tuple[int, int], to_size: tuple[int, int]) -> tuple[int, int, int, int]:
    from_width, from_height = from_size
    to_width, to_height = to_size
    return (
        max(0, round(box[0] / max(1, from_width) * to_width)),
        max(0, round(box[1] / max(1, from_height) * to_height)),
        min(to_width, round(box[2] / max(1, from_width) * to_width)),
        min(to_height, round(box[3] / max(1, from_height) * to_height)),
    )


def _element_label_box(element: dict[str, object]) -> tuple[float, float, float, float]:
    x = float(element.get("x", 0))
    y = float(element.get("y", 0))
    width = float(element.get("width", 0))
    height = float(element.get("height", 0))
    return x, y, x + width, y + height


def _label_boxes_overlap(first: tuple[float, float, float, float], second: tuple[float, float, float, float], *, pad_mm: float = 0.0) -> bool:
    return not (
        first[2] + pad_mm <= second[0]
        or second[2] + pad_mm <= first[0]
        or first[3] + pad_mm <= second[1]
        or second[3] + pad_mm <= first[1]
    )


def _append_non_overlapping_elements(
    target: list[dict[str, object]],
    candidates: list[dict[str, object]],
    *,
    pad_mm: float = 0.2,
) -> None:
    for candidate in candidates:
        candidate_type = str(candidate.get("type", ""))
        candidate_box = _element_label_box(candidate)
        duplicate = False
        for existing_index, existing in enumerate(target):
            if str(existing.get("type", "")) != candidate_type:
                continue
            existing_box = _element_label_box(existing)
            if not _label_boxes_overlap(candidate_box, existing_box, pad_mm=pad_mm):
                continue
            if candidate_type in TEXT_ELEMENT_TYPES:
                candidate_center_y = (candidate_box[1] + candidate_box[3]) / 2
                existing_center_y = (existing_box[1] + existing_box[3]) / 2
                row_tolerance = max(0.8, min(candidate_box[3] - candidate_box[1], existing_box[3] - existing_box[1]) * 0.55)
                if abs(candidate_center_y - existing_center_y) > row_tolerance:
                    continue
                candidate_text = str(candidate.get("text", "")).strip()
                existing_text = str(existing.get("text", "")).strip()
                candidate_width = candidate_box[2] - candidate_box[0]
                existing_width = existing_box[2] - existing_box[0]
                same_text_family = (
                    candidate_text == existing_text
                    or (existing_text and existing_text in candidate_text)
                    or (candidate_text and candidate_text in existing_text)
                )
                if same_text_family and candidate_width > existing_width + 1.0:
                    target[existing_index] = candidate
            duplicate = True
            break
        if duplicate:
            continue
        target.append(candidate)


def _barcode_type_from_zxing_format(format_value: object) -> str:
    normalized = str(format_value).replace("_", " ").replace("-", " ").lower()
    if "micro" in normalized and "qr" in normalized:
        return "microqr"
    if "qr" in normalized:
        return "qr"
    if "data" in normalized and "matrix" in normalized:
        return "datamatrix"
    if "micro" in normalized and "pdf" in normalized:
        return "micropdf417"
    if "pdf" in normalized:
        return "pdf417"
    if "aztec" in normalized:
        return "aztec"
    if "maxi" in normalized:
        return "maxicode"
    if "39" in normalized:
        return "code39"
    if "13" in normalized and "ean" in normalized:
        return "ean13"
    if "8" in normalized and "ean" in normalized:
        return "ean8"
    if "upc" in normalized and "a" in normalized:
        return "upca"
    if "itf" in normalized or "interleaved" in normalized:
        return "itf"
    if "codabar" in normalized:
        return "codabar"
    return "code128"


def _zxing_position_box(result: object, image_size: tuple[int, int]) -> tuple[int, int, int, int] | None:
    position = getattr(result, "position", None)
    if position is None:
        return None
    points = [getattr(position, name, None) for name in ("top_left", "top_right", "bottom_left", "bottom_right")]
    if any(point is None for point in points):
        return None
    xs = [int(getattr(point, "x", 0)) for point in points]
    ys = [int(getattr(point, "y", 0)) for point in points]
    width, height = image_size
    return (
        max(0, min(xs)),
        max(0, min(ys)),
        min(width, max(xs) + 1),
        min(height, max(ys) + 1),
    )


def _decoded_barcode_elements_from_image(
    image: Image.Image,
    label: dict[str, object],
    *,
    max_elements: int = 8,
) -> tuple[list[dict[str, object]], list[tuple[int, int, int, int]]]:
    try:
        decoded = zxingcpp.read_barcodes(image.convert("RGB"))
    except Exception:
        decoded = []
    elements: list[dict[str, object]] = []
    boxes: list[tuple[int, int, int, int]] = []
    from .label_scan import split_rows
    hits = ((result, _zxing_position_box(result, image.size)) for result in decoded)
    for result, box in split_rows(image.convert("L"), hits):
        if len(elements) >= max_elements:
            break
        text = str(getattr(result, "text", "") or "")
        identifier = str(getattr(result, "symbology_identifier", "") or "")
        raw_bytes = bytes(getattr(result, "bytes", b""))
        # Human-readable display text can spell control characters as <RS>, <GS>, etc.
        if (identifier not in {"]C1", "]d2", "]Q3"} and raw_bytes.isascii()
                and any(c < 32 or c == 127 for c in raw_bytes)):
            text = raw_bytes.decode("ascii")
        if not text.strip() or "\0" in text or "{{" in text or "}}" in text:
            continue
        if box is None:
            continue
        if any(_boxes_overlap(box, existing, pad=3) for existing in boxes):
            continue
        x_mm, y_mm, w_mm, h_mm = _pixel_box_to_label_mm(box, image.size, label, pad_mm=0.8)
        barcode_type = _barcode_type_from_zxing_format(getattr(result, "format", ""))
        if identifier in {"]C1", "]d2", "]Q3"}:
            barcode_type = {"code128":"gs1_128", "datamatrix":"gs1_datamatrix", "qr":"gs1_qr"}.get(barcode_type, barcode_type)
        element = _element("barcode", text, x_mm, y_mm, w_mm, h_mm, font_size=8, align="center", barcode_type=barcode_type)
        element["barcode_recognition"] = {"aim":identifier,"raw_hex":raw_bytes.hex(),
                                          "content_type":str(getattr(result,"content_type",""))}
        if barcode_type in GS1_TYPES:
            try:
                parsed = parse_gs1(raw_bytes.decode("ascii") if raw_bytes else text)
                element["gs1_elements"] = [{"ai":x.ai,"value":x.value,"source_field":""} for x in parsed]
                element["text"] = build_gs1(parsed).hri
            except (ValueError, UnicodeError) as exc:
                element["review_source"] = "barcode"
                element["review_confirmed"] = False
                element["recognition_error"] = str(exc)
        elements.append(element)
        boxes.append(box)
    return elements, boxes


def _probable_1d_barcode_elements_from_analysis(
    analysis: Image.Image,
    label: dict[str, object],
    *,
    exclude_pixel_boxes: tuple[tuple[int, int, int, int], ...] = (),
    max_elements: int = 12,
) -> tuple[list[dict[str, object]], list[tuple[int, int, int, int]]]:
    width_px, height_px = analysis.size
    pixels = analysis.load()
    threshold = 160
    rows: list[tuple[int, int, int]] = []
    for y in range(height_px):
        dark_positions: list[int] = []
        previous_dark = False
        transitions = 0
        for x in range(width_px):
            is_dark = pixels[x, y] <= threshold
            if x > 0 and is_dark != previous_dark:
                transitions += 1
            previous_dark = is_dark
            if is_dark:
                dark_positions.append(x)
        if not dark_positions:
            continue
        x1, x2 = min(dark_positions), max(dark_positions) + 1
        span = x2 - x1
        if span < width_px * 0.15:
            continue
        dark_ratio = len(dark_positions) / max(1, span)
        if 0.06 <= dark_ratio <= 0.88 and transitions >= max(12, round(span * 0.04)):
            rows.append((y, x1, x2))
    boxes: list[tuple[int, int, int, int]] = []
    if rows:
        group_start, span_start, span_end = rows[0]
        previous = group_start
        for y, row_start, row_end in rows[1:]:
            if y <= previous + 1:
                previous = y
                span_start = min(span_start, row_start)
                span_end = max(span_end, row_end)
                continue
            boxes.append((span_start, group_start, span_end, previous + 1))
            group_start = previous = y
            span_start = row_start
            span_end = row_end
        boxes.append((span_start, group_start, span_end, previous + 1))

    elements: list[dict[str, object]] = []
    accepted_boxes: list[tuple[int, int, int, int]] = []
    for row_box in boxes:
        for box in _barcode_column_boxes(row_box, pixels, analysis.size, threshold=threshold):
            if len(elements) >= max_elements:
                break
            if any(_boxes_overlap(box, excluded, pad=4) for excluded in exclude_pixel_boxes):
                continue
            if any(_boxes_overlap(box, accepted, pad=4) for accepted in accepted_boxes):
                continue
            x_mm, y_mm, w_mm, h_mm = _pixel_box_to_label_mm(box, analysis.size, label, pad_mm=0.5)
            element = _element("barcode", BARCODE_FALLBACK_VALUE, x_mm, y_mm, w_mm, h_mm, font_size=8, align="center", barcode_type="code128")
            _barcode_options(element)["human_readable"] = False
            elements.append(element)
            accepted_boxes.append(box)
        if len(elements) >= max_elements:
            break
    return elements, accepted_boxes


def _barcode_column_boxes(
    row_box: tuple[int, int, int, int],
    pixels: object,
    image_size: tuple[int, int],
    *,
    threshold: int,
) -> list[tuple[int, int, int, int]]:
    width_px, height_px = image_size
    x1, y1, x2, y2 = row_box
    row_height = max(1, y2 - y1)
    if row_height < max(2, round(height_px * 0.006)):
        return []

    strong_columns: list[int] = []
    for x in range(max(0, x1), min(width_px, x2)):
        column_dark = sum(1 for y in range(y1, y2) if pixels[x, y] <= threshold)
        if column_dark >= row_height * 0.65:
            strong_columns.append(x)
    if not strong_columns:
        return []

    raw_runs = _merge_positions_to_ranges(strong_columns, max_gap=max(4, round(row_height * 0.25)))
    raw_runs = [run for run in raw_runs if run[1] - run[0] >= max(5, round(row_height * 0.3))]
    raw_runs = [
        run
        for run in raw_runs
        if not ((run[0] <= 2 or run[1] >= width_px - 2) and run[1] - run[0] < max(12, row_height))
    ]
    runs = _merge_ranges(raw_runs, max_gap=max(10, round(width_px * 0.045)))
    boxes: list[tuple[int, int, int, int]] = []
    for run_start, run_end in runs:
        box = (
            max(0, run_start - 2),
            max(0, y1 - 1),
            min(width_px, run_end + 2),
            min(height_px, y2 + 1),
        )
        if _looks_like_1d_barcode_box(box, pixels, image_size, threshold=threshold):
            boxes.append(box)
    return boxes


def _merge_positions_to_ranges(positions: list[int], *, max_gap: int) -> list[tuple[int, int]]:
    if not positions:
        return []
    ranges: list[tuple[int, int]] = []
    start = previous = positions[0]
    for position in positions[1:]:
        if position <= previous + max_gap:
            previous = position
            continue
        ranges.append((start, previous + 1))
        start = previous = position
    ranges.append((start, previous + 1))
    return ranges


def _merge_ranges(ranges: list[tuple[int, int]], *, max_gap: int) -> list[tuple[int, int]]:
    if not ranges:
        return []
    merged: list[tuple[int, int]] = []
    start, end = ranges[0]
    for range_start, range_end in ranges[1:]:
        if range_start <= end + max_gap:
            end = max(end, range_end)
            continue
        merged.append((start, end))
        start, end = range_start, range_end
    merged.append((start, end))
    return merged


def _looks_like_1d_barcode_box(
    box: tuple[int, int, int, int],
    pixels: object,
    image_size: tuple[int, int],
    *,
    threshold: int,
) -> bool:
    width_px, height_px = image_size
    x1, y1, x2, y2 = box
    box_width = x2 - x1
    box_height = y2 - y1
    if box_width < max(28, round(width_px * 0.13)):
        return False
    if box_height < max(4, round(height_px * 0.012)):
        return False

    dark_pixels = 0
    transitions = 0
    strong_columns = 0
    for x in range(x1, x2):
        column_dark = 0
        previous_dark = False
        for y in range(y1, y2):
            is_dark = pixels[x, y] <= threshold
            if y > y1 and is_dark != previous_dark:
                transitions += 1
            previous_dark = is_dark
            if is_dark:
                dark_pixels += 1
                column_dark += 1
        if column_dark >= box_height * 0.65:
            strong_columns += 1
    area = max(1, box_width * box_height)
    dark_ratio = dark_pixels / area
    return 0.12 <= dark_ratio <= 0.88 and strong_columns >= box_width * 0.16 and transitions >= max(8, round(box_width * 0.035))


def _resolve_tesseract_executable(base_dir: Path | None = None) -> Path | None:
    if getattr(sys, "frozen", False) and release_channel(executable_dir()):
        engine = executable_dir() / OCR_ENGINE_DIR / "tesseract.exe"
        return engine if engine.is_file() else None
    candidates: list[Path] = []
    for env_name in OCR_TESSERACT_ENV_VARS:
        raw_value = os.environ.get(env_name, "").strip()
        if raw_value:
            candidates.append(Path(raw_value))
    # Existing installations may have an older OCR copy in writable customer data.
    for root in (executable_dir(), pyinstaller_bundle_dir(), base_dir):
        if root is None:
            continue
        candidates.extend(
            [
                root / OCR_ENGINE_DIR / "tesseract.exe",
                root / "tesseract" / "tesseract.exe",
            ]
        )
    path_value = shutil.which("tesseract") or shutil.which("tesseract.exe")
    if path_value:
        candidates.append(Path(path_value))
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _tesseract_data_dir(tesseract_exe: Path, base_dir: Path | None = None) -> Path | None:
    if getattr(sys, "frozen", False) and release_channel(executable_dir()):
        return executable_dir() / OCR_ENGINE_DIR / "tessdata"
    candidates = [
        tesseract_exe.parent / "tessdata",
        tesseract_exe.parent.parent / "tessdata",
        executable_dir() / OCR_ENGINE_DIR / "tessdata",
    ]
    bundle_dir = pyinstaller_bundle_dir()
    if bundle_dir is not None:
        candidates.append(bundle_dir / OCR_ENGINE_DIR / "tessdata")
    if base_dir is not None:
        candidates.append(base_dir / OCR_ENGINE_DIR / "tessdata")
    existing = [path for path in candidates if path.is_dir()]
    selected = _OCR_LANGUAGE.get()
    if selected:
        for path in existing:
            if all((path / f"{lang}.traineddata").is_file() for lang in selected.split("+")):
                return path
    return existing[0] if existing else None


DEFAULT_OCR_LABEL = "한국어"
DEFAULT_OCR_LANGUAGE = "kor+eng"
_OCR_LANGUAGE = ContextVar("designer_ocr_language", default=DEFAULT_OCR_LANGUAGE)
from . import multilingual as ml
from . import ocr_rules
OCR_LANGUAGE_OPTIONS = ml.LANGUAGES
_OCR_CJK_FONTS = {
    "jpn": "Noto Sans CJK JP", "chi_sim": "Noto Sans CJK SC", "chi_tra": "Noto Sans CJK TC",
}


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[぀-ヿ㐀-鿿豈-﫿]", text))


def _prefer_ocr_text() -> bool:
    language = _OCR_LANGUAGE.get()
    return language not in ("kor+eng", "eng")


def _has_cyrillic(text: str) -> bool:
    return bool(re.search(r"[Ѐ-ԯ]", text))


def _tesseract_language(tessdata_dir: Path | None) -> str:
    selected = _OCR_LANGUAGE.get()
    if tessdata_dir is not None:
        missing = [lang for lang in selected.split("+")
                   if not (tessdata_dir / f"{lang}.traineddata").is_file()]
        if missing:
            raise ValueError("OCR 언어 파일이 없습니다: " + ", ".join(missing))
    return selected


def _prepare_ocr_image(image: Image.Image) -> Image.Image:
    from .ocr_orientation import clean_analysis_grid
    source = _design_image_on_white(image)
    text_first = _prefer_ocr_text()
    prepared = ImageOps.grayscale(source) if text_first else clean_analysis_grid(source)
    if prepared.width < 900:
        scale = max(2, min(5, round(900 / max(1, prepared.width))))
        prepared = prepared.resize((prepared.width * scale, prepared.height * scale), Image.Resampling.LANCZOS)
    prepared = ImageOps.autocontrast(prepared)
    return prepared if text_first else prepared.point(lambda value: 0 if value < 180 else 255)


def _ocr_temp_dir(base_dir: Path | None = None) -> Path | None:
    if base_dir is not None:
        candidate = base_dir / "tmp"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except OSError:
            pass
    return None


def _clean_ocr_text(text: str) -> str | None:
    cleaned = " ".join(part.strip() for part in text.replace("\ufeff", "").split() if part.strip())
    return cleaned or None


def _run_tesseract_stdout(
    image: Image.Image,
    *,
    base_dir: Path | None,
    args: list[str],
    timeout_seconds: int = 12,
    prepared_input: bool = False,
) -> tuple[str, tuple[int, int]] | None:
    tesseract_exe = _resolve_tesseract_executable(base_dir)
    if tesseract_exe is None:
        return None
    tessdata_dir = _tesseract_data_dir(tesseract_exe, base_dir)
    language = _tesseract_language(tessdata_dir)
    prepared = image if prepared_input else _prepare_ocr_image(image)
    try:
        image_stream = io.BytesIO()
        prepared.save(image_stream, format="PNG")
        env = dict(os.environ)
        command = [str(tesseract_exe.resolve()), "stdin", "stdout", "-l", language]
        if tessdata_dir is not None:
            env["TESSDATA_PREFIX"] = "."
            command.extend(["--tessdata-dir", "."])
        # Set TSV output directly so standalone language packs also work.
        if args and args[-1] == "tsv":
            command.extend([*args[:-1], "-c", "tessedit_create_tsv=1"])
        else:
            command.extend(args)
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0
        result = subprocess.run(
            command,
            input=image_stream.getvalue(),
            capture_output=True,
            timeout=timeout_seconds,
            cwd=tessdata_dir,
            env=env,
            creationflags=creationflags,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.decode("utf-8", errors="replace"), prepared.size


def _ocr_text_from_box(image: Image.Image, *, base_dir: Path | None = None, psm: str = "7") -> str | None:
    result = _run_tesseract_stdout(image, base_dir=base_dir, args=["--psm", psm], timeout_seconds=8)
    if result is None:
        return None
    output, _size = result
    return _clean_ocr_text(output)


def _ocr_tsv_text_elements_from_image(
    image: Image.Image,
    label: dict[str, object],
    *,
    base_dir: Path | None = None,
    exclude_pixel_boxes: tuple[tuple[int, int, int, int], ...] = (),
    max_elements: int = 40,
) -> list[dict[str, object]]:
    text_first = _prefer_ocr_text()
    result = _run_tesseract_stdout(image, base_dir=base_dir, args=["--psm", "6", "tsv"],
                                  timeout_seconds=35 if text_first else 15)
    if result is None:
        return []
    output, ocr_size = result
    scaled_excludes = tuple(_scale_pixel_box(box, image.size, ocr_size) for box in exclude_pixel_boxes)
    grouped: dict[tuple[str, str, str], list[dict[str, object]]] = {}
    lines = [line for line in output.splitlines() if line.strip()]
    if len(lines) < 2:
        return []
    header = lines[0].split("\t")
    for raw_line in lines[1:]:
        columns = raw_line.split("\t")
        if len(columns) < len(header):
            columns.extend([""] * (len(header) - len(columns)))
        row = dict(zip(header, columns))
        if row.get("level") != "5":
            continue
        text = str(row.get("text", "")).strip()
        if not text:
            continue
        try:
            confidence = float(row.get("conf", "-1"))
            left = int(float(row.get("left", "0")))
            top = int(float(row.get("top", "0")))
            width = int(float(row.get("width", "0")))
            height = int(float(row.get("height", "0")))
        except ValueError:
            continue
        if width <= 0 or height <= 0:
            continue
        # Retain uncertain words in a line with trusted neighbours for review.
        # Dropping just the low-confidence part of a date or lot can change its meaning.
        if not 0 <= confidence <= 100:
            continue
        key = (row.get("block_num", "0"), row.get("par_num", "0"), row.get("line_num", "0"))
        grouped.setdefault(key, []).append({"text": text, "left": left, "top": top, "right": left + width,
                                             "bottom": top + height, "confidence": confidence})

    elements: list[dict[str, object]] = []
    # A second OCR pass is optional. Bound latency even for dense multilingual artwork.
    if len(grouped) == 1 and not scaled_excludes:
        from .ocr_line import check_word
        for word in next(iter(grouped.values()))[:12]:
            bounds = tuple(int(word[k]) for k in ("left", "top", "right", "bottom"))
            checked = check_word(image, bounds, ocr_size, str(word["text"]), base_dir)
            if checked != word["text"]:
                word["text"] = checked
                word["confidence"] = min(60, word["confidence"])
    russian_checks = 2 if _OCR_LANGUAGE.get() == "eng+rus" else 0
    for words in grouped.values():
        if not any(float(word["confidence"]) >= 35 for word in words):
            continue
        if len(elements) >= max_elements:
            break
        rtl = any(re.search(r"[֐-ࣿ]", str(word["text"])) for word in words)
        if not rtl:
            words = sorted(words, key=lambda word: int(word["left"]))
        x1 = min(int(word["left"]) for word in words)
        y1 = min(int(word["top"]) for word in words)
        x2 = max(int(word["right"]) for word in words)
        y2 = max(int(word["bottom"]) for word in words)
        box = (x1, y1, x2, y2)
        if any(_boxes_overlap(box, excluded, pad=4) for excluded in scaled_excludes):
            continue
        text = (" ".join(str(w["text"]) for w in words) if rtl else
                _join_ocr_words(words, image=image, ocr_size=ocr_size))
        if not text:
            continue
        # Never apply a barcode spelling heuristic (O -> 0, 6 -> G, taking
        # just the first word, etc.) to a product name, address or identifier.
        # Decoding and inference for barcode objects remain separate.
        text = _clean_ocr_text(text)
        if not text:
            continue
        if not _is_meaningful_design_text(text) and not (text_first and any(c.isalnum() for c in text)):
            continue
        x_mm, y_mm, w_mm, h_mm = _pixel_box_to_label_mm(box, ocr_size, label, pad_mm=0.08 if text_first else 0.4)
        font_size = max(6, min(48, round(h_mm * 1.75)))
        line = _element("text", text, x_mm, y_mm, w_mm, h_mm, font_size=font_size, align="left")
        line["ocr_min_confidence"] = int(min(float(word["confidence"]) for word in words))
        line["ocr_source_region"] = [
            max(0, min(1, value / span)) for value, span in zip(box, (*ocr_size, *ocr_size))
        ]
        line["ocr_language"] = _OCR_LANGUAGE.get()
        if ml.AUTO_ACTIVE.get():
            from .ocr_review import line_detail
            crop = line_detail(image, line["ocr_source_region"])
            other = ml.select_region(crop, base_dir, _OCR_LANGUAGE.get())
            if other != _OCR_LANGUAGE.get():
                proposal = ml.line_read(crop, base_dir, other)
                if proposal and proposal != text:
                    line["ocr_min_confidence"] = 0
                    line["region_candidate"] = (other, proposal)
        if russian_checks and any(ambiguous_words(text)):
            russian_checks -= 1
            a, b, c, d = _scale_pixel_box(box, ocr_size, image.size)
            margin = max(2, round((d-b) * .2))
            crop = image.crop((max(0, a-margin), max(0, b-margin),
                               min(image.width, c+margin), min(image.height, d+margin)))
            lang_token = _OCR_LANGUAGE.set("rus")
            try:
                solo = _run_tesseract_stdout(crop, base_dir=base_dir, args=["--psm", "7"], timeout_seconds=4)
            finally:
                _OCR_LANGUAGE.reset(lang_token)
            alternative = _clean_ocr_text(solo[0]) if solo else None
            if second_reading(text, alternative):
                line["ocr_alternative"] = alternative
        elements.append(line)
    return elements


def _visible_word_space(image: Image.Image | None, ocr_size: tuple[int, int] | None,
                        previous: dict[str, object], word: dict[str, object], height: int) -> bool | None:
    """Check ink near a CJK boundary instead of trusting overlapping TSV rectangles."""
    if image is None or not ocr_size:
        return None
    sx, sy = image.width / ocr_size[0], image.height / ocr_size[1]
    midpoint = (int(previous["right"]) + int(word["left"])) * sx / 2
    radius = max(3, round(height * sx * .54))
    x1, x2 = max(0, round(midpoint)-radius), min(image.width, round(midpoint)+radius+1)
    top = max(0, round(min(int(previous["top"]), int(word["top"])) * sy))
    bottom = min(image.height, round(max(int(previous["bottom"]), int(word["bottom"])) * sy))
    if x2 - x1 < 8 or bottom - top < 8:
        return None
    ink = image.crop((x1, top, x2, bottom)).convert("L").point(lambda p: 255 if p < 170 else 0)
    columns = bytes(ink.getprojection()[0]).strip(b"\0")
    if not columns or b"\0" not in columns:
        return None
    return max(len(gap) for gap in columns.split(b"\1")) >= height * sx * 0.30


def _join_ocr_words(words: list[dict[str, object]], *, image: Image.Image | None = None,
                    ocr_size: tuple[int, int] | None = None) -> str:
    parts: list[str] = []
    previous: dict[str, object] | None = None
    for word in words:
        text = str(word.get("text", "")).strip()
        if not text:
            continue
        if previous is not None:
            gap = int(word["left"]) - int(previous["right"])
            height = max(1, min(int(previous["bottom"]) - int(previous["top"]),
                                int(word["bottom"]) - int(word["top"])))
            previous_text = str(previous.get("text", ""))
            # TSV word boxes can overlap within a CJK word. Latin and
            # Cyrillic tokens, by contrast, usually represent entire words.
            prev_end, next_start = previous_text[-1], text[0]
            mixed_cjk = _has_cjk(prev_end) != _has_cjk(next_start)
            if _has_cjk(prev_end) or _has_cjk(next_start):
                separate = gap > height * 0.65
                if mixed_cjk and prev_end.isalnum() and next_start.isalnum() and not separate:
                    separate = _visible_word_space(image, ocr_size, previous, word, height) is not False
            elif _contains_hangul(prev_end) or _contains_hangul(next_start):
                separate = gap >= height * 0.24
                if 0 <= gap < height * 0.80:
                    visible = _visible_word_space(image, ocr_size, previous, word, height)
                    if visible is not None:
                        separate = visible
            else:
                separate = gap >= height * 0.13 or (_has_cyrillic(previous_text + text) and gap > 0)
            if separate and next_start not in ",.;:!?%)]}、。！？，：" and prev_end not in "([{":
                parts.append(" ")
        parts.append(text)
        previous = word
    return _clean_ocr_text("".join(parts)) or ""


def _better_ocr_line_text(image: Image.Image, box: tuple[int, int, int, int], current_text: str, *, base_dir: Path | None = None) -> str:
    x1, y1, x2, y2 = box
    pad_x = max(8, round((x2 - x1) * 0.12))
    pad_y = max(5, round((y2 - y1) * 0.6))
    crop = image.crop(
        (
            max(0, x1 - pad_x),
            max(0, y1 - pad_y),
            min(image.width, x2 + pad_x),
            min(image.height, y2 + pad_y),
        )
    )
    crop = ImageOps.expand(crop, border=20, fill="white")
    variants = [current_text]
    for psm in ("13", "7"):
        refined = _ocr_text_from_box(crop, base_dir=base_dir, psm=psm)
        if refined:
            variants.append(refined)
    return max(variants, key=lambda value: (_barcode_candidate_score(value), len(value)))


def _clean_design_ocr_line_text(text: str) -> str:
    cleaned = _clean_ocr_text(text.replace("：", ":")) or ""
    if not cleaned:
        return ""
    if _has_cyrillic(cleaned) or _has_cjk(cleaned):
        return cleaned
    cleaned = re.sub(r"^[\|\]\[!Iil1]+(?=\s*[\uac00-\ud7a3A-Za-z])", "", cleaned).strip()
    cleaned = re.sub(r"\bP\s*O\s*N\s*O\b", "PO NO", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bI\s*P\s*O\s*N\s*O\b", "PO NO", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^O\s+NO\b", "PO NO", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bPONO\b", "PO NO", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bKEY\s*N\s*O\b", "KEY NO", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bKEYNO\b", "KEY NO", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^수\s*2\s*:", "수량 :", cleaned)
    cleaned = re.sub(r"^수\s*량\s*:", "수량 :", cleaned)
    cleaned = re.sub(r"^제\s*조\s*일\s*자\s*:", "제조일자 :", cleaned)
    cleaned = re.sub(r"^유\s*효\s*기\s*간\s*:", "유효기간 :", cleaned)
    cleaned = re.sub(r"^품\s*명\s*:", "품명 :", cleaned)
    cleaned = re.sub(r"^모\s*델\s*명\s*:", "모델명 :", cleaned)
    if ":" not in cleaned and _contains_hangul(cleaned):
        return cleaned
    value = _barcode_value_candidate_from_text(cleaned)
    if ":" in cleaned and value:
        prefix = cleaned.split(":", 1)[0].strip()
        return f"{prefix} : {value}"
    if ":" not in cleaned and value and _barcode_candidate_score(value) >= max(4, _barcode_candidate_score(cleaned) - 2):
        return value
    return cleaned


def _barcode_candidate_score(text: str) -> int:
    value = _barcode_value_candidate_from_text(text)
    if not value:
        return 0
    score = sum(1 for char in value if char.isascii() and char.isalnum())
    if any(char.isalpha() for char in value) and any(char.isdigit() for char in value):
        score += 3
    return score


def _barcode_value_candidate_from_text(text: str) -> str | None:
    cleaned = _clean_ocr_text(text.replace("：", ":")) or ""
    if not cleaned:
        return None
    source = cleaned.split(":", 1)[1] if ":" in cleaned else cleaned
    match = BARCODE_VALUE_RE.search(source)
    if match is None:
        return None
    value = _normalize_ocr_barcode_value(match.group(0))
    if not value or not any(char.isascii() and char.isalnum() for char in value):
        return None
    return value


def _normalize_ocr_barcode_value(value: str) -> str:
    cleaned = "".join(char for char in value.strip() if char.isascii() and (char.isalnum() or char in "._/-"))
    if not cleaned:
        return ""
    if re.match(r"[36]\d{2,}[A-Z]", cleaned):
        cleaned = "G" + cleaned[1:]
    if any(char.isalpha() for char in cleaned) and any(char.isdigit() for char in cleaned):
        chars = list(cleaned)
        for index, char in enumerate(chars):
            previous = cleaned[index - 1] if index > 0 else ""
            following = cleaned[index + 1] if index + 1 < len(cleaned) else ""
            if char == "O" and (previous.isdigit() or following.isdigit() or (previous in {"L", "I"} and following in {"O", "0"})):
                chars[index] = "0"
        cleaned = "".join(chars)
    return cleaned


def _apply_inferred_barcode_values(barcode_elements: list[dict[str, object]], text_elements: list[dict[str, object]]) -> None:
    targets = [element for element in barcode_elements if str(element.get("text", "")) == BARCODE_FALLBACK_VALUE]
    if not targets:
        return
    candidates: list[tuple[float, float, str]] = []
    for element in text_elements:
        value = _barcode_value_candidate_from_text(str(element.get("text", "")))
        if not value:
            continue
        if _barcode_candidate_score(value) < 4:
            continue
        center_y = float(element.get("y", 0)) + (float(element.get("height", 1)) / 2)
        x = float(element.get("x", 0))
        candidates.append((center_y, x, value))
    if not candidates:
        return

    sorted_targets = sorted(targets, key=lambda element: (float(element.get("y", 0)) + (float(element.get("height", 1)) / 2), float(element.get("x", 0))))
    sorted_candidates = sorted(candidates, key=lambda candidate: (candidate[0], candidate[1]))
    if len(sorted_candidates) >= len(sorted_targets):
        for element, candidate in zip(sorted_targets, sorted_candidates):
            element["text"] = candidate[2]
        return

    used_indexes: set[int] = set()
    for element in sorted_targets:
        center_y = float(element.get("y", 0)) + (float(element.get("height", 1)) / 2)
        best_index: int | None = None
        best_distance: float | None = None
        for index, candidate in enumerate(sorted_candidates):
            if index in used_indexes:
                continue
            distance = abs(candidate[0] - center_y)
            if best_distance is None or distance < best_distance:
                best_index = index
                best_distance = distance
        if best_index is None:
            continue
        used_indexes.add(best_index)
        element["text"] = sorted_candidates[best_index][2]


def _fit_text_elements_around_barcodes(text_elements: list[dict[str, object]], barcode_elements: list[dict[str, object]]) -> None:
    for text_element in text_elements:
        text_x = float(text_element.get("x", 0))
        text_y = float(text_element.get("y", 0))
        text_w = float(text_element.get("width", 1))
        text_h = float(text_element.get("height", 1))
        text_center_y = text_y + (text_h / 2)
        row_barcodes = []
        for barcode_element in barcode_elements:
            barcode_x = float(barcode_element.get("x", 0))
            barcode_y = float(barcode_element.get("y", 0))
            barcode_h = float(barcode_element.get("height", 1))
            barcode_center_y = barcode_y + (barcode_h / 2)
            if barcode_x <= text_x + max(4.0, text_w * 0.25):
                continue
            if abs(barcode_center_y - text_center_y) <= max(text_h, barcode_h) * 0.8:
                row_barcodes.append(barcode_element)
        if not row_barcodes:
            continue
        first_barcode_x = min(float(element.get("x", 0)) for element in row_barcodes)
        fitted_width = max(1.0, first_barcode_x - text_x - 1.0)
        if fitted_width < text_w:
            text_element["width"] = round(fitted_width, 1)


def _contains_hangul(value: str) -> bool:
    return any("\uac00" <= char <= "\ud7a3" for char in value)


def _contains_ascii_alnum(value: str) -> bool:
    return any(char.isascii() and char.isalnum() for char in value)


def _text_elements_from_analysis(
    analysis: Image.Image,
    label: dict[str, object],
    *,
    exclude_pixel_boxes: tuple[tuple[int, int, int, int], ...] = (),
    max_elements: int = 40,
    base_dir: Path | None = None,
) -> list[dict[str, object]]:
    width_px, height_px = analysis.size
    pixels = analysis.load()
    threshold = 170
    rows: list[tuple[int, int, int]] = []
    for y in range(height_px):
        dark_positions = [x for x in range(width_px) if pixels[x, y] <= threshold]
        if len(dark_positions) < 2:
            continue
        x1, x2 = min(dark_positions), max(dark_positions) + 1
        span = x2 - x1
        if span < width_px * 0.025 or len(dark_positions) > width_px * 0.72:
            continue
        rows.append((y, x1, x2))
    if not rows:
        return []

    boxes: list[tuple[int, int, int, int]] = []
    group_start, span_start, span_end = rows[0]
    previous = group_start
    for y, row_start, row_end in rows[1:]:
        if y <= previous + 2:
            previous = y
            span_start = min(span_start, row_start)
            span_end = max(span_end, row_end)
            continue
        boxes.append((span_start, group_start, span_end, previous + 1))
        group_start = previous = y
        span_start = row_start
        span_end = row_end
    boxes.append((span_start, group_start, span_end, previous + 1))

    elements: list[dict[str, object]] = []
    for box in boxes:
        if len(elements) >= max_elements:
            break
        box_width = box[2] - box[0]
        box_height = box[3] - box[1]
        if box_width < width_px * 0.04:
            continue
        if box_height < max(4, round(height_px * 0.012)) or box_height > height_px * 0.28:
            continue
        if any(_boxes_overlap(box, excluded, pad=5) for excluded in exclude_pixel_boxes):
            continue
        x_mm, y_mm, w_mm, h_mm = _pixel_box_to_label_mm(box, analysis.size, label, pad_mm=0.4)
        crop = analysis.crop((box[0], box[1], box[2], box[3]))
        text = _ocr_text_from_box(crop, base_dir=base_dir) or f"{DESIGN_TEXT_PLACEHOLDER} {len(elements) + 1}"
        text = _clean_design_ocr_line_text(text)
        if not _is_meaningful_design_text(text):
            continue
        font_size = max(6, min(48, round(h_mm * 2.0)))
        elements.append(_element("text", text, x_mm, y_mm, w_mm, h_mm, font_size=font_size, align="left"))
    return elements


def _barcode_row_text_elements_from_image(
    image: Image.Image,
    label: dict[str, object],
    barcode_boxes: tuple[tuple[int, int, int, int], ...],
    *,
    base_dir: Path | None = None,
    max_elements: int = 20,
) -> list[dict[str, object]]:
    if not barcode_boxes:
        return []
    source = image.convert("RGB")
    image_width, image_height = source.size
    elements: list[dict[str, object]] = []
    seen_texts: set[str] = set()
    text_left = max(10, round(image_width * 0.015))

    for box in sorted(barcode_boxes, key=lambda value: ((value[1] + value[3]) / 2, value[0])):
        if len(elements) >= max_elements:
            break
        x1, y1, x2, y2 = box
        box_height = max(1, y2 - y1)
        pad_y = max(4, round(box_height * 0.35))
        crop_boxes: list[tuple[int, int, int, int]] = []
        if x1 > image_width * 0.14:
            crop_boxes.append((text_left, max(0, y1 - pad_y), max(text_left + 1, x1 - 6), min(image_height, y2 + pad_y)))
        above_height = max(12, round(box_height * 2.0))
        crop_boxes.append((text_left, max(0, y1 - above_height), min(image_width, max(x1 - 6, round(image_width * 0.55))), max(1, y1)))

        for crop_box in crop_boxes:
            left, top, right, bottom = crop_box
            if right - left < 16 or bottom - top < 8:
                continue
            crop = source.crop(crop_box)
            text = _ocr_text_from_box(crop, base_dir=base_dir, psm="7") or _ocr_text_from_box(crop, base_dir=base_dir, psm="6")
            text = _clean_design_ocr_line_text(text or "")
            if not text or not _is_meaningful_design_text(text):
                continue
            if text in seen_texts:
                continue
            seen_texts.add(text)
            x_mm, y_mm, w_mm, h_mm = _pixel_box_to_label_mm(crop_box, source.size, label, pad_mm=0.2)
            font_size = max(6, min(48, round(h_mm * 1.45)))
            elements.append(_element("text", text, x_mm, y_mm, w_mm, h_mm, font_size=font_size, align="left"))
            break
    return elements


def _table_grid_from_image(image: Image.Image) -> dict[str, object] | None:
    analysis = _analysis_grayscale_image(image, max_side=1200)
    width_px, height_px = analysis.size
    if width_px < 40 or height_px < 30:
        return None
    pixels = analysis.load()
    threshold = 220
    horizontal = _light_table_axis_lines(
        count=height_px,
        span_count=width_px,
        value_at=lambda index, span: pixels[span, index],
        threshold=threshold,
        min_dark_ratio=0.45,
        min_span_ratio=0.55,
    )
    vertical = _light_table_axis_lines(
        count=width_px,
        span_count=height_px,
        value_at=lambda index, span: pixels[index, span],
        threshold=threshold,
        min_dark_ratio=0.45,
        min_span_ratio=0.55,
    )
    if len(horizontal) < 3 or len(vertical) < 2:
        return None

    h_positions = _axis_centers(horizontal)
    v_positions = _axis_centers(vertical)
    left = min(start for _center, start, _end in horizontal)
    right = max(end for _center, _start, end in horizontal) + 1
    top = min(start for _center, start, _end in vertical)
    bottom = max(end for _center, _start, end in vertical) + 1

    edge_pad_x = max(3, round(width_px * 0.015))
    edge_pad_y = max(3, round(height_px * 0.015))
    if left <= edge_pad_x or (v_positions and v_positions[0] > width_px * 0.08):
        left = 0
    if right >= width_px - edge_pad_x:
        right = width_px
    if top <= edge_pad_y or (h_positions and h_positions[0] > height_px * 0.08):
        top = 0
    if bottom >= height_px - edge_pad_y:
        bottom = height_px

    # A detected outside rule is the table boundary. Do not turn the artwork's
    # white margin into extra rows/columns of OCR cells.
    if len(v_positions) >= 3 and len(h_positions) >= 3:
        left, right = v_positions[0], v_positions[-1]
        top, bottom = h_positions[0], h_positions[-1]
    col_positions = _complete_axis_boundaries(v_positions, left, right, min_gap=max(4, round(width_px * 0.01)))
    row_positions = _complete_axis_boundaries(h_positions, top, bottom, min_gap=max(4, round(height_px * 0.01)))
    if len(row_positions) < 3 or len(col_positions) < 3:
        return None
    if _table_grid_is_probable_barcode_noise(row_positions, col_positions, width_px, height_px):
        return None
    if len(row_positions) > 21:
        row_positions = _thin_axis_positions(row_positions, 21)
    if len(col_positions) > 21:
        col_positions = _thin_axis_positions(col_positions, 21)
    return {
        "image_size": analysis.size,
        "box": (left, top, right, bottom),
        "rows": row_positions,
        "cols": col_positions,
    }


def _light_table_axis_lines(
    *,
    count: int,
    span_count: int,
    value_at,
    threshold: int,
    min_dark_ratio: float,
    min_span_ratio: float,
) -> list[tuple[int, int, int]]:
    candidates: list[tuple[int, int, int]] = []
    for index in range(count):
        dark_positions = [span for span in range(span_count) if value_at(index, span) <= threshold]
        if len(dark_positions) < span_count * min_dark_ratio:
            continue
        longest = run = 0
        previous_dark = -2
        for position in dark_positions:
            run = run + 1 if position == previous_dark + 1 else 1
            longest = max(longest, run)
            previous_dark = position
        if longest < span_count * .35:
            continue
        span_start = min(dark_positions)
        span_end = max(dark_positions)
        if (span_end - span_start + 1) < span_count * min_span_ratio:
            continue
        candidates.append((index, span_start, span_end))
    if not candidates:
        return []

    groups: list[tuple[int, int, int, int]] = []
    group_start, span_start, span_end = candidates[0]
    previous = group_start
    for index, line_start, line_end in candidates[1:]:
        if index <= previous + 2:
            previous = index
            span_start = min(span_start, line_start)
            span_end = max(span_end, line_end)
            continue
        groups.append((group_start, previous, span_start, span_end))
        group_start = previous = index
        span_start = line_start
        span_end = line_end
    groups.append((group_start, previous, span_start, span_end))
    return [(round((start + end) / 2), span_start, span_end) for start, end, span_start, span_end in groups]


def _axis_centers(lines: list[tuple[int, int, int]]) -> list[int]:
    return sorted({center for center, _start, _end in lines})


def _table_grid_is_probable_barcode_noise(rows: list[int], cols: list[int], width_px: int, height_px: int) -> bool:
    row_gaps = [bottom - top for top, bottom in zip(rows, rows[1:])]
    col_gaps = [right - left for left, right in zip(cols, cols[1:])]
    if not row_gaps or not col_gaps:
        return True

    row_small_limit = max(5, round(height_px * 0.04))
    if len(rows) <= 4 and sum(gap <= row_small_limit for gap in row_gaps) >= 2 and max(row_gaps) >= height_px * 0.45:
        return True

    col_small_limit = max(8, round(width_px * 0.035))
    col_large_limit = max(24, round(width_px * 0.12))
    small_cols = sum(gap <= col_small_limit for gap in col_gaps)
    large_cols = sum(gap >= col_large_limit for gap in col_gaps)
    if small_cols >= max(2, len(col_gaps) // 3) and large_cols >= 2:
        return True

    return False


def _complete_axis_boundaries(positions: list[int], start: int, end: int, *, min_gap: int) -> list[int]:
    result = [start]
    for position in sorted(positions):
        if start < position < end and position - result[-1] >= min_gap:
            result.append(position)
    if end - result[-1] < min_gap and len(result) > 1:
        result[-1] = end
    elif end > result[-1]:
        result.append(end)
    return result


def _thin_axis_positions(positions: list[int], limit: int) -> list[int]:
    if len(positions) <= limit:
        return positions
    step = (len(positions) - 1) / max(1, limit - 1)
    thinned = [positions[0]]
    for index in range(1, limit - 1):
        thinned.append(positions[round(index * step)])
    thinned.append(positions[-1])
    return sorted(set(thinned))


def _table_element_from_grid(grid: dict[str, object], label: dict[str, object]) -> dict[str, object] | None:
    image_size = grid.get("image_size")
    rows = grid.get("rows")
    cols = grid.get("cols")
    box = grid.get("box")
    if not isinstance(image_size, tuple) or not isinstance(rows, list) or not isinstance(cols, list) or not isinstance(box, tuple):
        return None
    if len(rows) < 3 or len(cols) < 3:
        return None
    left, top, right, bottom = (int(value) for value in box)
    x1, y1 = _pixel_position_to_label_mm(left, top, image_size, label)
    x2, y2 = _pixel_position_to_label_mm(right, bottom, image_size, label)
    width = round(max(1.0, x2 - x1), 1)
    height = round(max(1.0, y2 - y1), 1)
    element = _element("table", "", round(x1, 1), round(y1, 1), width, height)
    element["table_rows"] = max(1, min(20, len(rows) - 1))
    element["table_cols"] = max(1, min(20, len(cols) - 1))
    element["table_row_positions"] = _axis_ratios([int(value) for value in rows], top, bottom)
    element["table_col_positions"] = _axis_ratios([int(value) for value in cols], left, right)
    element["stroke_width"] = 0.18
    return element


def _axis_ratios(positions: list[int], start: int, end: int) -> list[float]:
    span = max(1, end - start)
    return [round((position - start) / span, 4) for position in positions[1:-1] if start < position < end]


def _table_cell_text_elements_from_image(
    image: Image.Image,
    label: dict[str, object],
    grid: dict[str, object],
    *,
    base_dir: Path | None = None,
    max_elements: int = 80,
) -> list[dict[str, object]]:
    image_size = grid.get("image_size")
    row_positions = grid.get("rows")
    col_positions = grid.get("cols")
    if not isinstance(image_size, tuple) or not isinstance(row_positions, list) or not isinstance(col_positions, list):
        return []
    from .ocr_orientation import clean_analysis_grid
    analysis = _analysis_grayscale_image(clean_analysis_grid(image), max_side=1200)
    pixels = analysis.load()
    source = image.convert("RGB")
    # Imported artwork must be transcribed from pixels, never completed from
    # a hard-coded reference table with superficially similar headings.
    known_table = None
    elements: list[dict[str, object]] = []
    for row_index in range(len(row_positions) - 1):
        for col_index in range(len(col_positions) - 1):
            if len(elements) >= max_elements:
                return elements
            left = int(col_positions[col_index])
            right = int(col_positions[col_index + 1])
            top = int(row_positions[row_index])
            bottom = int(row_positions[row_index + 1])
            if right - left < 5 or bottom - top < 5:
                continue
            inner = (
                min(right - 1, left + 2),
                min(bottom - 1, top + 2),
                max(left + 1, right - 2),
                max(top + 1, bottom - 2),
            )
            if not _cell_has_text_pixels(pixels, inner):
                continue
            text = _best_table_cell_text([], row_index, col_index, known_table=known_table)
            if not text:
                source_box = _scale_pixel_box(inner, image_size, source.size)
                crop = source.crop(source_box)
                candidates = _ocr_table_cell_candidates(crop, base_dir=base_dir)
                text = _best_table_cell_text(candidates, row_index, col_index, known_table=known_table)
            if not _is_meaningful_design_text(text):
                continue
            x_mm, y_mm, w_mm, h_mm = _pixel_box_to_label_mm(inner, image_size, label)
            pad_x = min(0.5, max(0.1, w_mm * 0.04))
            pad_y = min(0.35, max(0.1, h_mm * 0.08))
            x_mm = round(x_mm + pad_x, 1)
            y_mm = round(y_mm + pad_y, 1)
            w_mm = round(max(1.0, w_mm - (pad_x * 2)), 1)
            h_mm = round(max(1.0, h_mm - (pad_y * 2)), 1)
            font_size = max(6, min(10, round(h_mm * 0.9)))
            element = _element("text", text, x_mm, y_mm, w_mm, h_mm, font_size=font_size, align="left")
            element["fit_text_to_box"] = False
            elements.append(element)
    return elements


def _source_crop_from_grid_cell(
    image: Image.Image,
    image_size: tuple[int, int],
    col_positions: list[object],
    row_positions: list[object],
    row_index: int,
    col_index: int,
) -> Image.Image:
    left = int(col_positions[col_index])
    right = int(col_positions[col_index + 1])
    top = int(row_positions[row_index])
    bottom = int(row_positions[row_index + 1])
    inner = (
        min(right - 1, left + 2),
        min(bottom - 1, top + 2),
        max(left + 1, right - 2),
        max(top + 1, bottom - 2),
    )
    source_box = _scale_pixel_box(inner, image_size, image.size)
    return image.crop(source_box)


def _known_table_kind_from_grid(image: Image.Image, grid: dict[str, object], *, base_dir: Path | None = None) -> str | None:
    image_size = grid.get("image_size")
    row_positions = grid.get("rows")
    col_positions = grid.get("cols")
    if not isinstance(image_size, tuple) or not isinstance(row_positions, list) or not isinstance(col_positions, list):
        return None
    row_count = len(row_positions) - 1
    col_count = len(col_positions) - 1
    if row_count != len(RIBBON_REFERENCE_TABLE_TEXT) or col_count != len(RIBBON_REFERENCE_TABLE_TEXT[0]):
        return None
    marker_cells = [(0, 1), (0, 2), (0, 3), (1, 0)]
    marker_text = " ".join(
        " ".join(
            _ocr_table_cell_candidates(
                _source_crop_from_grid_cell(image, image_size, col_positions, row_positions, row_index, col_index),
                base_dir=base_dir,
            )
        )
        for row_index, col_index in marker_cells
    )
    marker_upper = marker_text.upper()
    score = 0
    if "WAX" in marker_upper:
        score += 1
    if "RESIN" in marker_upper or "RESSIN" in marker_upper or "레진" in marker_text:
        score += 1
    if "SONY" in marker_upper or "소니" in marker_text:
        score += 1
    if "리본" in marker_text:
        score += 1
    return "ribbon_reference" if score >= 2 else None


def _ocr_table_cell_candidates(image: Image.Image, *, base_dir: Path | None = None) -> list[str]:
    from .ocr_orientation import best_cell_transcription
    text, _confidence = best_cell_transcription(
        image, lambda variant, **kwargs: _run_tesseract_stdout(variant, base_dir=base_dir, **kwargs))
    cleaned = _clean_table_cell_ocr_text(text)
    return [cleaned] if cleaned else []


def _best_table_cell_text(candidates: list[str], row_index: int, col_index: int, *, known_table: str | None = None) -> str:
    if known_table == "ribbon_reference":
        known = _known_ribbon_reference_cell_text(row_index, col_index)
        if known:
            return known
    if not candidates:
        return ""
    return max(candidates, key=_table_ocr_candidate_score)


def _known_ribbon_reference_cell_text(row_index: int, col_index: int) -> str:
    if row_index < 0 or row_index >= len(RIBBON_REFERENCE_TABLE_TEXT):
        return ""
    row = RIBBON_REFERENCE_TABLE_TEXT[row_index]
    if col_index < 0 or col_index >= len(row):
        return ""
    return row[col_index]


def _table_ocr_candidate_score(text: str) -> int:
    cleaned = _clean_table_cell_ocr_text(text)
    if not cleaned:
        return -100
    score = 0
    score += sum(2 for char in cleaned if char.isascii() and char.isalnum())
    score += sum(3 for char in cleaned if _contains_hangul(char))
    score += min(12, len(cleaned))
    score -= sum(4 for char in cleaned if char in "|[]{}『』`")
    score -= sum(3 for char in cleaned if char in "\\")
    if re.search(r"[A-Z]{2,}", cleaned):
        score += 4
    if re.search(r"\d", cleaned):
        score += 2
    if re.search(r"[A-Z]", cleaned) and re.search(r"\d", cleaned):
        score += 4
    score += min(8, sum(1 for char in cleaned if char.isdigit()))
    return score


def _clean_table_cell_ocr_text(text: str) -> str:
    cleaned = _clean_ocr_text(text.replace("：", ":")) or ""
    cleaned = cleaned.replace("|", " ").replace("『", "").replace("』", "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _cell_has_text_pixels(pixels: object, box: tuple[int, int, int, int]) -> bool:
    left, top, right, bottom = box
    dark = 0
    total = max(1, (right - left) * (bottom - top))
    for y in range(top, bottom):
        for x in range(left, right):
            if pixels[x, y] <= 185:
                dark += 1
    return dark >= max(4, total * 0.006)


def _is_meaningful_design_text(text: str) -> bool:
    stripped = _clean_ocr_text(text) or ""
    if len(stripped) < 2:
        return False
    meaningful = sum(1 for char in stripped if char.isalnum() or _contains_hangul(char))
    letters = [char for char in stripped if char.isascii() and char.isalpha()]
    has_digit = any(char.isdigit() for char in stripped)
    if letters and not has_digit and not (_has_cyrillic(stripped) or _has_cjk(stripped) or _contains_hangul(stripped)) and all(char.islower() for char in letters) and len(letters) <= 5:
        return False
    return meaningful >= 2


def _design_template_elements_from_image(
    image: Image.Image,
    label: dict[str, object],
    *,
    max_elements: int = 120,
    base_dir: Path | None = None,
) -> list[dict[str, object]]:
    from .ocr_orientation import clean_analysis_grid, orientation_score, restore_elements

    source = _design_image_on_white(image)
    from .ocr_table import try_table
    table = try_table(source, label, base_dir, max_elements=max_elements)
    if table is not None:
        return table
    if _prefer_ocr_text():
        upright = _text_first_label_elements(source, label, base_dir=base_dir, max_elements=max_elements)
        has_script = _has_cyrillic if "rus" in _OCR_LANGUAGE.get().split("+") else _has_cjk
        if _OCR_LANGUAGE.get() not in ("rus", "eng+rus", *_OCR_CJK_FONTS):
            has_script = lambda value: bool(value.strip())
        if any(element.get("type") in TEXT_ELEMENT_TYPES and has_script(str(element.get("text", "")))
               for element in upright):
            return upright
    # Score bounded analysis copies in all cardinal directions without osd.traineddata.
    probe = source.copy()
    probe.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
    probe = clean_analysis_grid(probe)
    scores: dict[int, float] = {}
    for angle in (0, 90, 180, 270):
        result = _run_tesseract_stdout(
            probe.rotate(angle, expand=True), base_dir=base_dir,
            args=["--psm", "11", "tsv"], timeout_seconds=4,
        )
        scores[angle] = orientation_score(result[0]) if result else 0.0
    angle = max(scores, key=scores.get)
    # Do not rotate uncertain input or replace an equally plausible baseline.
    if scores[angle] < 3 or scores[angle] < scores[0] * 1.25:
        angle = 0
    analysis_label = dict(label)
    if angle in (90, 270):
        analysis_label["width_mm"], analysis_label["height_mm"] = label["height_mm"], label["width_mm"]
    oriented = source.rotate(angle, expand=True)
    elements = _design_template_elements_upright(
        oriented, analysis_label, max_elements=max_elements, base_dir=base_dir,
    )
    return restore_elements(elements, label, angle)


def _text_first_label_elements(image, label, *, base_dir, max_elements):
    # Dense text can resemble undecodable barcode patterns.
    codes, boxes = _decoded_barcode_elements_from_image(image, label)
    lines = _ocr_tsv_text_elements_from_image(
        image, label, base_dir=base_dir, exclude_pixel_boxes=boxes,
        max_elements=max(0, max_elements - len(codes)),
    )
    _mark_review_candidates(codes, "code_read")
    _mark_review_candidates(lines, "ocr_estimate")
    from .ocr_line import crosscheck_identifiers
    crosscheck_identifiers(image, [*lines, *codes], base_dir)
    # A new transcription need not depend on a Windows system font. Never
    # substitute a font on an existing customer's saved document here.
    if any(line.get("font_name") == "Arial" for line in lines) and "Arial" not in _font_registry():
        for line in lines:
            if line.get("font_name") == "Arial":
                line["font_name"] = DEFAULT_FONT_NAME
    return [*lines, *codes][:max_elements]


def _design_template_elements_upright(
    image: Image.Image,
    label: dict[str, object],
    *,
    max_elements: int = 120,
    base_dir: Path | None = None,
) -> list[dict[str, object]]:
    image = _design_image_on_white(image)
    if _prefer_ocr_text():
        recognized = _text_first_label_elements(image, label, base_dir=base_dir, max_elements=max_elements)
        if recognized:
            return recognized
    analysis = _analysis_grayscale_image(image)
    table_grid = _table_grid_from_image(image)
    table_elements: list[dict[str, object]] = []
    table_text_elements: list[dict[str, object]] = []
    if table_grid is not None:
        table = _table_element_from_grid(table_grid, label)
        table_text_elements = _table_cell_text_elements_from_image(
            image,
            label,
            table_grid,
            base_dir=base_dir,
            max_elements=max(0, max_elements - (1 if table is not None else 0)),
        )
        if table is not None:
            table_elements.append(table)

    decoded_barcodes, original_barcode_boxes = _decoded_barcode_elements_from_image(image, label)
    _mark_review_candidates(decoded_barcodes, "code_read")
    analysis_barcode_boxes = tuple(_scale_pixel_box(box, image.size, analysis.size) for box in original_barcode_boxes)
    probable_barcodes, probable_boxes = _probable_1d_barcode_elements_from_analysis(
        analysis,
        label,
        exclude_pixel_boxes=analysis_barcode_boxes,
    )
    analysis_barcode_boxes = (*analysis_barcode_boxes, *probable_boxes)
    original_probable_boxes = tuple(_scale_pixel_box(box, analysis.size, image.size) for box in probable_boxes)
    original_barcode_boxes = (*original_barcode_boxes, *original_probable_boxes)
    if table_elements and table_text_elements and not decoded_barcodes and not probable_barcodes:
        _mark_review_candidates(table_text_elements, "ocr_estimate")
        return [*table_elements, *table_text_elements][:max_elements]
    ocr_text_elements = _ocr_tsv_text_elements_from_image(
        image,
        label,
        base_dir=base_dir,
        exclude_pixel_boxes=original_barcode_boxes,
        max_elements=min(50, max_elements),
    )
    _mark_review_candidates(ocr_text_elements, "ocr_estimate")
    from .ocr_line import crosscheck_identifiers
    crosscheck_identifiers(image, [*ocr_text_elements, *decoded_barcodes], base_dir)
    _mark_review_candidates(table_text_elements, "ocr_estimate")
    should_run_line_fallback = not ocr_text_elements or len(ocr_text_elements) < len([*decoded_barcodes, *probable_barcodes])
    if should_run_line_fallback:
        fallback_text_elements = _text_elements_from_analysis(
            analysis,
            label,
            exclude_pixel_boxes=analysis_barcode_boxes,
            max_elements=min(40, max_elements),
            base_dir=base_dir,
        )
        _mark_review_candidates(fallback_text_elements, "ocr_fallback")
        _append_non_overlapping_elements(ocr_text_elements, fallback_text_elements, pad_mm=0.35)
    barcode_row_text_elements = _barcode_row_text_elements_from_image(
        image,
        label,
        original_barcode_boxes,
        base_dir=base_dir,
        max_elements=min(20, max_elements),
    )
    _mark_review_candidates(barcode_row_text_elements, "ocr_estimate")
    _append_non_overlapping_elements(ocr_text_elements, barcode_row_text_elements, pad_mm=0.35)
    text_elements = list(table_text_elements)
    _append_non_overlapping_elements(text_elements, ocr_text_elements, pad_mm=0.5)
    _apply_inferred_barcode_values(probable_barcodes, text_elements)
    for candidate in probable_barcodes:
        source = "placeholder" if str(candidate.get("text", "")) == BARCODE_FALLBACK_VALUE else "text_inference"
        _mark_review_candidates([candidate], source)
    _fit_text_elements_around_barcodes(text_elements, [*decoded_barcodes, *probable_barcodes])
    shape_limit = 0 if table_elements else max(0, min(60, max_elements - len(decoded_barcodes) - len(probable_barcodes) - len(text_elements)))
    shapes = _editable_shape_elements_from_image(analysis, label, max_elements=shape_limit, exclude_pixel_boxes=analysis_barcode_boxes)
    return [*table_elements, *shapes, *text_elements, *decoded_barcodes, *probable_barcodes][:max_elements]


def _mark_review_candidates(elements: list[dict[str, object]], source: str) -> None:
    for element in elements:
        element["review_source"] = source
        element["review_confirmed"] = False
        if element.get("type") in TEXT_ELEMENT_TYPES:
            text = str(element.get("text", ""))
            if _has_cjk(text):
                element["font_name"] = _OCR_CJK_FONTS.get(element.get("ocr_language", _OCR_LANGUAGE.get()), "Noto Sans CJK SC")
            elif _has_cyrillic(text):
                element["font_name"] = "Arial"


def _editable_shape_elements_from_image(
    image: Image.Image,
    label: dict[str, object],
    *,
    max_elements: int = 80,
    exclude_pixel_boxes: tuple[tuple[int, int, int, int], ...] = (),
) -> list[dict[str, object]]:
    analysis = _analysis_grayscale_image(image)
    width_px, height_px = analysis.size
    if width_px <= 0 or height_px <= 0:
        return []
    content_x, content_y, content_width, content_height = _image_content_box_mm(analysis.size, label)
    pixels = analysis.load()
    threshold = 90
    elements: list[dict[str, object]] = []

    def dark(value: int) -> bool:
        return value <= threshold

    horizontal_groups = _dark_axis_groups(
        count=height_px,
        span_count=width_px,
        dark_at=lambda index, span: dark(pixels[span, index]),
        min_dark_ratio=0.52,
        min_span_ratio=0.28,
    )
    for start, end, span_start, span_end in horizontal_groups:
        if len(elements) >= max_elements:
            break
        box = (span_start, start, span_end + 1, end + 1)
        if any(_boxes_overlap(box, excluded, pad=2) for excluded in exclude_pixel_boxes):
            continue
        x_mm = content_x + span_start / width_px * content_width
        y_mm = content_y + ((start + end + 1) / 2) / height_px * content_height
        w_mm = max(1.0, (span_end - span_start + 1) / width_px * content_width)
        stroke_mm = max(MIN_STROKE_WIDTH_MM, min(MAX_STROKE_WIDTH_MM, (end - start + 1) / height_px * content_height))
        line = _element("line", "", round(x_mm, 1), round(y_mm, 1), round(w_mm, 1), round(max(0.5, stroke_mm), 1))
        line["stroke_width"] = round(stroke_mm, 2)
        elements.append(line)

    vertical_groups = _dark_axis_groups(
        count=width_px,
        span_count=height_px,
        dark_at=lambda index, span: dark(pixels[index, span]),
        min_dark_ratio=0.45,
        min_span_ratio=0.28,
    )
    for start, end, span_start, span_end in vertical_groups:
        if len(elements) >= max_elements:
            break
        box = (start, span_start, end + 1, span_end + 1)
        if any(_boxes_overlap(box, excluded, pad=2) for excluded in exclude_pixel_boxes):
            continue
        x_mm = content_x + ((start + end + 1) / 2) / width_px * content_width
        y_mm = content_y + span_start / height_px * content_height
        stroke_mm = max(MIN_STROKE_WIDTH_MM, min(MAX_STROKE_WIDTH_MM, (end - start + 1) / width_px * content_width))
        h_mm = max(1.0, (span_end - span_start + 1) / height_px * content_height)
        box = _element("box", "", round(x_mm - (stroke_mm / 2), 1), round(y_mm, 1), round(stroke_mm, 1), round(h_mm, 1))
        box["stroke_width"] = round(stroke_mm, 2)
        elements.append(box)
    return elements


def _dark_axis_groups(
    *,
    count: int,
    span_count: int,
    dark_at,
    min_dark_ratio: float,
    min_span_ratio: float,
) -> list[tuple[int, int, int, int]]:
    rows: list[tuple[int, int, int]] = []
    for index in range(count):
        dark_positions = [span for span in range(span_count) if dark_at(index, span)]
        if len(dark_positions) < span_count * min_dark_ratio:
            continue
        span_start = min(dark_positions)
        span_end = max(dark_positions)
        if (span_end - span_start + 1) < span_count * min_span_ratio:
            continue
        rows.append((index, span_start, span_end))
    if not rows:
        return []
    groups: list[tuple[int, int, int, int]] = []
    group_start, span_start, span_end = rows[0]
    previous = group_start
    for index, row_span_start, row_span_end in rows[1:]:
        if index <= previous + 1:
            previous = index
            span_start = min(span_start, row_span_start)
            span_end = max(span_end, row_span_end)
            continue
        groups.append((group_start, previous, span_start, span_end))
        group_start = previous = index
        span_start = row_span_start
        span_end = row_span_end
    groups.append((group_start, previous, span_start, span_end))
    return groups


def _normalize_barcode_options(raw_options: object) -> dict[str, object]:
    # Preserve explicit values; the encoder validates type/range before output.
    # Clamping here used to silently print a different setting from the saved file.
    source = raw_options if isinstance(raw_options, dict) else {}
    return {**BARCODE_OPTION_DEFAULTS, **source}


def _barcode_type(element: dict[str, object]) -> str:
    value = str(element.get("barcode_type") or ("qr" if str(element.get("type")) == "qr" else "code128"))
    return value


def _barcode_key_from_label(label: str) -> str:
    reverse = {value: key for key, value in BARCODE_TYPES.items()}
    aliases={"QR":"qr","DataMatrix":"datamatrix"}
    return reverse.get(label, aliases.get(label,label if label in BARCODE_TYPES else "code128"))


def _is_code_element(element: dict[str, object]) -> bool:
    return str(element.get("type")) in {"barcode", "qr"}


def _float_value(value: object, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _element_rotation(element: dict[str, object]) -> int:
    """Return the supported clockwise object rotation stored in a template."""
    try:
        rotation = int(float(element.get("rotation", 0)))
    except (TypeError, ValueError):
        return 0
    return rotation if rotation in ELEMENT_ROTATION_LABELS else 0


def _rotation_source_size(width: int, height: int, rotation: int) -> tuple[int, int]:
    if rotation in {90, 270}:
        return max(1, height), max(1, width)
    return max(1, width), max(1, height)


def _rotate_element_bitmap(image: Image.Image, rotation: int) -> Image.Image:
    if rotation == 90:
        return image.transpose(Image.Transpose.ROTATE_270)
    if rotation == 180:
        return image.transpose(Image.Transpose.ROTATE_180)
    if rotation == 270:
        return image.transpose(Image.Transpose.ROTATE_90)
    return image


class LabelDesignerApp(tk.Tk):
    def __init__(
        self,
        base_dir: Path,
        initial_template_path: Path | None = None,
        print_on_open: bool = False,
        *,
        register_file_association: bool = True,
    ) -> None:
        super().__init__()
        self.base_dir = base_dir
        self.install_dir = executable_dir() if getattr(sys, "frozen", False) else base_dir
        self.file_association_result = None
        if (getattr(sys, "frozen", False) and register_file_association
                and not release_channel(self.install_dir)):
            self.file_association_result = ensure_label_file_association(
                self.install_dir / "라벨디자이너.exe",
                icon_source=self.install_dir / "assets" / "brand" / "chaeumlab_label_file_icon_white.ico",
            )
        self.template_dir = base_dir / "templates"
        self.template_path = initial_template_path.resolve() if initial_template_path else self.template_dir / "default_label.json"
        self.initial_template_path = initial_template_path
        self.print_on_open = print_on_open and self.template_path.suffix.lower() not in DIRECT_FORMATS
        self._initial_template_error: str | None = None
        self._initial_template_notice: str | None = None
        self.config_path = base_dir / "config.ini"
        self._recovery_prompt_pending = True
        self._startup_recovery_error = None
        self._startup_recovery_path = self._recovery_path()
        try:
            self._startup_recovery_bytes = self._startup_recovery_path.read_bytes() if self._startup_recovery_path.is_file() else None
        except OSError as exc:
            self._startup_recovery_bytes = None
            self._startup_recovery_error = str(exc)
        self._media_watch_enabled = True
        self._last_media_signature = self._media_signature()
        self._last_printer_signature = self._last_media_signature
        self._media_poll_after_id: str | None = None
        self._clipboard_paste_count = 0
        self._clipboard_last_value = ""
        self.db_path = base_dir / "barcode_db.xlsx"
        self.data_source_path: Path | None = None
        self.scale = DESIGNER_MAX_SCALE
        self.zoom_factor = 1.0
        self._redraw_after_id: str | None = None
        self._refreshing_data_panel = False
        self.template = self._load_initial_template()
        if self._initial_template_error and initial_template_path is not None:
            # A blank fallback must not claim the failed file's name, save path or recovery state.
            self.template_path = self.template_dir / "default_label.json"
            self._untitled_recovery_id = uuid4().hex
        self.elements: list[dict[str, object]] = list(self.template["elements"])  # type: ignore[arg-type]
        self._saved_payload_signature = self._current_payload_signature()
        self._history: list[dict[str, object]] = [self._history_snapshot()]
        self._history_index = 0
        self._history_restoring = False
        self._history_suspended = 0
        self._recovery_write_failed = False
        self._active_background_job: dict[str, object] | None = None
        self._data_context_version = 0
        self.selected_id: str | None = None
        self.selected_ids: set[str] = set()
        self.drag_state: dict[str, object] | None = None
        self.canvas_images: list[ImageTk.PhotoImage] = []
        self.db_rows: list[dict[str, str]] = []
        self.data_source_headers: tuple[str, ...] = ()
        self.visible_data_indexes: list[int] = []
        self.preview_row = _empty_row()
        self.selected_data_indexes: set[int] = set()
        if self.elements:
            self.selected_id = str(self.elements[0]["id"])
            self.selected_ids = {self.selected_id}

        status_text = f"라벨 파일을 불러왔습니다: {self.template_path.name}" if initial_template_path else "템플릿을 불러왔습니다."
        if self._initial_template_error:
            status_text = "라벨 파일을 열지 못해 기본 템플릿으로 시작했습니다."
        elif self._initial_template_notice:
            status_text = "기존 기본 템플릿 디자인을 복구 파일로 보존했습니다."
        elif self.template_path.suffix.lower() in DIRECT_FORMATS:
            status_text = ARTIST_EDIT_NOTICE if self.template_path.suffix.lower() == ".lafx" else BTW_EDIT_NOTICE
        self.status_var = tk.StringVar(value=status_text)
        self.zoom_display_var = tk.StringVar(value="화면 맞춤")
        self.sample_var = tk.StringVar()
        self.data_search_var = tk.StringVar()
        self.data_search_hint_var = tk.StringVar(value="품목명, 바코드, 상품코드, 판매가 등 DB 전체 검색")
        self.data_source_label_var = tk.StringVar(value=self._data_source_display_name())
        self.record_count_var = tk.StringVar(value="")
        self.queue_status_var = tk.StringVar(value="")
        self.db_object_status_var = tk.StringVar(value="개체를 선택하세요.")
        self.db_mapping_help_var = tk.StringVar(value="DB 연결 후 텍스트·바코드·QR 개체를 선택하세요.")
        self.primary_print_text_var = tk.StringVar(value="인쇄")
        self.type_var = tk.StringVar()
        self.barcode_type_var = tk.StringVar()
        self.text_var = tk.StringVar()
        self.field_var = tk.StringVar()
        self.field_option_var = tk.StringVar(value="연결 안 함")
        self.x_var = tk.StringVar()
        self.y_var = tk.StringVar()
        self.w_var = tk.StringVar()
        self.h_var = tk.StringVar()
        self.font_var = tk.StringVar()
        self.font_name_var = tk.StringVar(value=DEFAULT_FONT_NAME)
        self.align_var = tk.StringVar()
        self.arrange_var = tk.StringVar(value=ARRANGE_MODES["normal"])
        self.rotation_var = tk.StringVar(value=ELEMENT_ROTATION_LABELS[0])
        self.reverse_var = tk.BooleanVar(value=False)
        self.table_rows_var = tk.StringVar(value="3")
        self.table_cols_var = tk.StringVar(value="3")
        self.stroke_width_var = tk.StringVar(value=str(DEFAULT_STROKE_WIDTH_MM))
        self.width_var = tk.StringVar()
        self.height_var = tk.StringVar()
        self.font_choices = _available_font_names(self)
        self.sample_combo: ttk.Combobox | None = None
        self.db_sample_combo: ttk.Combobox | None = None
        self.data_source_button: ttk.Button | None = None
        self.disconnect_button: ttk.Button | None = None
        self.reload_button: ttk.Button | None = None
        self.db_row_tree: ttk.Treeview | None = None
        self.data_tree: ttk.Treeview | None = None
        self.queue_tree: ttk.Treeview | None = None
        self.db_preview_tree: ttk.Treeview | None = None
        self.data_card: tk.Frame | None = None
        self.data_source_window: tk.Toplevel | None = None
        self.template_window: tk.Toplevel | None = None
        self.template_path_var = tk.StringVar(value=str(self.template_path))
        self.document_state_var = tk.StringVar(value="")
        self.printer_status_var = tk.StringVar(value="프린터 미지정")
        self.printer_model_var = tk.StringVar(value="—")
        self.printer_port_var = tk.StringVar(value="—")
        self._printer_port_lookup: Queue[str] | None = None
        self.paper_status_var = tk.StringVar(value="")
        self.db_status_var = tk.StringVar(value="DB 미연결")
        self.tools_panel_text_var = tk.StringVar(value="도구 보이기")
        self.data_panel_text_var = tk.StringVar(value="DB 보이기")
        self.tools_panel_visible = False
        self.data_panel_visible = False
        self.snap_to_grid_var = tk.BooleanVar(value=False)
        self.snap_to_ruler_var = tk.BooleanVar(value=False)
        self.show_rulers_var = tk.BooleanVar(value=True)
        self.show_grid_var = tk.BooleanVar(value=True)
        self.field_label: ttk.Label | None = None
        self.field_combo: ttk.Combobox | None = None
        self.field_option_to_key: dict[str, str] = {"연결 안 함": ""}
        self.field_key_to_option: dict[str, str] = {"": "연결 안 함"}
        self.property_widgets: dict[str, list[tk.Widget]] = {}
        self._initial_raise_after_id: str | None = None
        self._topmost_release_after_id: str | None = None

        self.title(self._window_title())
        self._apply_window_icon()
        set_initial_window_size(
            self,
            preferred_width=1440,
            preferred_height=900,
            minimum_width=960,
            minimum_height=680,
        )
        self.configure(bg="#f0f0f0")
        self._configure_style()
        self._build_menu()
        self.brand_logo = load_header_logo(
            self,
            base_dir=self.base_dir,
            install_dir=self.install_dir,
            max_width=150,
            max_height=40,
        )
        self._build_ui()
        self._load_values_to_controls()
        self.refresh_sample_options()
        self.load_selected_properties()
        self.bind("<Delete>", self.on_delete_key)
        self.bind_all("<Control-z>", self._on_undo_shortcut)
        self.bind_all("<Control-y>", self._on_redo_shortcut)
        self.bind_all("<Control-Shift-Z>", self._on_redo_shortcut)
        self.bind_all("<Control-x>", self._on_cut_shortcut)
        self.bind_all("<Control-c>", self._on_copy_shortcut)
        self.bind_all("<Control-v>", self._on_paste_shortcut)
        self.bind_all("<Control-d>", self._on_duplicate_shortcut)
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self.redraw()
        if not self._initial_template_error:
            self.after(400, self._offer_recovery)
        if initial_template_path is None and not print_on_open and not self.elements:
            self.after(700, self._offer_start_dialog)
        if self._initial_template_error:
            self.after(350, self._show_initial_template_error)
        elif self._initial_template_notice:
            self.after(350, self._show_initial_template_notice)
        elif self.print_on_open:
            self.after(450, lambda: self.run_output_test(send_to_printer=True))
        self._initial_raise_after_id = self.after(150, self._raise_initial_window)
        self._media_poll_after_id = self.after(800, self._poll_printer_media)
        if initial_template_path is not None and not print_on_open and not self._initial_template_error:
            self.after(950, self._check_initial_document_media)
        if self.template.get("data_source"):
            self.after(600, self._restore_saved_data_source)

    def _window_title(self) -> str:
        if self.template_path:
            name = "새 라벨" if self._is_default_template_path() else self.template_path.name
            marker = " *" if self._has_unsaved_changes() else ""
            return f"채움랩 라벨 디자이너 RC2.7 - {name}{marker}"
        return "채움랩 라벨 디자이너 RC2.7"

    def _show_initial_template_error(self) -> None:
        if self._initial_template_error:
            if self.initial_template_path is not None and self._offer_btw_preview(self.initial_template_path, initial=True):
                return
            messagebox.showerror("라벨 파일 열기 실패", self._initial_template_error)

    def _show_initial_template_notice(self) -> None:
        if self._initial_template_notice:
            messagebox.showinfo("기존 디자인 복구", self._initial_template_notice)

    def _apply_window_icon(self) -> None:
        apply_window_icon(self, base_dir=self.base_dir, install_dir=self.install_dir, app_role="designer")

    def _raise_initial_window(self) -> None:
        self._initial_raise_after_id = None
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
            self.attributes("-topmost", True)
            self._topmost_release_after_id = self.after(700, self._release_topmost)
        except tk.TclError:
            pass

    def _release_topmost(self) -> None:
        self._topmost_release_after_id = None
        try:
            self.attributes("-topmost", False)
        except tk.TclError:
            pass

    def destroy(self) -> None:
        for callback_id in (self._initial_raise_after_id, self._topmost_release_after_id):
            if callback_id is None:
                continue
            try:
                self.after_cancel(callback_id)
            except tk.TclError:
                pass
        self._initial_raise_after_id = None
        self._topmost_release_after_id = None
        # Cancel timers without unregistering commands owned by child windows.
        for callback_id in self.tk.splitlist(self.tk.call("after", "info")):
            self.tk.call("after", "cancel", callback_id)
        super().destroy()

    def _configure_style(self) -> None:
        configure_suite_style(self, classic=True)

    def _build_menu(self) -> None:
        self.config(menu="")
        self.bind_all("<Control-n>", lambda _event: self._run_menu_command(self.new_label))
        self.bind_all("<Control-o>", lambda _event: self._run_menu_command(self.open_template))
        self.bind_all("<Control-w>", lambda _event: self._run_menu_command(self.close_document_tab))
        self.bind_all("<Control-s>", lambda _event: self._run_menu_command(self.save_template))
        self.bind_all("<Control-Shift-S>", lambda _event: self._run_menu_command(self.save_template_as))
        self.bind_all("<Control-p>", lambda _event: self._run_menu_command(self.open_print_dialog))
        self.bind_all("<Control-r>", lambda _event: self._run_menu_command(self.show_label_preview))
        self.bind_all("<Control-F4>", lambda _event: self._run_menu_command(self.close_document_tab))
        self.bind_all("<Control-Shift-O>", lambda _event: self._run_menu_command(self.open_ocr_tools))
        self.bind_all("<F3>", lambda _event: self._run_menu_command(self.fit_zoom))
        self.bind_all("<F1>", lambda _event: self._run_menu_command(self.open_customer_manual))
        for shortcut, command in (
            ("a", self._select_all_objects), ("Shift-G", self.group_selected), ("Shift-U", self.ungroup_selected),
            ("b", lambda: self._toggle_text_style("bold")), ("i", lambda: self._toggle_text_style("italic")),
            ("u", lambda: self._toggle_text_style("underline")), ("plus", lambda: self.change_zoom(1)),
            ("equal", lambda: self.change_zoom(1)), ("minus", lambda: self.change_zoom(-1)),
        ):
            self.bind_all(f"<Control-{shortcut}>",
                          lambda event, fn=command: self._on_object_shortcut(event, fn))
        self.bind_all("<Control-Shift-P>", lambda _event: self._run_menu_command(lambda: self.run_output_test(send_to_printer=False)))
        self.bind_all("<Control-bracketright>", lambda _event: self._run_menu_command(lambda: self.reorder_selected(1)))
        self.bind_all("<Control-bracketleft>", lambda _event: self._run_menu_command(lambda: self.reorder_selected(-1)))

    def _run_menu_command(self, command: Callable[[], object]) -> str:
        # Global accelerators must not save, close or print the document
        # behind an editor, a confirmation dialog or a data window.
        if "tk" in self.__dict__:
            focus = self.focus_get()
            if (self.grab_current() not in (None, self)
                    or (focus is not None and focus.winfo_toplevel() is not self)):
                return "break"
        command()
        return "break"

    def _surface_card(self, parent: tk.Widget, *, background: str | None = None) -> tk.Frame:
        return tk.Frame(
            parent,
            bg=background or COLORS.surface,
            highlightbackground=COLORS.border_subtle,
            highlightcolor=COLORS.border,
            highlightthickness=1,
            bd=0,
        )

    def _build_ui(self) -> None:
        menus = (
            ("파일(F)", (
                ("새로 만들기(N)", self.new_label, "new", "Ctrl+N"),
                ("열기(O)...", self.open_template, "open", "Ctrl+O"),
                ("저장(S)", self.save_template, "save", "Ctrl+S"),
                ("다른 이름으로 저장(A)...", self.save_template_as, None, "Ctrl+Shift+S"),
                (None, None),
                ("용지 설정...", self.open_paper_settings, "paper"),
                ("인쇄(P)...", self.open_print_dialog, "print", "Ctrl+P"),
                ("인쇄 미리보기", self.show_label_preview, "preview", "Ctrl+R"),
                ("바코드 자동 판독 검사...", self.inspect_page_barcodes, None),
                ("OCR 도안 인식...", self.open_ocr_tools, "ocr", "Ctrl+Shift+O"),
                ("가져오기", (
                    ("JSON 파일 읽기", self.open_template, "open"),
                    (None, None),
                    ("도안 불러오기", self.add_label_image_element),
                    ("BarTender 원본 개체 가져오기...", self.import_btw_objects),
                    ("BTW 원본 대조 및 영역 추가...", self.add_btw_region),
                    ("미확인 바코드 찾기...", self.review_missing_barcode),
                    ("BarTender 위치 조정용 사본...", self.open_bartender_editor),
                    ("Label Artist-II 위치 조정용 사본...", self.open_artist_editor),
                    ("도안 적용", self.start_apply_design_template),
                    ("인식 값 전체 확인", self.open_ocr_review_dialog),
                    ("배치 검수", lambda: ocr_layout.open_layout_review(self)),
                    (None, None),
                    ("이동 프로젝트 가져오기", self.import_project),
                )),
                ("내보내기...", (
                    ("프린터 코드 템플릿", lambda: self.run_output_test(send_to_printer=False)),
                    ("JSON 파일 저장", self.save_template_as),
                    ("이미지 파일", self.export_preview_png),
                    (None, None),
                    ("이동 프로젝트 내보내기", self.export_project),
                )),
                (None, None),
                ("최근에 사용한 파일", self.open_recent_template),
                (None, None),
                ("문서 닫기", self.close_document_tab, None, "Ctrl+F4"),
                ("끝내기(X)", self.request_close, None, "Alt+F4"),
            )),
            ("편집(E)", (
                ("잘라내기(T)", self.cut_selected, "cut"),
                ("복사(C)", self.copy_selected, "copy"),
                ("붙여넣기(P)", self.paste_objects, "paste"),
                ("삭제(D)", self.delete_selected, "delete"),
                (None, None),
                ("실행 취소(U)", self.undo, "undo", "Ctrl+Z"),
                ("다시 실행(R)", self.redo, "redo", "Ctrl+Y"),
                ("모두 선택", self._select_all_objects, None, "Ctrl+A"),
                (None, None),
                ("순서", (
                    ("앞으로 가져오기", lambda: self.reorder_selected(1), "copy"),
                    ("뒤로 보내기", lambda: self.reorder_selected(-1), "copy"),
                    ("맨 앞으로 가져오기", lambda: self.reorder_selected_to(True), "copy"),
                    ("맨 뒤로 보내기", lambda: self.reorder_selected_to(False), "copy"),
                )),
                ("맞춤", (
                    ("왼쪽 맞춤", self.align_selected_left, "align_left"),
                    ("오른쪽 맞춤", self.align_selected_right, "align_right"),
                    ("위쪽 맞춤", self.align_selected_top, "align_top"),
                    ("아래쪽 맞춤", self.align_selected_bottom, "align_bottom"),
                    ("가로 가운데 맞춤", self.center_selected, "align_center_h"),
                    ("세로 가운데 맞춤", self.center_selected_vertically, "align_center_v"),
                )),
                (None, None),
                ("점선에 맞추기", lambda: None, self.snap_to_grid_var),
                ("줄자에 맞추기", lambda: None, self.snap_to_ruler_var),
                (None, None),
                ("복제", self.duplicate_selected),
                ("그룹 묶기", self.group_selected),
                ("그룹 해제", self.ungroup_selected),
                ("잠금/해제", self.toggle_lock_selected),
            )),
            ("객체(O)", (
                ("텍스트(T)", lambda: self.add_element("text"), "text"),
                ("멀티라인 텍스트(M)", lambda: self.add_element("multiline_text"), "multiline"),
                ("바코드(B)", lambda: self.add_element("barcode"), "barcode"),
                ("선(L)", lambda: self.add_element("line"), "line"),
                ("사각형(R)", lambda: self.add_element("box"), "box"),
                ("그림(P)", self.add_image_element, "image"),
                (None, None),
                ("왼쪽으로 90도 회전", lambda: self.rotate_selected(-90), "rotate_left"),
                ("오른쪽으로 90도 회전", lambda: self.rotate_selected(90), "rotate_right"),
                (None, None),
                ("인쇄 제외/해제", self.toggle_selected_output),
            )),
            ("데이터베이스(D)", (
                ("DB 연결하기(C)", self.connect_data_source_async),
                ("DB 연결끊기(D)", lambda: self.disconnect_data_source(confirm=True)),
                ("레코드 선택...", self.open_data_source_window),
                ("스캔자동인쇄", self.open_scan_auto_print),
            )),
            ("설정(S)", (
                ("용지 설정(G)", self.open_paper_settings),
                ("프린터 설정...", self.open_printer_settings),
            )),
            ("보기(V)", (
                ("줄자(R)", self.redraw, self.show_rulers_var),
                ("점선(G)", self.redraw, self.show_grid_var),
                (None, None),
                ("확대(I)", lambda: self.change_zoom(1), "zoom_in"),
                ("축소(O)", lambda: self.change_zoom(-1), "zoom_out"),
                ("화면 맞춤", self.fit_zoom, "zoom_fit", "F3"),
                ("100% 크기(1)", self.zoom_100),
                ("도구 상자 표시/숨기기", lambda: self.toggle_side_panel("tools")),
                ("DB 패널 표시/숨기기", lambda: self.toggle_side_panel("data")),
                ("높이에 맞춤(F)", lambda: self.fit_zoom_axis("height")),
                ("너비에 맞춤(W)", lambda: self.fit_zoom_axis("width")),
            )),
            ("도움말(H)", (
                ("정보(A)...", self.show_app_info, "zoom_fit"),
                ("언어(L)", (
                    ("한국어", None),
                )),
                (None, None),
                ("타사 도안 이전 안내", self.show_bartender_migration_help),
                ("고객용 매뉴얼", self.open_customer_manual, None, "F1"),
            )),
        )
        self.suite_menu_bar = build_suite_menu_bar(self, menus)
        self.suite_menu_bar.pack(fill="x")

        toolbar = ttk.Frame(self, style="DesignerToolbar.TFrame", padding=(6, 4, 6, 4))
        toolbar.pack(fill="x")
        self._designer_toolbar = toolbar
        toolbar.columnconfigure(0, weight=1)
        self._build_canvas_toolbar(toolbar)

        tab_bar = ttk.Frame(self, style="DocumentTabBar.TFrame", padding=(6, 4, 0, 0))
        tab_bar.pack(fill="x")
        self._document_tab_bar = tab_bar
        self._document_tabs: list[dict] = [{}]
        self._active_document_tab = 0
        self._draw_document_tabs()

        body = tk.Frame(self, bg=DESIGNER_BG)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, minsize=0)
        body.columnconfigure(1, weight=1, minsize=240)
        body.columnconfigure(2, minsize=0)
        body.columnconfigure(3, minsize=56)
        body.rowconfigure(0, weight=1)
        self._workbench_body = body

        tools_card = self._surface_card(body)
        self._tools_card = tools_card
        tools_card.grid(row=0, column=0, sticky="nsew")
        tools_card.columnconfigure(0, weight=1)
        tools_card.rowconfigure(0, weight=1)
        tools_shell = ttk.Frame(tools_card, style="SidePanel.TFrame")
        tools_shell.grid(row=0, column=0, sticky="nsew")
        tools_shell.columnconfigure(0, weight=1)
        tools_shell.rowconfigure(0, weight=1)
        tools_canvas = tk.Canvas(
            tools_shell,
            width=220,
            height=180,
            bg=COLORS.surface,
            highlightthickness=0,
            bd=0,
        )
        tools_canvas.grid(row=0, column=0, sticky="nsew")
        tools_scroll = ttk.Scrollbar(tools_shell, orient="vertical", command=tools_canvas.yview)
        tools_scroll.grid(row=0, column=1, sticky="ns")
        tools_canvas.configure(yscrollcommand=tools_scroll.set)
        tools_inner = ttk.Frame(tools_canvas, style="SidePanel.TFrame", padding=(10, 10))
        tools_window = tools_canvas.create_window((0, 0), window=tools_inner, anchor="nw")
        tools_inner.columnconfigure(0, weight=1)
        self._build_tool_panel(tools_inner)

        workbench_compact: bool | None = None

        def layout_workbench(event: tk.Event) -> None:
            nonlocal workbench_compact
            compact = event.width < 1160
            if compact == workbench_compact:
                return
            workbench_compact = compact
            body.columnconfigure(0, minsize=(210 if compact else 220) if self.tools_panel_visible else 0)
            body.columnconfigure(2, minsize=(280 if compact else 288) if self.data_panel_visible else 0)

        body.bind("<Configure>", layout_workbench)

        def sync_tools_scrollregion(_event: tk.Event | None = None) -> None:
            tools_canvas.configure(scrollregion=tools_canvas.bbox("all"))

        def sync_tools_width(event: tk.Event) -> None:
            tools_canvas.itemconfigure(tools_window, width=max(1, event.width))

        def scroll_tools(event: tk.Event) -> str:
            tools_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
            return "break"

        tools_inner.bind("<Configure>", sync_tools_scrollregion)
        tools_canvas.bind("<Configure>", sync_tools_width)
        for widget in self._walk_widgets(tools_inner):
            widget.bind("<MouseWheel>", scroll_tools, add="+")
        if not self.tools_panel_visible:
            tools_card.grid_remove()

        center_card = tk.Frame(body, bg=DESIGNER_BG)
        center_card.grid(row=0, column=1, sticky="nsew")
        center_card.columnconfigure(0, weight=1)
        center_card.rowconfigure(0, weight=1)
        center = tk.Frame(center_card, bg=DESIGNER_BG)
        center.grid(row=0, column=0, sticky="nsew")
        center.rowconfigure(0, weight=1)
        center.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(
            center,
            width=240,
            height=180,
            bg=DESIGNER_BG,
            highlightbackground=WORKBENCH_BORDER,
            highlightcolor=WORKBENCH_BORDER,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        canvas_vertical_scroll = ttk.Scrollbar(center, orient="vertical", command=self.canvas.yview)
        canvas_vertical_scroll.grid(row=0, column=1, sticky="ns")
        canvas_horizontal_scroll = ttk.Scrollbar(center, orient="horizontal", command=self.canvas.xview)
        canvas_horizontal_scroll.grid(row=1, column=0, sticky="ew")
        self.canvas.configure(
            xscrollcommand=canvas_horizontal_scroll.set,
            yscrollcommand=canvas_vertical_scroll.set,
        )
        self.canvas.bind("<ButtonPress-1>", self.on_canvas_press)
        self.canvas.bind("<B1-Motion>", self.on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_canvas_release)
        self.canvas.bind("<Double-1>", self.on_canvas_double_click)
        self.canvas.bind("<Delete>", lambda _event: self.delete_selected())
        self.canvas.bind("<BackSpace>", lambda _event: self.delete_selected())
        self.canvas.bind("<Configure>", self.on_canvas_configure)
        self.canvas.bind("<Control-MouseWheel>", lambda e: self._wheel_zoom(e.delta))
        for key, degrees in (("Left", -90), ("Right", 90), ("Up", 180)):
            self.canvas.bind(f"<Alt-{key}>", lambda event, turn=degrees: self._on_object_shortcut(
                event, lambda: self.rotate_selected(turn)))
        for keysym, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            self.canvas.bind(f"<{keysym}>", lambda _event, dx=dx, dy=dy: self._nudge_key(dx, dy))
            self.canvas.bind(f"<Shift-{keysym}>", lambda _event, dx=dx, dy=dy: self._nudge_key(dx * 0.1, dy * 0.1))

        properties_card = self._surface_card(body)
        self._properties_card = properties_card
        properties_card.grid(row=0, column=2, sticky="nsew")
        properties_card.columnconfigure(0, weight=1)
        properties_card.rowconfigure(0, weight=1)
        properties_shell = ttk.Frame(properties_card, style="SidePanel.TFrame")
        properties_shell.grid(row=0, column=0, sticky="nsew")
        properties_shell.columnconfigure(0, weight=1)
        properties_shell.rowconfigure(0, weight=1)
        properties_canvas = tk.Canvas(
            properties_shell,
            width=300,
            height=180,
            bg=COLORS.surface,
            highlightthickness=0,
            bd=0,
        )
        properties_canvas.grid(row=0, column=0, sticky="nsew")
        properties_scroll = ttk.Scrollbar(properties_shell, orient="vertical", command=properties_canvas.yview)
        properties_scroll.grid(row=0, column=1, sticky="ns")
        properties_canvas.configure(yscrollcommand=properties_scroll.set)
        properties_inner = ttk.Frame(properties_canvas, style="SidePanel.TFrame", padding=(10, 10))
        properties_window = properties_canvas.create_window((0, 0), window=properties_inner, anchor="nw")

        def sync_properties_scrollregion(_event: tk.Event | None = None) -> None:
            properties_canvas.configure(scrollregion=properties_canvas.bbox("all"))

        def sync_properties_width(event: tk.Event) -> None:
            properties_canvas.itemconfigure(properties_window, width=max(1, event.width))

        def scroll_properties(event: tk.Event) -> str:
            properties_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
            return "break"

        properties_inner.bind("<Configure>", sync_properties_scrollregion)
        properties_canvas.bind("<Configure>", sync_properties_width)
        properties_inner.columnconfigure(0, weight=1)
        self._property_data_frame = ttk.Frame(properties_inner, style="SidePanel.TFrame")
        self._property_data_frame.grid(row=0, column=0, sticky="nsew")
        self._build_property_panel(self._property_data_frame)
        properties_canvas.bind("<MouseWheel>", scroll_properties, add="+")
        for widget in self._walk_widgets(properties_inner):
            widget.bind("<MouseWheel>", scroll_properties, add="+")
        if not self.data_panel_visible:
            properties_card.grid_remove()

        align_toolbar = ttk.Frame(body, style="AlignToolbar.TFrame", padding=(4, 6), width=56)
        align_toolbar.grid(row=0, column=3, sticky="nsew")
        align_toolbar.grid_propagate(False)
        for icon, label, command in (
            ("align_left", "왼쪽 맞춤", self.align_selected_left),
            ("align_right", "오른쪽 맞춤", self.align_selected_right),
            ("align_top", "위쪽 맞춤", self.align_selected_top),
            ("align_bottom", "아래쪽 맞춤", self.align_selected_bottom),
            ("align_center_h", "가로 가운데", self.center_selected),
            ("align_center_v", "세로 가운데", self.center_selected_vertically),
            ("align_distribute_h", "가로 간격", self.distribute_selected_horizontally),
            ("same_size", "같은 크기", self.match_selected_size),
            ("rotate_left", "좌 90도 회전", lambda: self.rotate_selected(-90)),
            ("rotate_right", "우 90도 회전", lambda: self.rotate_selected(90)),
        ):
            self._icon_button(align_toolbar, icon, label, command, style="Align.TButton").pack(fill="x", pady=2)

        footer = ttk.Frame(self, style="DesignerStatusBar.TFrame", padding=(8, 4))
        footer.pack(fill="x")
        ttk.Label(footer, textvariable=self.printer_status_var, style="DesignerStatus.TLabel").pack(side="left")
        ttk.Separator(footer, orient="vertical").pack(side="left", fill="y", padx=12, pady=1)
        ttk.Label(footer, textvariable=self.paper_status_var, style="DesignerStatus.TLabel").pack(side="left")
        ttk.Label(footer, textvariable=self.status_var, style="DesignerStatus.TLabel").pack(side="left", padx=(16, 0))
        ttk.Label(footer, textvariable=self.db_status_var, style="DesignerStatus.TLabel").pack(side="left", padx=(12, 0))
        ttk.Label(footer, textvariable=self.zoom_display_var, style="DesignerStatus.TLabel").pack(side="right")
        self._refresh_designer_status(load_printer=True)

    def show_app_info(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("채움랩 라벨디자이너 정보")
        classic_dialog_window(dialog)
        set_initial_window_size(dialog, preferred_width=420, preferred_height=300, minimum_width=360, minimum_height=260)
        dialog.transient(self)
        dialog.resizable(False, False)
        frame = ttk.Frame(dialog, style="Dialog.TFrame", padding=(48, 28, 48, 20))
        frame.grid(row=0, column=0, sticky="nsew")
        ttk.Label(frame, text="채움랩 라벨디자이너", style="DialogTitle.TLabel").grid(row=0, column=0)
        ttk.Label(frame, text="라벨 편집 및 발행 프로그램", style="Dialog.TLabel").grid(row=1, column=0, pady=(14, 0))
        ttk.Label(frame, text=f"버전 {APP_VERSION}", style="Dialog.TLabel").grid(row=2, column=0, pady=(10, 22))
        buttons = ttk.Frame(frame, style="Dialog.TFrame")
        buttons.grid(row=3, column=0)
        confirm = ttk.Button(buttons, text="확인", command=dialog.destroy, style="DialogPrimary.TButton", width=18)
        confirm.pack(side="left")
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.bind("<Return>", lambda _event: dialog.destroy())
        dialog.grab_set()
        confirm.focus_set()

    def _refresh_menu_states(self) -> None:
        bar = self.__dict__.get("suite_menu_bar")
        registry = getattr(bar, "_menu_entries", None) if bar is not None else None
        if not registry:
            return
        try:
            selected = self._selected_elements()
        except Exception:
            selected = []
        unlocked = [element for element in selected if not element.get("locked")]
        history = self.__dict__.get("_history") or []
        history_index = int(self.__dict__.get("_history_index", 0))
        db_connected = self.__dict__.get("data_source_path") is not None
        states: dict[tuple[str, ...], bool] = {
            ("편집(E)", "잘라내기(T)"): bool(unlocked),
            ("편집(E)", "복사(C)"): bool(selected),
            ("편집(E)", "삭제(D)"): bool(unlocked),
            ("편집(E)", "실행 취소(U)"): history_index > 0,
            ("편집(E)", "다시 실행(R)"): history_index < len(history) - 1,
            ("편집(E)", "순서"): bool(selected),
            ("편집(E)", "맞춤"): bool(unlocked),
            ("편집(E)", "복제"): bool(selected),
            ("편집(E)", "그룹 묶기"): len(selected) >= 2,
            ("편집(E)", "그룹 해제"): bool(selected),
            ("편집(E)", "잠금/해제"): bool(selected),
            ("객체(O)", "왼쪽으로 90도 회전"): bool(unlocked),
            ("객체(O)", "오른쪽으로 90도 회전"): bool(unlocked),
            ("객체(O)", "인쇄 제외/해제"): any(self._can_toggle_output(e) for e in unlocked),
            ("데이터베이스(D)", "DB 연결끊기(D)"): db_connected,
            ("데이터베이스(D)", "레코드 선택..."): db_connected,
            ("데이터베이스(D)", "스캔자동인쇄"): db_connected,
        }
        for path, enabled in states.items():
            entry = registry.get(path)
            if entry is not None:
                menu, index = entry
                menu.entryconfigure(index, state="normal" if enabled else "disabled")

    def open_paper_settings(self) -> None:
        self.open_printer_settings(start_tab="paper")

    def _prepare_printer_settings_document(self, label: dict, parent: tk.Misc) -> bool:
        _label_margins(label)
        columns, gap, _ = _label_columns(label)
        label.pop("columns", None)
        label.pop("column_gap_mm", None)
        if columns > 1:
            label.update(columns=columns, column_gap_mm=gap)
        current_label = self.template["label"]
        appearance = _normalize_paper_appearance(label)
        for side in ("left", "right", "top", "bottom"):
            key = f"margin_{side}_mm"
            label.pop(key, None)
        for key, default in (("print_orientation", "normal"), ("paper_shape", "rounded"),
                             ("paper_background", ""), ("print_background", False), ("corner_radius_mm", 3.18)):
            value = appearance.get(key, label.get(key))
            if key not in current_label and value == default:
                label.pop(key, None)
                appearance.pop(key, None)
        label.update(appearance)
        if (label["width_mm"], label["height_mm"]) == (current_label["width_mm"], current_label["height_mm"]):
            return True
        outside = outside_elements(self.elements, label["width_mm"], label["height_mm"])
        return not outside or messagebox.askyesno(
            "용지 크기 확인", f"개체 {len(outside)}개가 새 용지 밖으로 벗어납니다. 그래도 적용할까요?",
            parent=parent,
        )

    def _apply_printer_settings_document(self, label: dict | None) -> None:
        self._last_media_signature = self._last_printer_signature = self._media_signature()
        if label is not None and label != self.template["label"]:
            self.template["label"] = label
            self._record_history()
            self.width_var.set(f"{label['width_mm']:g}")
            self.height_var.set(f"{label['height_mm']:g}")
            self.redraw()
        self._refresh_designer_status(load_printer=True)
        self.status_var.set("프린터·용지 설정을 적용했습니다.")

    def open_print_dialog(self) -> None:
        """Print dialog (report R09)."""
        if self.__dict__.get("template", {}).get("label", {}).get("btw_proof"):
            from .btw_edit import check_review
            try:
                check_review(self.template["label"], self.elements)
            except ValueError:
                self.add_btw_region()
                return
        for element in self.__dict__.get("elements", ()):
            if element.get("printable") is False:
                continue
            if element.get("barcode_type") == "unconfirmed":
                if element.get("locked"):
                    messagebox.showwarning("바코드 확인", "잠긴 바코드의 종류나 크기를 확인해야 합니다. "
                                           "개체를 선택하고 편집 → 잠금/해제를 먼저 누르세요.", parent=self)
                    return
                if self.grab_current() is None:
                    from .foreign_barcode import review_symbol
                    review_symbol(self, element, then_print=True)
                return
        for item in self.__dict__.get("elements", ()):
            if item.get("review_source") and not ocr_layout.confirmed(item):
                item["review_confirmed"] = False
        if any(e.get("printable", True) and e.get("review_source") and e.get("review_confirmed") is not True
               and str(e.get("type")) in TEXT_ELEMENT_TYPES | {"barcode", "qr"}
               for e in self.__dict__.get("elements", ())):
            if self.grab_current() is None:
                self.open_ocr_review_dialog(then_print=True)
            return
        try:
            ocr_layout.validate_layout(self.__dict__.get("elements", ()))
        except ValueError:
            ocr_layout.open_layout_review(self)
            return
        dialog = tk.Toplevel(self)
        dialog.title("인쇄")
        self._refresh_printer_status()
        classic_dialog_window(dialog)
        set_initial_window_size(dialog, preferred_width=620, preferred_height=700, minimum_width=520, minimum_height=600)
        dialog.transient(self)
        body = scrolling_body(dialog)
        body.columnconfigure(0, weight=1)
        db_connected = self.data_source_path is not None
        has_rules = bool(self.template.get("value_rules"))
        copies_var = tk.StringVar(value=str(self.preview_row.get("print_qty", "1") or "1"))
        file_var = tk.BooleanVar(value=False)
        record_set_var = tk.StringVar(value="체크 행" if db_connected else "모두 인쇄")
        record_range_var = tk.StringVar()

        top = ttk.Labelframe(body, text="", style="Dialog.TLabelframe", padding=14)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        top.columnconfigure(2, weight=1)
        ttk.Label(top, text="사본 :", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Spinbox(top, textvariable=copies_var, from_=1, to=9999, width=10,
                    state="disabled" if has_rules else "normal").grid(row=0, column=1, sticky="w", padx=(12, 24), pady=4)
        qty_field_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="데이터베이스 필드를 사용하여\n인쇄 매수 지정", variable=qty_field_var,
                        state="normal" if db_connected else "disabled").grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
        headers = _db_headers_from_rows(self.db_rows) if self.db_rows else ()
        field_labels = [FIELD_LABELS.get(h, h) for h in headers]
        qty_box = ttk.Combobox(top, values=field_labels or ["품목"], state="disabled", width=24)
        qty_box.current(0)
        qty_box.grid(row=2, column=2, sticky="w", pady=(10, 4))

        qty_field_var.trace_add("write", lambda *_: qty_box.configure(
            state="readonly" if qty_field_var.get() and headers else "disabled"))

        printer_group = ttk.Labelframe(body, text="프린터 정보", style="Dialog.TLabelframe", padding=14)
        printer_group.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        printer_group.columnconfigure(1, weight=1)
        ttk.Label(printer_group, text="프린터 이름 :", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Label(printer_group, textvariable=self.printer_status_var, style="Dialog.TLabel").grid(row=0, column=1, sticky="w", padx=16, pady=4)
        ttk.Label(printer_group, text="제조사 / 모델 :", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Label(printer_group, textvariable=self.printer_model_var, style="Dialog.TLabel").grid(row=1, column=1, sticky="w", padx=16, pady=4)
        ttk.Label(printer_group, text="포트 이름 :", style="Dialog.TLabel").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Label(printer_group, textvariable=self.printer_port_var, style="Dialog.TLabel").grid(row=2, column=1, sticky="w", padx=16, pady=4)
        ttk.Button(printer_group, text="프린터 선택", command=lambda: self.open_printer_settings(parent=dialog), style="Dialog.TButton").grid(
            row=3, column=1, sticky="ew", pady=(10, 0))

        record_group = ttk.Labelframe(body, text="데이터베이스 레코드 선택", style="Dialog.TLabelframe", padding=14)
        record_group.grid(row=2, column=0, sticky="ew", pady=(0, 16))
        record_group.columnconfigure(1, weight=1)
        ttk.Label(record_group, text="레코드 셋 :", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=4)
        set_box = ttk.Combobox(record_group, textvariable=record_set_var,
                               values=("체크 행", "모두 인쇄") if db_connected else ("모두 인쇄",),
                               state="readonly" if db_connected else "disabled", width=26)
        set_box.grid(row=0, column=1, sticky="w", padx=16, pady=4)
        ttk.Label(record_group, text="인쇄할 레코드 :", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(record_group, textvariable=record_range_var, width=28,
                  state="normal" if db_connected else "disabled").grid(row=1, column=1, sticky="w", padx=16, pady=4)
        ttk.Label(record_group, text="Ex) 1,3,5-10,20...", style="DialogHint.TLabel").grid(row=2, column=0, sticky="w", pady=2)
        ttk.Button(record_group, text="레코드 보기", command=self.open_data_source_window,
                   style="Dialog.TButton", state="normal" if db_connected else "disabled").grid(
            row=3, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        if db_connected and not self.selected_data_indexes and record_set_var.get() == "체크 행":
            ttk.Label(body, text="체크된 행이 없습니다. 레코드 보기에서 출력할 행을 먼저 체크하세요.",
                      style="DialogHint.TLabel").grid(row=3, column=0, sticky="w", pady=(0, 8))

        def collect_request():
            indexes = set(self.selected_data_indexes)
            try:
                if db_connected and record_range_var.get().strip():
                    indexes = set()
                    limit = len(self.db_rows)
                    for part in record_range_var.get().split(","):
                        start, separator, end = part.partition("-")
                        first = int(start)
                        last = int(end) if separator else first
                        if not 1 <= first <= last <= limit:
                            raise ValueError("레코드 범위를 확인하세요.")
                        indexes.update(range(first - 1, last))
                elif db_connected and record_set_var.get() == "모두 인쇄":
                    indexes = set(range(len(self.db_rows)))
                if db_connected and not indexes:
                    raise ValueError("인쇄할 레코드를 선택하세요.")
                copies = None if has_rules else parse_print_quantity(copies_var.get())
                rows = [self.db_rows[index] for index in sorted(indexes)] if db_connected else self.selected_data_rows()
                if qty_field_var.get():
                    field_index = qty_box.current()
                    if not 0 <= field_index < len(headers):
                        raise ValueError("매수 필드를 선택하세요.")
                    field = headers[field_index]
                    rows = [dict(row, print_qty=str(parse_print_quantity(row.get(field, ""))))
                            for row in rows if str(row.get(field, "")).strip() not in {"", "0"}]
                    if not rows:
                        raise ValueError("출력 매수가 있는 레코드가 없습니다.")
                    copies = None
            except ValueError as exc:
                messagebox.showerror("인쇄", str(exc), parent=dialog)
                return None
            return rows, copies

        def print_request() -> None:
            request = collect_request()
            if request is None:
                return
            rows, copies = request
            use_field = qty_field_var.get()
            file_output = file_var.get()
            dialog.destroy()
            self.run_output_test(send_to_printer=not file_output, print_quantity=copies,
                                 output_rows=rows, use_row_quantities=use_field)

        def preview_request() -> None:
            request = collect_request()
            if request is None:
                return
            rows, copies = request
            try:
                quantities = [parse_print_quantity(copies if copies is not None else row.get("print_qty") or "1")
                              for row in rows]
                generated, _ = self._generated_output_rows(rows, quantities, reserve=False)
                previous = self.preview_row
                try:
                    self.preview_row = generated[0]
                    image = self._render_preview_image_current_row(copies_on_sheet=parse_print_quantity(generated[0]["print_qty"]))
                finally:
                    self.preview_row = previous
            except (OSError, ValueError) as exc:
                messagebox.showwarning("미리보기", str(exc), parent=dialog)
                return
            self.show_label_preview(parent=dialog, image=image, caption=f"첫 라벨 · 레코드 {len(rows)}건 · 총 {sum(quantities)}장")

        buttons = dialog._fixed_actions
        ttk.Checkbutton(buttons, text="파일로 인쇄", variable=file_var).pack(side="left")
        ttk.Button(buttons, text="취소", command=dialog.destroy, style="Dialog.TButton").pack(side="right")
        ttk.Button(buttons, text="인쇄", command=print_request, style="DialogPrimary.TButton").pack(side="right", padx=(0, 8))
        ttk.Button(buttons, text="미리보기", command=preview_request, style="Dialog.TButton").pack(side="right", padx=(0, 8))
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()

    def _refresh_printer_status(self) -> None:
        self._printer_port_lookup = None
        try:
            printer = load_config(self.config_path).printer
        except (OSError, ValueError, ConfigError, ConfigParserError):
            self.printer_status_var.set("프린터 설정 확인 필요")
            self.printer_model_var.set("—")
            self.printer_port_var.set("—")
            return

        device = " / ".join(filter(None, (printer.brand.upper(), printer.model)))
        self.printer_model_var.set(device)
        if printer.mode == "network":
            self.printer_status_var.set(printer.model or printer.brand.upper())
            self.printer_port_var.set(f"{printer.ip}:{printer.port}" if printer.ip and printer.port else "미지정")
            return

        name = printer.windows_printer_name
        self.printer_status_var.set(name or "프린터 미지정")
        self.printer_port_var.set("확인 중…" if name else "미지정")
        if not name:
            return
        # Windows spooler queries can block on a disconnected print server.
        result: Queue[str] = Queue()
        self._printer_port_lookup = result
        deadline = monotonic() + 3
        threading.Thread(target=lambda: result.put(get_windows_printer_port(name)), daemon=True).start()

        def poll_port() -> None:
            if self._printer_port_lookup is not result:
                return
            try:
                port = result.get_nowait()
            except Empty:
                if monotonic() < deadline:
                    self.after(100, poll_port)
                    return
                port = ""
            self._printer_port_lookup = None
            self.printer_port_var.set(port or "확인 불가")

        self.after(100, poll_port)

    def _refresh_designer_status(self, *, load_printer: bool = False) -> None:
        if load_printer:
            self._refresh_printer_status()
        label = self.template.get("label", {}) if isinstance(self.template, dict) else {}
        try:
            width = float(label.get("width_mm", DEFAULT_LABEL_WIDTH_MM))
            height = float(label.get("height_mm", DEFAULT_LABEL_HEIGHT_MM))
            self.paper_status_var.set(f"용지 너비: {width:.2f} mm    용지 높이: {height:.2f} mm")
        except (TypeError, ValueError):
            self.paper_status_var.set("용지 확인 필요")
        if self.data_source_path is None:
            self.db_status_var.set("DB 미연결")
        else:
            self.db_status_var.set(f"DB {self.data_source_path.name} · {len(self.db_rows)}행")
        self._refresh_menu_states()

    def _select_all_objects(self) -> None:
        ids = [str(item["id"]) for item in self.elements if not item.get("template_role")]
        self.selected_id = ids[-1] if ids else None
        self.selected_ids = set(ids)
        self.load_selected_properties()
        self.redraw()
        self.status_var.set(f"개체 {len(ids)}개를 선택했습니다.")

    def _wheel_zoom(self, delta: int) -> str:
        if delta:
            self.change_zoom(1 if delta > 0 else -1)
        return "break"

    def _editable_text(self) -> list[dict[str, object]]:
        return [item for item in self._selected_elements()
                if not item.get("locked") and item.get("type") in TEXT_ELEMENT_TYPES]

    def _toggle_text_style(self, key: str) -> None:
        items = self._editable_text()
        if not items:
            self.status_var.set("서식을 변경할 텍스트를 선택하세요.")
            return
        enable = not all(item.get(key) for item in items)
        self._record_history()
        for item in items:
            if enable or key == "reverse":
                item[key] = enable
            else:
                item.pop(key, None)
        self.load_selected_properties()
        self.redraw()

    def apply_toolbar_text_format(self, *, align: str | None = None, change: str = "all") -> None:
        selected = [
            element for element in self._selected_elements()
            if not element.get("locked")
            and str(element.get("type")) in TEXT_ELEMENT_TYPES | {"barcode", "qr"}
        ]
        if not selected:
            self.status_var.set("글꼴을 바꿀 텍스트·바코드 개체를 선택하세요.")
            self.load_selected_properties()
            return
        font_name = self.font_name_var.get().strip() or DEFAULT_FONT_NAME
        for element in selected:
            previous = (element.get("font_name"), element.get("font_size"), element.get("align"))
            if change in {"name", "all"}:
                element["font_name"] = font_name
            if change in {"size", "all"}:
                element["font_size"] = _font_points(self.font_var.get(), str(element.get("type")),
                                                   float(element.get("font_size", 10)))
            if align in ALIGNMENTS:
                element["align"] = align
            if previous != (element.get("font_name"), element.get("font_size"), element.get("align")):
                element.pop("fit_source_ink", None)
                if change == "size" and element.get("review_source") == "btw":
                    element["fit_text_to_box"] = False
        self.load_selected_properties()
        self.redraw()
        self.status_var.set(f"개체 {len(selected)}개의 글꼴 서식을 적용했습니다.")

    def _build_tool_panel(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        ttk.Label(parent, text="개체 도구", style="SidePanelTitle.TLabel").grid(row=0, column=0, sticky="ew", pady=(0, 8))
        tools = (
            ("텍스트", lambda: self.add_element("text")),
            ("여러 줄", lambda: self.add_element("multiline_text")),
            ("1D 바코드", lambda: self.add_element("barcode")),
            ("2D 코드", lambda: self.add_barcode_element("qr")),
            ("그림", self.add_image_element), ("박스", lambda: self.add_element("box")),
            ("선", lambda: self.add_element("line")), ("표", lambda: self.add_element("table")),
        )
        size = max(20, round(24 * self.winfo_fpixels("1i") / 96))
        self._tool_icons = {name: ImageTk.PhotoImage(render_tool_icon(name, size), master=self) for name in TOOL_ICON_NAMES}
        for row, ((label, command), name) in enumerate(zip(tools, TOOL_ICON_NAMES), 1):
            ttk.Button(parent, text=label, image=self._tool_icons[name], compound="left", command=command, style="Tool.TButton").grid(row=row, column=0, sticky="ew", pady=3)
        ttk.Label(parent, text="도안 가져오기", style="SidePanelTitle.TLabel").grid(row=9, column=0, sticky="ew", pady=(16, 8))
        for row, (label, command, style) in enumerate((
            ("도안 불러오기", self.add_label_image_element, "Tool.TButton"),
            ("도안 적용", self.start_apply_design_template, "Tool.TButton"),
            ("인식 값 전체 확인", self.open_ocr_review_dialog, "Blue.TButton"),
        ), 10):
            ttk.Button(parent, text=label, command=command, style=style).grid(row=row, column=0, sticky="ew", pady=3)

    def _icon_button(self, parent: tk.Misc, icon: str, tooltip: str, command, *, style: str = "Icon.TButton") -> ttk.Button:
        image = designer_icon(icon, parent)
        button = ttk.Button(parent, image=image, command=command, style=style)
        button._icon_image = image  # type: ignore[attr-defined]
        button._tooltip_text = tooltip  # type: ignore[attr-defined]
        self._attach_tooltip(button, tooltip)
        return button

    def _attach_tooltip(self, widget: tk.Misc, text: str) -> None:
        tip: dict[str, tk.Toplevel | None] = {"window": None}

        def show(_event=None) -> None:
            if tip["window"] is not None:
                return
            window = tk.Toplevel(widget)
            window.overrideredirect(True)
            tk.Label(window, text=text, bg="#ffffe1", fg="#000000", relief="solid", borderwidth=1,
                     font=TYPOGRAPHY.caption, padx=6, pady=2).pack()
            window.geometry(f"+{widget.winfo_rootx()}+{widget.winfo_rooty() + widget.winfo_height() + 2}")
            tip["window"] = window

        def hide(_event=None) -> None:
            if tip["window"] is not None:
                tip["window"].destroy()
                tip["window"] = None

        widget.bind("<Enter>", show, add="+")
        widget.bind("<Leave>", hide, add="+")
        widget.bind("<ButtonPress>", hide, add="+")

    def _build_canvas_toolbar(self, parent: ttk.Frame) -> None:
        # R01 order: file group / edit group / object group / zoom+align group.
        groups = (
            (("new", "새로 만들기", self.new_label), ("open", "열기", self.open_template),
             ("save", "저장", self.save_template), ("paper", "용지 설정", self.open_paper_settings),
             ("db", "데이터베이스 연결", self.connect_data_source_async),
             ("print", "인쇄", self.open_print_dialog), ("preview", "미리보기", self.show_label_preview)),
            (("cut", "잘라내기", self.cut_selected), ("copy", "복사", self.copy_selected),
             ("paste", "붙여넣기", self.paste_objects),
             ("undo", "실행 취소", self.undo), ("redo", "다시 실행", self.redo)),
            (("select", "선택 해제", self._deselect_all),
             ("eraser", "삭제", self.delete_selected),
             ("text", "텍스트", lambda: self.add_element("text")),
             ("multiline", "멀티라인 텍스트", lambda: self.add_element("multiline_text")),
             ("barcode", "바코드", lambda: self.add_element("barcode")),
             ("line", "선", lambda: self.add_element("line")),
             ("box", "사각형", lambda: self.add_element("box")),
             ("image", "그림", self.add_image_element),
             ("ocr", "OCR 도안 인식", self.open_ocr_tools),
             ("table", "표", lambda: self.add_element("table")),
             ("grid", "격자 표시/숨기기", self._toggle_grid)),
            (("zoom_in", "확대", lambda: self.change_zoom(1)),
             ("zoom_out", "축소", lambda: self.change_zoom(-1)),
             ("zoom_fit", "화면 맞춤", self.fit_zoom),
             ("align_left", "왼쪽 맞춤", self.align_selected_left),
             ("align_top", "위쪽 맞춤", self.align_selected_top)),
        )
        bar = ttk.Frame(parent, style="DesignerToolbar.TFrame")
        bar.grid(row=0, column=0, sticky="ew")
        for group_index, group in enumerate(groups):
            if group_index:
                ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=3, pady=2)
            for icon, tooltip, command in group:
                button = self._icon_button(bar, icon, tooltip, command)
                button.pack(side="left", padx=0)

        format_row = ttk.Frame(parent, style="DesignerToolbar.TFrame", padding=(0, 4, 0, 0))
        format_row.grid(row=1, column=0, sticky="ew")
        font_combo = ttk.Combobox(
            format_row, textvariable=self.font_name_var, values=self.font_choices,
            state="readonly", width=18,
        )
        font_combo.pack(side="left", padx=(0, 4))
        font_combo.bind("<<ComboboxSelected>>", lambda _event: self.apply_toolbar_text_format(change="name"))
        size_combo = ttk.Combobox(
            format_row, textvariable=self.font_var,
            values=tuple(str(size) for size in range(6, 49)), width=5,
        )
        size_combo.pack(side="left", padx=(0, 8))
        size_combo.bind("<FocusIn>", lambda _event: setattr(size_combo, "_before_edit", self.font_var.get()))

        def set_size(event):
            if event.type != tk.EventType.FocusOut or self.font_var.get() != getattr(size_combo, "_before_edit", ""):
                self.apply_toolbar_text_format(change="size")
                size_combo._before_edit = self.font_var.get()

        size_combo.bind("<<ComboboxSelected>>", set_size)
        size_combo.bind("<Return>", set_size)
        size_combo.bind("<FocusOut>", set_size)
        ttk.Separator(format_row, orient="vertical").pack(side="left", fill="y", padx=6, pady=2)
        self._style_toggles = {}
        for style_key, tip in (
            ("bold", "굵게 (Ctrl+B)"), ("italic", "기울임 (Ctrl+I)"), ("underline", "밑줄 (Ctrl+U)"),
            ("strikethrough", "취소선"), ("reverse", "흰 글자 · 검은 바탕"),
        ):
            icon = designer_icon("style_" + style_key, format_row)
            toggle = ttk.Checkbutton(format_row, image=icon, style="Toolbutton", takefocus=False,
                                     command=lambda key=style_key: self._toggle_text_style(key))
            toggle._icon_image = icon
            toggle._tooltip_text = tip
            self._attach_tooltip(toggle, tip)
            toggle.pack(side="left", padx=1)
            self._style_toggles[style_key] = toggle
        ttk.Separator(format_row, orient="vertical").pack(side="left", fill="y", padx=6, pady=2)
        self._align_buttons = []
        for align, label in ALIGNMENTS.items():
            button = self._icon_button(
                format_row, f"textalign_{align}", f"텍스트 {label} 맞춤",
                lambda align=align: self.apply_toolbar_text_format(align=align, change="align"),
            )
            button.pack(side="left", padx=(2, 0))
            self._align_buttons.append(button)
        ttk.Separator(format_row, orient="vertical").pack(side="left", fill="y", padx=6, pady=2)
        for title, tip, fn in (
            ("OCR", "이미지에서 글자·바코드 인식 (Ctrl+Shift+O)", self.open_ocr_tools),
            ("도구 상자", "왼쪽 도구 상자 표시/숨기기", lambda: self.toggle_side_panel("tools")),
            ("DB", "데이터베이스 패널 표시/숨기기", lambda: self.toggle_side_panel("data")),
        ):
            button = ttk.Button(format_row, text=title, width=-5, style="Classic.TButton", command=fn)
            button._tooltip_text = tip
            self._attach_tooltip(button, tip)
            button.pack(side="left", padx=(1, 2))
        self.media_summary_var = tk.StringVar()
        self.selection_hint_var = tk.StringVar(value="개체를 선택하세요 · 더블클릭하여 편집")

    def _deselect_all(self) -> None:
        self.selected_id = None
        self.selected_ids = set()
        self.load_selected_properties()
        self.redraw()

    def _toggle_grid(self) -> None:
        self.show_grid_var.set(not self.show_grid_var.get())
        self.redraw()

    def _build_data_panel(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(2, weight=1)
        ttk.Label(parent, text="데이터 소스", style="SidePanelTitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(parent, textvariable=self.data_source_label_var, style="Status.TLabel").grid(row=0, column=0, sticky="e", padx=(0, 8))
        search_row = ttk.Frame(parent, style="SidePanel.TFrame")
        search_row.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        search_row.columnconfigure(1, weight=1)
        ttk.Label(search_row, text="DB 전체 검색", style="Status.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 8))
        search_entry = ttk.Entry(search_row, textvariable=self.data_search_var)
        search_entry.grid(row=0, column=1, sticky="ew")
        search_entry.bind("<Return>", self.search_data_source)
        search_entry.bind("<KeyRelease>", self.filter_data_source_on_key_release)
        ttk.Button(search_row, text="검색", command=self.search_data_source, style="Secondary.TButton").grid(row=0, column=2, sticky="e", padx=(8, 0))
        ttk.Button(search_row, text="초기화", command=self.clear_data_source_search, style="Secondary.TButton").grid(row=0, column=3, sticky="e", padx=(6, 0))
        ttk.Label(search_row, textvariable=self.data_search_hint_var, style="Status.TLabel").grid(row=1, column=1, columnspan=3, sticky="w", pady=(4, 0))
        action_row = ttk.Frame(parent, style="SidePanel.TFrame")
        action_row.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        action_row.columnconfigure(0, weight=1)
        tools_row = ttk.Frame(action_row, style="SidePanel.TFrame")
        tools_row.grid(row=0, column=0, sticky="ew")
        ttk.Label(tools_row, textvariable=self.record_count_var, style="Status.TLabel").pack(side="left", padx=(0, 8))
        ttk.Button(tools_row, text="전체 선택", command=self.select_all_data_rows, style="Secondary.TButton").pack(side="left", padx=(0, 6))
        ttk.Button(tools_row, text="선택 해제", command=self.clear_selected_data_rows, style="Secondary.TButton").pack(side="left", padx=(0, 6))
        ttk.Button(tools_row, text="새로고침", command=self.reload_db, style="Secondary.TButton").pack(side="left")
        completion_row = ttk.Frame(action_row, style="SidePanel.TFrame")
        completion_row.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        completion_row.columnconfigure(0, weight=1)
        ttk.Label(completion_row, textvariable=self.queue_status_var, style="Status.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(completion_row, text="취소", command=lambda: self.close_data_source_window(apply=False), style="Secondary.TButton").grid(row=0, column=1, sticky="e", padx=(0, 6))
        ttk.Button(completion_row, text="적용", command=self.close_data_source_window, style="Primary.TButton").grid(row=0, column=2, sticky="e")

        columns = list(DB_HEADERS)
        data_table = ttk.Frame(parent, style="Surface.TFrame")
        data_table.grid(row=2, column=0, sticky="nsew", pady=(10, 0))
        data_table.rowconfigure(0, weight=1)
        data_table.columnconfigure(0, weight=1)
        self.data_tree = ttk.Treeview(data_table, columns=columns, show="tree headings", height=5, selectmode="browse")
        self.data_tree.heading("#0", text="선택")
        self.data_tree.column("#0", width=54, minwidth=54, stretch=False, anchor="center")
        column_labels = {field: FIELD_LABELS.get(field, field) for field in columns}
        for field in columns:
            self.data_tree.heading(field, text=column_labels[field])
            self.data_tree.column(field, width=118 if field != "item_name" else 210, minwidth=80, stretch=True)
        data_y_scroll = ttk.Scrollbar(data_table, orient="vertical", command=self.data_tree.yview)
        data_x_scroll = ttk.Scrollbar(data_table, orient="horizontal", command=self.data_tree.xview)
        self.data_tree.configure(yscrollcommand=data_y_scroll.set, xscrollcommand=data_x_scroll.set)
        self.data_tree.grid(row=0, column=0, sticky="nsew")
        data_y_scroll.grid(row=0, column=1, sticky="ns")
        data_x_scroll.grid(row=1, column=0, sticky="ew")
        self.data_tree.bind("<<TreeviewSelect>>", lambda event: self.select_data_tree_row(event.widget))
        self.data_tree.bind("<Button-1>", self.toggle_data_tree_selection)
        self.data_tree.bind("<space>", self.toggle_focused_data_tree_selection)

    def open_data_source_window(self) -> None:
        if self.data_source_path is None:
            messagebox.showwarning("데이터 소스", "DB를 먼저 연결하세요.")
            return
        if self.data_source_window is not None and self.data_source_window.winfo_exists():
            self.data_source_window.deiconify()
            self.data_source_window.lift()
            self.data_source_window.focus_force()
            return
        dialog = tk.Toplevel(self)
        self.data_source_window = dialog
        self._data_selection_snapshot = (set(self.selected_data_indexes), self.preview_row)
        dialog.title("레코드 선택")
        set_initial_window_size(
            dialog,
            preferred_width=1180,
            preferred_height=720,
            minimum_width=760,
            minimum_height=520,
        )
        classic_dialog_window(dialog)
        dialog.transient(self)
        apply_window_icon(dialog, base_dir=self.base_dir, install_dir=self.install_dir)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(0, weight=1)
        frame = ttk.Frame(dialog, style="Dialog.TFrame", padding=(16, 12, 16, 12))
        frame.grid(row=0, column=0, sticky="nsew")
        self._build_data_panel(frame)

        dialog.protocol("WM_DELETE_WINDOW", lambda: self.close_data_source_window(apply=False))
        dialog.bind("<Escape>", lambda _event: self.close_data_source_window(apply=False))
        self.refresh_data_panel()

    def close_data_source_window(self, *, apply: bool = True) -> None:
        snapshot = self.__dict__.pop("_data_selection_snapshot", None)
        if not apply and snapshot is not None:
            self.selected_data_indexes, self.preview_row = snapshot
            self.refresh_data_panel()
            self.redraw()
        dialog = self.__dict__.get("data_source_window")
        if dialog is None or not dialog.winfo_exists():
            self.data_source_window = None
            self.data_tree = None
            return
        self.data_tree = None
        self.queue_tree = None
        self.data_source_window = None
        dialog.destroy()

    def _build_property_panel(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        ttk.Label(parent, text="상품 DB", style="SidePanelTitle.TLabel").grid(row=0, column=0, sticky="ew")

        connection_group = ttk.Frame(parent, style="PropertyGroup.TFrame")
        connection_group.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        connection_group.columnconfigure(0, weight=1)
        connection_group.columnconfigure(1, weight=1)
        ttk.Label(connection_group, text="상품 엑셀 상태", style="PropertyGroupTitle.TLabel").grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        tk.Label(
            connection_group,
            textvariable=self.data_source_label_var,
            bg=COLORS.surface,
            fg=COLORS.text_secondary,
            font=TYPOGRAPHY.caption,
            justify="left",
            anchor="w",
            wraplength=240,
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Button(connection_group, text="상품 엑셀 연결", command=self.connect_data_source_async, style="Tool.TButton").grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.data_source_button = ttk.Button(connection_group, text="상품 선택", command=self.open_data_source_window, style="Blue.TButton", state="disabled")
        self.data_source_button.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.disconnect_button = ttk.Button(connection_group, text="연결 해제", command=lambda: self.disconnect_data_source(confirm=True), style="Secondary.TButton")
        self.disconnect_button.grid(row=4, column=0, sticky="ew", padx=(0, 4))
        self.reload_button = ttk.Button(connection_group, text="엑셀 새로고침", command=self.reload_db, style="Tool.TButton")
        self.reload_button.grid(row=4, column=1, sticky="ew", padx=(4, 0))

        mapping_group = ttk.Frame(parent, style="PropertyGroup.TFrame")
        mapping_group.grid(row=3, column=0, sticky="ew", pady=(0, 14))
        mapping_group.columnconfigure(0, weight=1)
        ttk.Label(mapping_group, text="선택 개체 DB 연결", style="PropertyGroupTitle.TLabel").grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(mapping_group, textvariable=self.db_object_status_var, style="Status.TLabel", wraplength=240).grid(row=1, column=0, sticky="w", pady=(0, 6))
        self.field_label = ttk.Label(mapping_group, text="연결할 DB 열")
        self.field_label.grid(row=2, column=0, sticky="w", pady=(5, 3))
        self.field_combo = ttk.Combobox(mapping_group, textvariable=self.field_option_var, values=["연결 안 함"], state="disabled")
        self.field_combo.grid(row=3, column=0, sticky="ew")
        self.field_combo.bind("<<ComboboxSelected>>", lambda _event: self._apply_selected_data_field())
        ttk.Label(mapping_group, textvariable=self.db_mapping_help_var, style="Status.TLabel", wraplength=240).grid(row=4, column=0, sticky="w", pady=(6, 0))

        preview_group = ttk.Frame(parent, style="PropertyGroup.TFrame")
        preview_group.grid(row=4, column=0, sticky="nsew")
        preview_group.columnconfigure(0, weight=1)
        ttk.Label(preview_group, text="현재 행 값", style="PropertyGroupTitle.TLabel").grid(row=0, column=0, sticky="ew", pady=(0, 6))
        preview_table = ttk.Frame(preview_group, style="Surface.TFrame")
        preview_table.grid(row=1, column=0, sticky="nsew")
        preview_table.columnconfigure(0, weight=1)
        preview_table.rowconfigure(0, weight=1)
        self.db_preview_tree = ttk.Treeview(preview_table, columns=("field", "value"), show="headings", height=7, selectmode="none")
        self.db_preview_tree.heading("field", text="DB 열")
        self.db_preview_tree.heading("value", text="현재 값")
        self.db_preview_tree.column("field", width=92, minwidth=70, stretch=False)
        self.db_preview_tree.column("value", width=148, minwidth=90, stretch=True)
        preview_scroll = ttk.Scrollbar(preview_table, orient="vertical", command=self.db_preview_tree.yview)
        self.db_preview_tree.configure(yscrollcommand=preview_scroll.set)
        self.db_preview_tree.grid(row=0, column=0, sticky="nsew")
        preview_scroll.grid(row=0, column=1, sticky="ns")
        self.property_widgets = {}

    def toggle_side_panel(self, side: str) -> None:
        if side == "tools":
            self.tools_panel_visible = not self.tools_panel_visible
            card = self._tools_card
            column = 0
            visible = self.tools_panel_visible
            self.tools_panel_text_var.set("도구 숨기기" if visible else "도구 보이기")
        else:
            self.data_panel_visible = not self.data_panel_visible
            card = self._properties_card
            column = 2
            visible = self.data_panel_visible
            self.data_panel_text_var.set("DB 숨기기" if visible else "DB 보이기")
        if visible:
            card.grid()
        else:
            card.grid_remove()
        compact = self._workbench_body.winfo_width() < 1160
        minsize = (210 if compact else 220) if side == "tools" else (280 if compact else 288)
        self._workbench_body.columnconfigure(column, minsize=minsize if visible else 0)
        self.update_idletasks()
        self.redraw()

    def _load_initial_template(self) -> dict[str, object]:
        if self.template_path.exists():
            try:
                if self.template_path.name.casefold() == "default_label.json":
                    template, recovery_path = ensure_blank_default_template(self.template_path, self.config_path)
                    if recovery_path is not None:
                        self._initial_template_notice = f"기존 기본 템플릿 디자인을 복구 파일로 보존했습니다.\n\n{recovery_path}"
                    return template
                template = _load_editor_document(self.template_path, config_path=self.__dict__.get("config_path"))
                if self.initial_template_path is None:
                    template = apply_configured_label_size(template, self.config_path)
                    return template
                return template
            except Exception as exc:
                self._initial_template_error = f"{self.template_path}\n\n{exc}"
        elif self.initial_template_path is not None:
            self._initial_template_error = f"파일을 찾을 수 없습니다.\n\n{self.template_path}"
        template = default_template_from_config(self.config_path)
        if self.initial_template_path is None:
            self._save_initial_default_template(template)
        return template

    def _save_initial_default_template(self, template: dict[str, object]) -> None:
        try:
            _atomic_write_json(self.template_path, template)
        except OSError:
            pass

    def _current_payload_signature(self) -> str:
        return _template_signature(self.template.get("label", {}), self.elements, self.template)

    def _history_snapshot(self) -> dict[str, object]:
        return {
            "label": copy.deepcopy(self.template["label"]),
            "elements": copy.deepcopy(self.elements),
            "selected_id": self.selected_id if hasattr(self, "selected_id") else None,
            "selected_ids": sorted(self.__dict__.get("selected_ids", set())),
            "value_rules": copy.deepcopy(self.template.get("value_rules", [])),
            "data_source": copy.deepcopy(self.template.get("data_source", {})),
            "value_profile_id": self.template.get("value_profile_id", ""),
        }

    def _reset_history(self) -> None:
        self._history = [self._history_snapshot()]
        self._history_index = 0

    def _record_history(self) -> None:
        if not hasattr(self, "_history") or self._history_restoring or self._history_suspended or self.drag_state:
            return
        snapshot = self._history_snapshot()
        current = self._history[self._history_index]
        if _template_signature(snapshot["label"], snapshot["elements"], snapshot) == _template_signature(current["label"], current["elements"], current):
            return
        del self._history[self._history_index + 1:]
        self._history.append(snapshot)
        if len(self._history) > 51:
            self._history.pop(0)
        self._history_index = len(self._history) - 1
        self._save_recovery()

    def _restore_history(self, index: int) -> None:
        if index < 0 or index >= len(self._history):
            return
        self._history_restoring = True
        try:
            self._history_index = index
            snapshot = self._history[index]
            previous_profile = copy.deepcopy(self.template.get("data_source", {}))
            self.template["label"] = copy.deepcopy(snapshot["label"])
            self.elements = copy.deepcopy(snapshot["elements"])  # type: ignore[assignment]
            for key in ("value_rules", "data_source", "value_profile_id"):
                if snapshot.get(key):
                    self.template[key] = copy.deepcopy(snapshot[key])
                else:
                    self.template.pop(key, None)
            self.selected_id = snapshot["selected_id"]  # type: ignore[assignment]
            self.selected_ids = set(snapshot.get("selected_ids", []))  # type: ignore[arg-type]
            self._load_values_to_controls()
            if previous_profile != self.template.get("data_source", {}) and self.__dict__.get("tk") is not None:
                self.data_source_path = None
                self.db_rows = []
                self.preview_row = {}
                self.selected_data_indexes.clear()
                if self.template.get("data_source"):
                    self._restore_saved_data_source()
                self.refresh_data_panel()
            self.load_selected_properties()
            self.redraw()
        finally:
            self._history_restoring = False
        self._save_recovery()

    def undo(self) -> None:
        self._record_history()
        if self._history_index > 0:
            self._restore_history(self._history_index - 1)
            self.status_var.set("실행취소했습니다.")

    def redo(self) -> None:
        if self._history_index + 1 < len(self._history):
            self._restore_history(self._history_index + 1)
            self.status_var.set("다시실행했습니다.")

    def _on_undo_shortcut(self, event: tk.Event) -> str | None:
        return self._on_object_shortcut(event, self.undo)

    def _on_redo_shortcut(self, event: tk.Event) -> str | None:
        return self._on_object_shortcut(event, self.redo)

    def _on_object_shortcut(self, event: tk.Event, command: Callable[[], object]) -> str | None:
        if event.widget.winfo_toplevel() is not self or self.grab_current() not in (None, self):
            return None
        if str(event.widget.winfo_class()) in {"Entry", "TEntry", "TSpinbox", "TCombobox", "Spinbox", "Text"}:
            return None
        command()
        return "break"

    def _on_cut_shortcut(self, event: tk.Event) -> str | None:
        return self._on_object_shortcut(event, self.cut_selected)

    def _on_copy_shortcut(self, event: tk.Event) -> str | None:
        return self._on_object_shortcut(event, self.copy_selected)

    def _on_paste_shortcut(self, event: tk.Event) -> str | None:
        return self._on_object_shortcut(event, self.paste_objects)

    def _on_duplicate_shortcut(self, event: tk.Event) -> str | None:
        return self._on_object_shortcut(event, self.duplicate_selected)

    def cut_selected(self) -> None:
        if self.copy_selected():
            self.delete_selected()

    def copy_selected(self) -> bool:
        selected = self._selected_elements()
        if not selected:
            self.status_var.set("복사할 개체를 먼저 선택하세요.")
            return False
        try:
            value = encode_objects(selected, self.base_dir)
            self.clipboard_clear()
            self.clipboard_append(value)
        except (tk.TclError, ValueError, TypeError) as exc:
            messagebox.showwarning("개체 복사", f"복사하지 못했습니다. 다시 시도하세요.\n{exc}", parent=self)
            return False
        self._clipboard_last_value = value
        self._clipboard_paste_count = 0
        self.status_var.set(f"개체 {len(selected)}개를 복사했습니다. Ctrl+V로 붙여넣으세요.")
        return True

    def paste_objects(self) -> None:
        try:
            value = self.clipboard_get()
            elements = decode_objects(value)
            count = self.__dict__.get("_clipboard_paste_count", 0) if value == self.__dict__.get("_clipboard_last_value") else 0
            label = self.template["label"]
            copies = clone_objects(elements, float(label["width_mm"]), float(label["height_mm"]), 2 * (count + 1))
            copies = [_normalize_element(e) for e in copies]
        except (tk.TclError, ValueError, TypeError, OverflowError) as exc:
            self.status_var.set(str(exc))
            messagebox.showwarning("개체 붙여넣기", str(exc), parent=self)
            return
        self._record_history()
        self.elements.extend(copies)
        self.selected_ids = {str(e["id"]) for e in copies}
        self.selected_id = str(copies[-1]["id"])
        self._clipboard_last_value = value
        self._clipboard_paste_count = count + 1
        self.load_selected_properties()
        self.redraw()
        missing = []
        for e in copies:
            if e.get("image_path") and not Path(str(e["image_path"])).is_file():
                missing.append("이미지 파일")
            if e.get("field") and str(e["field"]) not in self.__dict__.get("data_source_headers", ()):
                missing.append("DB 열 연결")
        self.status_var.set(f"개체 {len(copies)}개를 붙여넣었습니다." + (" 확인 필요: " + ", ".join(sorted(set(missing))) if missing else ""))

    def _media_signature(self) -> str:
        try:
            return hashlib.sha256(self.config_path.read_bytes()).hexdigest()
        except OSError:
            return ""

    def _poll_printer_media(self) -> None:
        self._media_poll_after_id = None
        signature = self._media_signature()
        if signature != self._last_printer_signature:
            self._last_printer_signature = signature
            self._refresh_printer_status()
        if self.__dict__.get("_active_background_job") is None:
            if signature and signature != self.__dict__.get("_last_media_signature"):
                self._last_media_signature = signature
                try:
                    if not self._uses_document_print_media():
                        media = read_document_media(self.config_path)
                        self._apply_shared_media_size(media["width_mm"], media["height_mm"])
                except (OSError, ValueError, ConfigError, ConfigParserError) as exc:
                    self.status_var.set(f"용지 설정 확인 필요: {exc}")
        self._media_poll_after_id = self.after(800, self._poll_printer_media)

    def _apply_shared_media_size(self, width: int | float, height: int | float) -> bool:
        label = self.template["label"]
        if int(label.get("columns", 1)) > 1:
            return True
        orientation = (load_config(self.config_path).printer.print_orientation
                       if self.__dict__.get("config_path") is not None and self.config_path.is_file()
                       else str(label.get("print_orientation", "normal")))
        if (float(label["width_mm"]) == float(width) and float(label["height_mm"]) == float(height)
                and label.get("print_orientation", "normal") == orientation):
            return True
        _label_margins(dict(label, width_mm=width, height_mm=height))
        outside = outside_elements(self.elements, float(width), float(height))
        self._record_history()
        previous = copy.deepcopy(label)
        self._history_suspended += 1
        accepted = False
        try:
            self.template["label"] = dict(self.template["label"], width_mm=width, height_mm=height)
            if orientation != "normal" or "print_orientation" in previous:
                self.template["label"]["print_orientation"] = orientation
            self._load_values_to_controls()
            self.redraw()
            self.update_idletasks()
            accepted = not outside or self._confirm_media_overflow(previous, width, height, outside)
            if not accepted:
                self.template["label"] = previous
                self._load_values_to_controls()
                self.redraw()
        finally:
            self._history_suspended -= 1
        self.redraw()
        self.status_var.set(f"용지 규격 {width:g} × {height:g}mm를 적용했습니다." if accepted else "용지 규격 적용 취소 · 현재 설정과 도안 규격이 달라 인쇄 전 확인이 필요합니다.")
        return accepted

    def _confirm_media_overflow(self, previous, width, height, outside) -> bool:
        old_size = f"{previous['width_mm']:g} × {previous['height_mm']:g}mm"
        summary = f"{old_size} → {width:g} × {height:g}mm"
        details = [(index, element) for index, element in enumerate(self.elements, 1)
                   if element in outside]
        if self.__dict__.get("tk") is None:
            return messagebox.askyesno("라벨 크기 변경 확인",
                                       f"{summary}\n개체 {len(details)}개가 용지 밖으로 나갑니다.", parent=self)
        dialog = tk.Toplevel(self)
        dialog.title("라벨 크기 변경 확인")
        classic_dialog_window(dialog)
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=summary, style="Title.TLabel").pack(anchor="w")
        ttk.Label(body, text="개체를 선택하면 도안에서 위치를 확인할 수 있습니다.").pack(anchor="w", pady=8)
        listing = tk.Listbox(body, width=62, height=min(8, len(details)), exportselection=False)
        listing.pack(fill="both", expand=True)
        for number, element in details:
            name = element.get("name") or element.get("type", "개체")
            problem = element_boundary_problem(element, width, height)
            listing.insert("end", f"{number}번 {name}  {problem}")
        selected_id, selected_ids = self.selected_id, self.selected_ids

        def highlight(_event=None):
            selected = listing.curselection()
            if selected:
                self.selected_id = str(details[selected[0]][1]["id"])
                self.selected_ids = {self.selected_id}
                self.redraw()

        accepted = False

        def apply():
            nonlocal accepted
            accepted = True
            dialog.destroy()

        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(12, 0))
        ttk.Button(actions, text="취소", command=dialog.destroy, style="Dialog.TButton").pack(side="right")
        ttk.Button(actions, text="규격 적용 후 배치 수정", command=apply, style="DialogPrimary.TButton").pack(side="right", padx=(0, 8))
        listing.bind("<<ListboxSelect>>", highlight)
        listing.selection_set(0)
        highlight()
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()
        listing.focus_set()
        self.wait_window(dialog)
        if not accepted:
            self.selected_id, self.selected_ids = selected_id, selected_ids
        return accepted

    def _uses_document_print_media(self) -> bool:
        parser = ConfigParser(interpolation=None)
        parser.read(self.config_path, encoding="utf-8-sig")
        return parser.getboolean("designer", "use_document_media", fallback=False)

    def _resolve_document_media(self, template: dict[str, object]) -> dict[str, object] | None:
        if (not self.__dict__.get("_media_watch_enabled") or not self.config_path.is_file()
                or self._uses_document_print_media()):
            return template
        media = read_document_media(self.config_path)
        width, height = media["width_mm"], media["height_mm"]
        label = template["label"]
        if int(label.get("columns", 1)) > 1:
            return template
        if (float(label["width_mm"]) == width and float(label["height_mm"]) == height
                and label.get("print_orientation", "normal") == media["print_orientation"]):
            return template
        choice = messagebox.askyesnocancel(
            "도안과 용지 규격 확인",
            f"도안: {label['width_mm']} × {label['height_mm']}mm\n현재 용지: {width} × {height}mm\n\n"
            "예: 도안 규격으로 공통 용지 설정 적용\n아니오: 현재 용지 규격 사용\n취소: 도안 열기 취소", parent=self)
        if choice is None:
            return None
        if choice:
            save_document_media(self.config_path, label)
            self._last_media_signature = self._media_signature()
        else:
            result = copy.deepcopy(template)
            result["label"] = dict(label, **media)
            outside = outside_elements(list(result["elements"]), width, height)
            if outside and not self._preview_outside_document(result, label, outside):
                return None
            return result
        return template

    def _preview_outside_document(self, candidate: dict[str, object], original_label: dict, outside: list) -> bool:
        previous_template, previous_elements = self.template, self.elements
        previous_selection = self.selected_id, self.selected_ids
        self._history_suspended += 1
        try:
            self.template = candidate
            self.elements = list(candidate["elements"])
            self._load_values_to_controls()
            self.redraw()
            self.update_idletasks()
            label = candidate["label"]
            return self._confirm_media_overflow(original_label, label["width_mm"], label["height_mm"], outside)
        finally:
            self.template, self.elements = previous_template, previous_elements
            self.selected_id, self.selected_ids = previous_selection
            self._load_values_to_controls()
            self.redraw()
            self._history_suspended -= 1

    def _check_initial_document_media(self) -> None:
        try:
            original = copy.deepcopy(self.template)
            template = self._resolve_document_media(original)
            if template is not None and self._uses_document_print_media():
                return
            if template is None:
                self.status_var.set("도안 규격 적용 취소 · 용지 설정을 확인한 뒤 인쇄하세요.")
                return
            size = template["label"]
            self._apply_shared_media_size(size["width_mm"], size["height_mm"])
        except (OSError, ValueError) as exc:
            messagebox.showwarning("용지 설정", str(exc), parent=self)

    def _ensure_media_before_output(self) -> bool:
        if not self.__dict__.get("_media_watch_enabled"):
            return True
        try:
            if self._uses_document_print_media():
                return True
            media = read_document_media(self.config_path)
            return self._apply_shared_media_size(media["width_mm"], media["height_mm"])
        except (OSError, ValueError) as exc:
            messagebox.showwarning("용지 설정 확인", str(exc), parent=self)
            return False

    def _recovery_path(self, template_path: Path | None = None) -> Path:
        path = (template_path or self.template_path).resolve()
        identity_text = str(path)
        untitled_id = self.__dict__.get("_untitled_recovery_id")
        if untitled_id and path == (self.template_dir / "default_label.json").resolve():
            identity_text += untitled_id
        identity = hashlib.sha256(identity_text.encode("utf-8")).hexdigest()[:16]
        return self.base_dir / "out" / f".designer_recovery_{identity}.json"

    def _clear_recovery(self, template_path: Path | None = None) -> None:
        if "base_dir" not in self.__dict__ or "template_path" not in self.__dict__:
            return
        self._recovery_path(template_path).unlink(missing_ok=True)

    def _save_recovery(self) -> None:
        if self.__dict__.get("_recovery_prompt_pending", False) or self.__dict__.get("_startup_recovery_error"):
            return  # Keep the previous session intact until the startup prompt.
        if not self._has_unsaved_changes():
            self._clear_recovery()
            return
        try:
            _atomic_write_json(
                self._recovery_path(),
                {"version": 1, "template_path": str(self.template_path.resolve()), "snapshot": self._history_snapshot()},
            )
        except OSError as exc:
            if not self._recovery_write_failed:
                self._recovery_write_failed = True
                messagebox.showwarning("자동 복구 저장 실패", f"자동 복구 파일을 저장하지 못했습니다. 직접 저장하세요.\n{exc}", parent=self)

    def _offer_recovery(self) -> None:
        if "base_dir" not in self.__dict__ or "template_path" not in self.__dict__:
            return
        path = self._recovery_path()
        startup = self.__dict__.get("_recovery_prompt_pending", False)
        self._recovery_prompt_pending = False
        if startup:
            if self.__dict__.get("_startup_recovery_error"):
                messagebox.showwarning("자동 복구 파일 접근 오류", "이전 복구 파일을 읽지 못했습니다. 해당 파일을 보존하기 위해 자동 복구 저장을 중지했습니다. 작업은 다른 이름으로 직접 저장하고 파일 권한을 확인한 뒤 프로그램을 다시 여세요.", parent=self)
                return
            if path != self._startup_recovery_path:
                self._save_recovery()
                return
            content = self._startup_recovery_bytes
            if content is None:
                self._save_recovery()
                return
        if not path.exists():
            return
        try:
            payload = json.loads(content.decode("utf-8") if startup else path.read_text(encoding="utf-8"))
            if payload.get("template_path") != str(self.template_path.resolve()):
                return
            snapshot = payload["snapshot"]
            recovered = normalize_template(snapshot)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showwarning("자동 복구 파일 오류", f"복구 파일을 읽을 수 없습니다. 기존 라벨은 유지됩니다.\n{exc}", parent=self)
            return
        if _template_signature(snapshot["label"], snapshot["elements"], snapshot) == self._saved_payload_signature:
            self._clear_recovery()
            return
        if not messagebox.askyesno(
            "저장 전 작업 복구",
            "이 라벨의 저장 전 작업이 남아 있습니다. 화면에 복구할까요?\n기존 저장 파일은 덮어쓰지 않습니다.",
            parent=self,
        ):
            self._clear_recovery()
            return
        self.template = recovered
        self.elements = list(recovered["elements"])  # type: ignore[arg-type]
        selected_id = snapshot.get("selected_id")
        self.selected_id = selected_id if any(str(element.get("id")) == selected_id for element in self.elements) else None
        self._reset_history()
        self._load_values_to_controls()
        self.load_selected_properties()
        self.redraw()
        self.status_var.set("저장 전 작업을 화면에 복구했습니다. 확인 후 직접 저장하세요.")

    def _has_unsaved_changes(self) -> bool:
        saved = self.__dict__.get("_saved_payload_signature")
        return saved is not None and self._current_payload_signature() != saved

    def _confirm_save_changes(self, action: str) -> bool:
        if not self._has_unsaved_changes():
            return True
        answer = messagebox.askyesnocancel(
            "저장하지 않은 변경사항",
            f"{action} 저장하지 않은 변경사항이 있습니다.\n\n저장할까요?",
            parent=self,
        )
        if answer is None:
            return False
        if answer is False:
            return True
        return self.save_template()

    def request_close(self) -> None:
        active = self.__dict__.get("_active_background_job")
        if active is not None and active.get("print_cancel") is not None:
            active["print_cancel"].set()
            self.status_var.set("미전송 작업 중단 요청 · 전송 작업이 끝난 뒤 종료하세요.")
            return
        if "_document_tabs" in self.__dict__:
            if not self._tab_switch_allowed():
                return
            original = self._active_document_tab
            for index in range(len(self._document_tabs)):
                if index != self._active_document_tab:
                    self._switch_document_tab(index)
                if not self._confirm_save_changes("프로그램을 종료하기 전에"):
                    if original != self._active_document_tab:
                        self._switch_document_tab(original)
                    return
            self._document_tabs[self._active_document_tab] = self._stash_document_tab()
            for index in range(len(self._document_tabs)):
                self._restore_document_tab(index)
                self._clear_recovery()
            self.destroy()
        elif self._confirm_save_changes("프로그램을 종료하기 전에"):
            self._clear_recovery()
            self.destroy()

    def _load_db_rows(self) -> list[dict[str, str]]:
        if self.data_source_path is None:
            return []
        return load_db_rows(self.data_source_path)

    def _data_source_display_name(self) -> str:
        if self.data_source_path is None:
            return "상품 엑셀 미연결 · 상단에서 연결하세요"
        try:
            name = str(self.data_source_path.relative_to(self.base_dir))
        except ValueError:
            name = self.data_source_path.name
        total = len(self.__dict__.get("db_rows", []))
        visible = len(self._visible_data_indexes())
        count = f"{visible}/{total}건" if visible != total else f"{total}건"
        profile = self.__dict__.get("template", {}).get("data_source", {})
        if profile:
            return describe_profile(profile) + f"\n{count}"
        return f"DB · {name} · {count}"

    def _visible_data_indexes(self) -> list[int]:
        rows = self.__dict__.get("db_rows", [])
        indexes = self.__dict__.get("visible_data_indexes")
        if indexes is None:
            return list(range(len(rows)))
        return [index for index in indexes if 0 <= index < len(rows)]

    def refresh_sample_options(self) -> None:
        values = []
        row_indexes = self._visible_data_indexes()
        for position, index in enumerate(row_indexes, start=1):
            row = self.db_rows[index]
            row_values = [str(row.get(header, "")).strip() for header in self.data_source_headers]
            preview_values = [value for value in row_values if value][:2]
            values.append(f"{position}. {' / '.join(preview_values)}" if preview_values else f"{position}. 빈 데이터")
        self.sample_combo_values = values
        self.sample_combo_row_indexes = row_indexes
        if self.sample_combo is not None:
            self.sample_combo.configure(values=values)
        db_sample_combo = getattr(self, "db_sample_combo", None)
        if db_sample_combo is not None:
            db_sample_combo.configure(values=values, state="readonly" if values else "disabled")
        if values:
            preview_index = next((index for index in row_indexes if self.db_rows[index] is self.preview_row), row_indexes[0])
            self.sample_var.set(values[row_indexes.index(preview_index)])
            if self.sample_combo is not None:
                self.sample_combo.grid()
        else:
            self.sample_var.set("")
            if self.sample_combo is not None:
                self.sample_combo.grid_remove()
        self._refresh_field_options()
        self.refresh_data_panel()

    def _refresh_field_options(self) -> None:
        headers = tuple(getattr(self, "data_source_headers", ())) + tuple(str(rule["name"]) for rule in self.template.get("value_rules", []))
        option_to_key, key_to_option = _data_field_option_maps(headers)
        self.field_option_to_key = option_to_key
        self.field_key_to_option = key_to_option
        combo = getattr(self, "field_combo", None)
        if combo is not None:
            combo.configure(values=list(option_to_key))
        selected = self.selected_element() if hasattr(self, "elements") else None
        field = str(selected.get("field", "")) if selected is not None else ""
        field_option_var = getattr(self, "field_option_var", None)
        if field_option_var is not None:
            field_option_var.set(key_to_option.get(field, "연결 안 함"))
        self._update_field_control_visibility()

    def _update_field_control_visibility(self) -> None:
        label = getattr(self, "field_label", None)
        combo = getattr(self, "field_combo", None)
        if label is None or combo is None:
            return
        element = self.selected_element()
        element_type = str(element.get("type", "")) if element is not None else ""
        element_name = (BARCODE_TYPES.get(_barcode_type(element), "바코드") if element is not None and _is_code_element(element)
                        else ELEMENT_TYPES.get(element_type, "개체"))
        connected = self.data_source_path is not None and bool(self.db_rows)
        object_status_var = getattr(self, "db_object_status_var", None)
        mapping_help_var = getattr(self, "db_mapping_help_var", None)
        if connected and element_type in DB_MAPPABLE_ELEMENT_TYPES:
            combo.configure(state="readonly")
            if object_status_var is not None:
                object_status_var.set(f"{element_name} 개체 선택됨")
            if mapping_help_var is not None:
                mapping_help_var.set("DB 열을 선택하면 이 개체가 해당 열의 문자열 값으로 출력됩니다.")
            return
        combo.configure(state="disabled")
        if object_status_var is not None:
            if element is None:
                object_status_var.set("개체를 선택하세요.")
            else:
                object_status_var.set(f"{element_name} 개체 선택됨")
        if mapping_help_var is not None:
            if not connected:
                mapping_help_var.set("DB를 연결하면 텍스트·바코드·QR 개체에 열을 지정할 수 있습니다.")
            else:
                mapping_help_var.set("텍스트·여러줄·1D 바코드·QR 개체에서 DB 열을 연결할 수 있습니다.")

    def _apply_selected_data_field(self) -> None:
        element = self.selected_element()
        if element is None or str(element.get("type", "")) not in DB_MAPPABLE_ELEMENT_TYPES:
            return
        element_type = str(element.get("type", ""))
        element_name = ELEMENT_TYPES.get(element_type, "개체")
        option = self.field_option_var.get()
        field = self.field_option_to_key.get(option, "")
        previous_field = str(element.get("field", ""))
        previous_token = "{{" + previous_field + "}}" if previous_field else ""
        element["field"] = field
        if field:
            element["text"] = "{{" + field + "}}"
            status = f"{element_name}을(를) DB 열 '{FIELD_LABELS.get(field, field)}'에 연결했습니다."
        else:
            if previous_token and str(element.get("text", "")) == previous_token:
                fallback = BARCODE_FALLBACK_VALUE if element_type in {"barcode", "qr"} else "새 텍스트"
                element["text"] = str(self.preview_row.get(previous_field, "")) or fallback
            status = f"{element_name}의 DB 연결을 해제했습니다."
        self.field_var.set(field)
        self.text_var.set(str(element.get("text", "")))
        self.redraw()
        self.status_var.set(status)

    def _walk_widgets(self, widget: tk.Widget) -> list[tk.Widget]:
        widgets = [widget]
        for child in widget.winfo_children():
            widgets.extend(self._walk_widgets(child))
        return widgets

    def select_sample_row(self) -> None:
        selected = self.sample_var.get()
        try:
            position = int(selected.split(".", 1)[0]) - 1
        except ValueError:
            position = 0
        row_indexes = self.__dict__.get("sample_combo_row_indexes", self._visible_data_indexes())
        index = row_indexes[position] if 0 <= position < len(row_indexes) else 0
        self._select_data_index(index, update_tree=True)
        self.redraw()

    def search_data_source(self, _event: tk.Event | None = None) -> str:
        query = self.data_search_var.get().strip()
        visible_indexes = _filter_data_source_row_indexes(
            self.db_rows,
            tuple(getattr(self, "data_source_headers", ())),
            query,
        )
        self.visible_data_indexes = visible_indexes
        if visible_indexes and not any(self.preview_row is self.db_rows[index] for index in visible_indexes):
            self.preview_row = self.db_rows[visible_indexes[0]]
        total = len(self.db_rows)
        if query:
            self.data_search_hint_var.set(f"'{query}' 검색 결과 {len(visible_indexes)} / {total}건")
            self.status_var.set(f"DB 전체 검색: {len(visible_indexes)} / {total}건 표시")
        else:
            self.data_search_hint_var.set(f"전체 {total}건 표시")
            self.status_var.set(f"DB 전체 {total}건을 표시합니다.")
        self.refresh_sample_options()
        self.redraw()
        return "break"

    def filter_data_source_on_key_release(self, _event: tk.Event | None = None) -> None:
        self.search_data_source()

    def clear_data_source_search(self) -> None:
        self.data_search_var.set("")
        self.search_data_source()

    def _select_data_index(self, index: int, *, update_tree: bool = False) -> None:
        if 0 <= index < len(self.db_rows):
            self.preview_row = self.db_rows[index]
            if update_tree:
                iid = str(index)
                for tree in (self.__dict__.get("db_row_tree"), self.__dict__.get("data_tree")):
                    if tree is not None and tree.exists(iid):
                        tree.selection_set(iid)
                        tree.see(iid)
        self.refresh_data_panel()

    def connect_data_source(self) -> None:
        source = filedialog.askopenfilename(
            parent=self,
            initialdir=self.base_dir,
            title="상품 엑셀 연결",
            filetypes=[("Excel 통합 문서", "*.xlsx *.xlsm")],
        )
        if not source:
            return
        self.connect_data_source_path(Path(source))

    def _start_background_job(
        self,
        title: str,
        work: Callable[[], object],
        apply_result: Callable[[object], None],
    ) -> None:
        if self.__dict__.get("_active_background_job") is not None:
            messagebox.showinfo("작업 진행 중", "현재 작업이 끝난 뒤 다시 시도하세요.", parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title(title)
        classic_dialog_window(dialog)
        dialog.transient(self)
        dialog.resizable(False, False)
        ttk.Label(dialog, text=f"{title} 중입니다. 창을 계속 사용할 수 있습니다.", padding=(18, 16, 18, 8)).pack()
        progress = ttk.Progressbar(dialog, mode="indeterminate", length=320)
        progress.pack(padx=18, pady=(0, 10))
        progress.start(12)
        result_queue: Queue[tuple[bool, object]] = Queue(maxsize=1)
        job: dict[str, object] = {"cancelled": False, "title": title}
        self._active_background_job = job

        def cancel() -> None:
            job["cancelled"] = True
            self.status_var.set(f"{title} 취소 요청 · 완료된 결과는 적용하지 않습니다.")
            dialog.destroy()

        ttk.Button(dialog, text="결과 적용 취소", command=cancel, style="Secondary.TButton").pack(pady=(0, 16))
        dialog.protocol("WM_DELETE_WINDOW", cancel)

        def worker() -> None:
            try:
                result_queue.put((True, work()))
            except Exception as exc:
                result_queue.put((False, exc))

        threading.Thread(target=worker, name="designer-background-job", daemon=True).start()

        def poll() -> None:
            try:
                success, result = result_queue.get_nowait()
            except Empty:
                if self.winfo_exists():
                    self.after(80, poll)
                return
            self._active_background_job = None
            if dialog.winfo_exists():
                dialog.destroy()
            if job["cancelled"]:
                self.status_var.set(f"{title} 결과 적용을 취소했습니다.")
                return
            if not success:
                messagebox.showerror(f"{title} 실패", str(result), parent=self)
                self.status_var.set(f"{title} 실패 · 기존 작업은 유지합니다.")
                return
            try:
                apply_result(result)
            except Exception as exc:
                messagebox.showerror(f"{title} 실패", str(exc), parent=self)

        self.after(80, poll)

    def connect_data_source_async(self) -> None:
        source = filedialog.askopenfilename(
            parent=self,
            initialdir=self.base_dir,
            title="상품 엑셀 연결",
            filetypes=[("Excel 통합 문서", "*.xlsx *.xlsm")],
        )
        if not source:
            return
        candidate = Path(source)
        sheet = self._choose_data_sheet(candidate)
        if sheet is None:
            return
        document_path = self.__dict__.get("template_path")
        document_signature = (
            self._current_payload_signature()
            if "template" in self.__dict__ and "elements" in self.__dict__
            else None
        )
        data_source_path = self.__dict__.get("data_source_path")
        data_rows = self.__dict__.get("db_rows")
        selected_indexes = frozenset(self.__dict__.get("selected_data_indexes", set()))
        context_version = self.__dict__.get("_data_context_version", 0)

        def read_excel() -> object:
            if not candidate.is_file():
                raise FileNotFoundError(f"상품 엑셀을 찾을 수 없습니다: {candidate.name}")
            return load_db_source(candidate, sheet_name=sheet)

        def apply_rows(result: object) -> None:
            current_signature = (
                self._current_payload_signature()
                if "template" in self.__dict__ and "elements" in self.__dict__
                else None
            )
            if (
                self.__dict__.get("template_path") != document_path
                or current_signature != document_signature
                or self.__dict__.get("data_source_path") != data_source_path
                or self.__dict__.get("db_rows") is not data_rows
                or frozenset(self.__dict__.get("selected_data_indexes", set())) != selected_indexes
                or self.__dict__.get("_data_context_version", 0) != context_version
            ):
                self.status_var.set("상품 엑셀 읽기 완료 · 그 사이 라벨이나 출력 선택이 바뀌어 결과를 적용하지 않았습니다.")
                return
            rows, headers = result  # type: ignore[misc]
            self.data_source_path = candidate
            self.__dict__.setdefault("template", {})["data_source"] = data_profile(candidate, sheet=sheet, headers=headers)
            self._data_context_version = context_version + 1
            width, height = self._apply_loaded_db_rows(rows, headers)
            self.status_var.set(f"상품 엑셀 연결 완료: {candidate.name} · 라벨 {width:g}×{height:g}mm")

        self._start_background_job("상품 엑셀 읽기", read_excel, apply_rows)

    def connect_data_source_path(self, candidate: Path, *, sheet: str | None = None) -> bool:
        try:
            if not candidate.is_file():
                raise FileNotFoundError(f"상품 엑셀을 찾을 수 없습니다: {candidate.name}")
            if sheet:
                rows, headers = load_db_source(candidate, sheet_name=sheet)
            else:
                rows, headers = load_db_source(candidate)
            profile = data_profile(candidate, sheet=sheet, headers=headers)
        except Exception as exc:
            messagebox.showerror("상품 엑셀 연결 실패", str(exc))
            self.status_var.set("상품 엑셀 연결 실패 · 기존 데이터는 유지합니다.")
            return False
        self.data_source_path = candidate
        self.template["data_source"] = profile
        self._data_context_version = self.__dict__.get("_data_context_version", 0) + 1
        width, height = self._apply_loaded_db_rows(rows, headers)
        self.status_var.set(
            f"상품 엑셀 연결 완료: {self._data_source_display_name()} · 라벨 {width:g}×{height:g}mm"
        )
        return True

    def _choose_data_sheet(self, path: Path) -> str | None:
        if self.__dict__.get("tk") is None:
            return default_sheet(path) if path.is_file() else ""
        from .profile_dialogs import choose_sheet
        return choose_sheet(self, path)

    def _restore_saved_data_source(self) -> None:
        profile = self.template.get("data_source", {})
        if not profile:
            return
        problem = profile_problem(profile)
        if problem:
            self.data_source_path = None
            self.status_var.set(problem)
            messagebox.showwarning("상품 엑셀 재연결 필요", problem, parent=self)
            return
        saved = copy.deepcopy(profile)
        if self.connect_data_source_path(Path(profile["path"]), sheet=profile.get("sheet") or None):
            self.template["data_source"] = saved
            self.refresh_data_panel()

    def edit_value_rules(self) -> None:
        from .value_rules_dialog import edit_value_rules
        def apply(rules):
            self.template["value_rules"] = rules
            if rules and not self.template.get("value_profile_id"):
                self.template["value_profile_id"] = uuid4().hex
            self._record_history()
            self._update_document_state()
            self.refresh_sample_options()
            self.redraw()
            self.status_var.set("값 생성 규칙을 변경했습니다. 도안을 저장하고 전체 데이터를 검증하세요.")
        edit_value_rules(self, self.template.get("value_rules", []), self.data_source_headers, apply, sample_row=self.preview_row)

    def toggle_selected_lock(self) -> None:
        elements = self._selected_elements()
        if not elements:
            return
        locked = not all(bool(element.get("locked", False)) for element in elements)
        for element in elements:
            element["locked"] = locked
        self._record_history()
        self.redraw()
        self.status_var.set("선택 개체 잠금" if locked else "선택 개체 잠금 해제")

    def reset_value_sequence(self):
        from .value_jobs import ValueJobStore
        rules = [rule for rule in self.template.get("value_rules", []) if rule.get("kind") == "serial" and rule.get("reset") == "continue"]
        if not rules:
            messagebox.showinfo("번호 발급 초기화", "계속 발급하는 일련번호 규칙이 없습니다. 값 생성 규칙에서 먼저 설정하세요.", parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title("번호 발급 초기화")
        classic_dialog_window(dialog)
        dialog.transient(self)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        name = tk.StringVar(value=rules[0]["name"])
        ttk.Label(frame, text="초기화할 일련번호", style="Title.TLabel").pack(anchor="w")
        ttk.Combobox(frame, values=[rule["name"] for rule in rules], textvariable=name, state="readonly").pack(fill="x", pady=12)
        ttk.Label(frame, text="초기화하면 이미 발급한 번호와 중복될 수 있습니다. 다른 LOT/번호 범위인지 확인하세요. 이전 재인쇄 기록은 유지됩니다.", wraplength=420, style="Hint.TLabel").pack(fill="x")
        def reset():
            if not messagebox.askyesno("번호 중복 확인", f"'{name.get()}'를 규칙의 시작 번호부터 다시 발급할까요? 이전 번호와 중복 가능성을 확인했습니다.", parent=dialog):
                return
            try:
                ValueJobStore(self.base_dir).reset_sequence(str(self.template.get("value_profile_id") or self.template_path.resolve()), name.get(), confirmed=True)
            except (OSError, ValueError) as exc:
                messagebox.showerror("초기화 실패", str(exc), parent=dialog)
                return
            self.status_var.set("번호 발급을 초기화했습니다. 미리보기와 실제 시작 번호를 확인하세요.")
            dialog.destroy()
        ttk.Button(frame, text="취소", command=dialog.destroy, style="Dialog.TButton").pack(side="right", pady=18)
        ttk.Button(frame, text="선택 번호 초기화", command=reset, style="DialogPrimary.TButton").pack(side="right", padx=(0, 8), pady=18)

    def validate_all_data(self) -> None:
        from .profile_dialogs import show_data_issues
        from .template_output import validate_rows
        try:
            rows = self.db_rows if self.data_source_path else [self.preview_row]
            rows, _job = self._generated_output_rows(rows, [1] * len(rows), reserve=False)
            issues = validate_rows(self.template_payload(), rows, self.base_dir, dpi=load_config(self.config_path).label.dpi,
                                   disconnected=not self.data_source_path)
        except (ValueError, OSError) as exc:
            messagebox.showerror("전체 데이터 검증", str(exc), parent=self)
            return
        show_data_issues(self, issues, len(rows), navigate=lambda issue: self._navigate_output_issue(issue, select_db_row=True))

    def _navigate_output_issue(self, issue, *, select_db_row=False) -> None:
        if select_db_row and self.data_source_path and 0 < issue.row <= len(self.db_rows):
            self._select_data_index(issue.row - 1, update_tree=True)
        element_id = getattr(issue, "element_id", None)
        if element_id:
            element = next((e for e in self.elements if str(e.get("id")) == element_id), None)
        else:
            element = self.elements[issue.element - 1] if 0 < issue.element <= len(self.elements) else None
        if element is not None:
            self.selected_id = str(element["id"])
            self.selected_ids = {self.selected_id}
            self.redraw()
            self.load_selected_properties()
            self.open_element_editor(element)

    def disconnect_data_source(self, *, confirm: bool = False) -> None:
        if confirm and self.data_source_path is not None and not messagebox.askyesno(
            "DB 연결끊기", "현재 DB 연결과 출력 선택을 해제할까요?", parent=self,
        ):
            return
        if getattr(self, "data_source_window", None) is not None:
            self.close_data_source_window()
        self.data_source_path = None
        self.__dict__.get("template", {}).pop("data_source", None)
        self._data_context_version = self.__dict__.get("_data_context_version", 0) + 1
        self.db_rows = []
        self.data_source_headers = ()
        self.visible_data_indexes = []
        self.selected_data_indexes = set()
        self.preview_row = _empty_row()
        hint_var = self.__dict__.get("data_search_hint_var")
        if hint_var is not None:
            hint_var.set("품목명, 바코드, 상품코드, 판매가 등 DB 전체 검색")
        self.refresh_sample_options()
        self.redraw()
        self.status_var.set("DB 연결을 해제했습니다.")

    def reload_db(self) -> None:
        if self.data_source_path is None:
            self.status_var.set("DB 연결 후 새로고침할 수 있습니다.")
            return
        source_path = Path(self.data_source_path)
        if not source_path.is_file():
            messagebox.showerror("DB 새로고침 실패", "연결된 DB 파일을 찾을 수 없습니다. 기존 데이터를 유지합니다.")
            self.status_var.set("DB 새로고침 실패 · 기존 데이터와 출력 선택을 유지합니다.")
            return
        previous_rows = self.db_rows
        previous_headers = self.data_source_headers
        previous_visible_indexes = list(self._visible_data_indexes())
        previous_indexes = set(self.selected_data_indexes)
        previous_preview = self.preview_row
        previous_label = dict(self.template.get("label", {})) if isinstance(self.template.get("label"), dict) else None
        try:
            profile = self.template.get("data_source", {})
            if profile.get("sheet"):
                rows, headers = load_db_source(source_path, sheet_name=profile["sheet"])
            else:
                rows, headers = load_db_source(source_path)
            width, height = self._apply_loaded_db_rows(rows, headers)
            self.template["data_source"] = data_profile(source_path, sheet=profile.get("sheet") or None, headers=headers)
        except Exception as exc:
            self.db_rows = previous_rows
            self.data_source_headers = previous_headers
            self.visible_data_indexes = previous_visible_indexes
            self.selected_data_indexes = previous_indexes
            self.preview_row = previous_preview
            if previous_label is not None:
                self.template["label"] = previous_label
            messagebox.showerror("DB 새로고침 실패", str(exc))
            self.status_var.set("DB 새로고침 실패 · 기존 데이터와 출력 선택을 유지합니다.")
            self.refresh_sample_options()
            self.redraw()
            return
        self.status_var.set(
            f"DB 데이터 {len(self.db_rows)}건을 다시 불러왔습니다. · 템플릿 {width:g}×{height:g}mm"
        )

    def _apply_loaded_db_rows(
        self,
        rows: list[dict[str, str]],
        headers: tuple[str, ...] | None = None,
    ) -> tuple[int | float, int | float]:
        self.db_rows = rows
        self.data_source_headers = tuple(headers) if headers is not None else _db_headers_from_rows(rows)
        self.visible_data_indexes = list(range(len(self.db_rows)))
        search_var = self.__dict__.get("data_search_var")
        if search_var is not None:
            search_var.set("")
        self.selected_data_indexes = set()
        self.preview_row = self.db_rows[0] if self.db_rows else _empty_row()
        hint_var = self.__dict__.get("data_search_hint_var")
        if hint_var is not None:
            hint_var.set(f"전체 {len(self.db_rows)}건 표시")
        width, height = self._validate_template_size_for_data_source()
        self.refresh_sample_options()
        # Showing the DB panel changes the canvas height. Let Tk settle the layout
        # before recalculating the label scale so the template stays fully visible.
        update_layout = self.__dict__.get("update_idletasks")
        if not callable(update_layout) and self.__dict__.get("tk") is not None:
            update_layout = self.update_idletasks
        if callable(update_layout):
            update_layout()
        self.redraw()
        return width, height

    def _validate_template_size_for_data_source(self) -> tuple[int | float, int | float]:
        fallback_width, fallback_height = configured_label_size(self.config_path)
        label = self.template.get("label") if isinstance(self.template.get("label"), dict) else {}
        width = _normalize_label_mm(label.get("width_mm"), fallback_width)  # type: ignore[union-attr]
        height = _normalize_label_mm(label.get("height_mm"), fallback_height)  # type: ignore[union-attr]
        self.template["label"] = dict(self.template["label"], width_mm=width, height_mm=height)
        width_var = self.__dict__.get("width_var")
        if width_var is not None:
            width_var.set(_format_mm_value(width))
        height_var = self.__dict__.get("height_var")
        if height_var is not None:
            height_var.set(_format_mm_value(height))
        return width, height

    def _configure_data_tree_columns(self) -> None:
        if self.data_tree is None:
            return
        headers = tuple(getattr(self, "data_source_headers", ()))
        self.data_tree.configure(columns=headers)
        for field in headers:
            label = FIELD_LABELS.get(field, field)
            width = 210 if field == "item_name" else max(118, min(220, len(label) * 16 + 54))
            self.data_tree.heading(field, text=label)
            self.data_tree.column(field, width=width, minwidth=80, stretch=True)

    def refresh_data_panel(self) -> None:
        self._refreshing_data_panel = True
        connected = self.data_source_path is not None
        data_source_button = self.__dict__.get("data_source_button")
        if data_source_button is not None:
            data_source_button.configure(state="normal" if connected else "disabled")
        for name in ("disconnect_button", "reload_button"):
            button = self.__dict__.get(name)
            if button is not None:
                button.configure(state="normal" if connected else "disabled")
        primary_print_text_var = self.__dict__.get("primary_print_text_var")
        if primary_print_text_var is not None:
            primary_print_text_var.set("선택 인쇄" if connected else "인쇄")
        data_source_label_var = self.__dict__.get("data_source_label_var")
        if data_source_label_var is not None:
            data_source_label_var.set(self._data_source_display_name())
        record_count_var = self.__dict__.get("record_count_var")
        if record_count_var is not None:
            record_count_var.set(f"{len(self._visible_data_indexes())} / {len(self.db_rows)}건")
        try:
            db_preview_tree = self.__dict__.get("db_preview_tree")
            if db_preview_tree is not None:
                db_preview_tree.delete(*db_preview_tree.get_children())
                if connected and self.data_source_headers:
                    for index, field in enumerate(self.data_source_headers):
                        label = FIELD_LABELS.get(field, field)
                        value = str(self.preview_row.get(field, ""))
                        db_preview_tree.insert("", "end", iid=f"db-{index}", values=(label, value))
                else:
                    db_preview_tree.insert("", "end", iid="db-empty", values=("연결 전", "상단에서 상품 엑셀을 연결하세요"))
            db_row_tree = self.__dict__.get("db_row_tree")
            if db_row_tree is not None:
                db_row_tree.delete(*db_row_tree.get_children())
                for index in self._visible_data_indexes():
                    row = self.db_rows[index]
                    row_values = [str(row.get(header, "")) for header in self.data_source_headers]
                    summary_values = [value for value in row_values if value][:2]
                    summary = " / ".join(summary_values) if summary_values else "빈 데이터"
                    checkbox = "☑" if index in self.selected_data_indexes else "☐"
                    db_row_tree.insert("", "end", iid=str(index), text=checkbox, values=(index + 1, summary))
                preview_index = next((index for index, row in enumerate(self.db_rows) if row is self.preview_row), None)
                if preview_index is not None and db_row_tree.exists(str(preview_index)):
                    db_row_tree.selection_set(str(preview_index))
                    db_row_tree.see(str(preview_index))
            if self.data_tree is not None:
                self._configure_data_tree_columns()
                self.data_tree.delete(*self.data_tree.get_children())
                for index in self._visible_data_indexes():
                    row = self.db_rows[index]
                    values = [str(row.get(header, "")) for header in self.data_source_headers]
                    checkbox = "☑" if index in self.selected_data_indexes else "☐"
                    self.data_tree.insert("", "end", iid=str(index), text=checkbox, values=values)
                preview_index = next((index for index, row in enumerate(self.db_rows) if row is self.preview_row), None)
                if preview_index is not None and self.data_tree.exists(str(preview_index)):
                    self.data_tree.selection_set(str(preview_index))
            if self.queue_tree is not None:
                self.queue_tree.delete(*self.queue_tree.get_children())
                selected_rows = self.selected_data_rows(only_selected=True)
                for index, row in enumerate(selected_rows):
                    name = row.get("item_name") or row.get("item_code") or row.get("barcode") or f"작업 {index + 1}"
                    qty = str(row.get("print_qty", "")).strip() or "1"
                    self.queue_tree.insert("", "end", values=(name, qty, "대기"))
            queue_status_var = self.__dict__.get("queue_status_var")
            if queue_status_var is not None:
                queue_status_var.set(f"선택 {len(self.selected_data_rows(only_selected=True))}건 / 전체 {len(self.db_rows)}건")
        finally:
            self._refreshing_data_panel = False

    def select_data_tree_row(self, tree: ttk.Treeview | None = None) -> None:
        if self._refreshing_data_panel:
            return
        tree = tree or self.__dict__.get("db_row_tree") or self.__dict__.get("data_tree")
        if tree is None:
            return
        selected = tree.selection()
        if not selected:
            return
        try:
            preview_index = int(selected[0])
        except ValueError:
            return
        if 0 <= preview_index < len(self.db_rows):
            if self.preview_row is self.db_rows[preview_index]:
                return
            self.preview_row = self.db_rows[preview_index]
            if self.sample_combo_values:
                self.sample_var.set(self.sample_combo_values[preview_index])
        self.refresh_data_panel()
        self.redraw()

    def toggle_data_tree_selection(self, event: tk.Event) -> str | None:
        if self._refreshing_data_panel:
            return None
        tree = getattr(event, "widget", None) or self.__dict__.get("db_row_tree") or self.__dict__.get("data_tree")
        if tree is None:
            return None
        if tree.identify_column(event.x) != "#0":
            return None
        iid = tree.identify_row(event.y)
        if not iid:
            return "break"
        try:
            index = int(iid)
        except ValueError:
            return "break"
        if not 0 <= index < len(self.db_rows):
            return "break"
        self._toggle_data_index(index)
        return "break"

    def toggle_focused_data_tree_selection(self, event: tk.Event) -> str:
        if self._refreshing_data_panel:
            return "break"
        tree = getattr(event, "widget", None) or self.__dict__.get("db_row_tree") or self.__dict__.get("data_tree")
        if tree is None:
            return "break"
        selected = tree.selection()
        if not selected:
            return "break"
        try:
            index = int(selected[0])
        except ValueError:
            return "break"
        if 0 <= index < len(self.db_rows):
            self._toggle_data_index(index)
        return "break"

    def _toggle_data_index(self, index: int) -> None:
        if index in self.selected_data_indexes:
            self.selected_data_indexes.remove(index)
        else:
            self.selected_data_indexes.add(index)
        self.refresh_data_panel()
        self.status_var.set(f"출력 선택 {len(self.selected_data_indexes)}건")

    def select_all_data_rows(self) -> None:
        if self.data_source_path is None:
            self.status_var.set("DB 연결 후 데이터를 선택할 수 있습니다.")
            return
        self.selected_data_indexes.update(self._visible_data_indexes())
        self.refresh_data_panel()
        self.status_var.set(f"현재 표시된 데이터를 선택했습니다. 전체 선택 {len(self.selected_data_indexes)}건")

    def clear_selected_data_rows(self) -> None:
        self.selected_data_indexes = set()
        self.refresh_data_panel()
        self.status_var.set("출력 대상 선택을 해제했습니다.")

    def selected_data_rows(self, *, only_selected: bool = False) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for index in sorted(self.selected_data_indexes):
            if 0 <= index < len(self.db_rows):
                rows.append(self.db_rows[index])
        if rows:
            return rows
        if only_selected:
            return []
        return [self.preview_row] if self.preview_row else [_empty_row()]

    def _load_values_to_controls(self) -> None:
        label = self.template["label"]  # type: ignore[index]
        self.width_var.set(_format_mm_value(label["width_mm"]))  # type: ignore[index]
        self.height_var.set(_format_mm_value(label["height_mm"]))  # type: ignore[index]
        if self.__dict__.get("media_summary_var") is not None:
            self.media_summary_var.set(f"{label['width_mm']:g} × {label['height_mm']:g} mm · 공통 용지 설정")
        if self.__dict__.get("paper_status_var") is not None:
            self.paper_status_var.set(f"용지 {label['width_mm']:g} × {label['height_mm']:g} mm")

    def redraw(self) -> None:
        self._record_history()
        self._update_document_state()
        self.canvas.delete("all")
        self.canvas_images.clear()
        # BarTender-style blue gradient work area.
        canvas_w = max(1, self.canvas.winfo_width())
        canvas_h = max(1, self.canvas.winfo_height())
        top_rgb, bottom_rgb = (0xC4, 0xD7, 0xEE), (0x87, 0xA3, 0xC1)
        bands = 48
        for band in range(bands):
            ratio = band / max(1, bands - 1)
            color = "#%02x%02x%02x" % tuple(
                round(top_rgb[i] + (bottom_rgb[i] - top_rgb[i]) * ratio) for i in range(3)
            )
            self.canvas.create_rectangle(
                0, canvas_h * band / bands, canvas_w, canvas_h * (band + 1) / bands + 1,
                fill=color, outline="",
            )
        label = self.template["label"]  # type: ignore[index]
        width_mm = float(label["width_mm"])  # type: ignore[index]
        height_mm = float(label["height_mm"])  # type: ignore[index]
        fit_scale, origin_x, origin_y, width, height = _calculate_canvas_label_layout(
            self.canvas.winfo_width(),
            self.canvas.winfo_height(),
            width_mm,
            height_mm,
        )
        zoom_factor = float(self.__dict__.get("zoom_factor", 1.0))
        self.scale = fit_scale * zoom_factor
        if zoom_factor != 1.0:
            width = width_mm * self.scale
            height = height_mm * self.scale
            origin_x = max(RULER_SIZE + 16, (self.canvas.winfo_width() - width) / 2)
            origin_y = max(RULER_SIZE + 16, (self.canvas.winfo_height() - height) / 2)
        self.origin_x = origin_x
        self.origin_y = origin_y
        self.label_width_px = width
        self.label_height_px = height

        if self.__dict__.get("show_rulers_var") is None or self.show_rulers_var.get():
            self._draw_rulers(origin_x, origin_y, width, height)
        self.canvas.create_rectangle(
            origin_x + LABEL_SHADOW_OFFSET,
            origin_y + LABEL_SHADOW_OFFSET,
            origin_x + width + LABEL_SHADOW_OFFSET,
            origin_y + height + LABEL_SHADOW_OFFSET,
            fill=LABEL_SHADOW_COLOR,
            outline="",
        )
        shape = label.get("paper_shape", "rounded")
        fill = label.get("paper_background") or LABEL_SURFACE_COLOR
        bounds = (origin_x, origin_y, origin_x + width, origin_y + height)
        if shape == "ellipse":
            self.canvas.create_oval(*bounds, fill=fill, outline=LABEL_OUTLINE_COLOR)
        elif shape == "rect" or not float(label.get("corner_radius_mm", 3.18)):
            self.canvas.create_rectangle(*bounds, fill=fill, outline=LABEL_OUTLINE_COLOR)
        else:
            radius = float(label["corner_radius_mm"]) * self.scale if "corner_radius_mm" in label else max(LABEL_CORNER_RADIUS, min(24.0, height * 0.06))
            self._create_round_rect(*bounds, radius=radius, fill=fill, outline=LABEL_OUTLINE_COLOR, width=1)
        left, top, right, bottom = _label_margins(label)
        if any((left, top, right, bottom)):
            self.canvas.create_rectangle(origin_x + left * self.scale, origin_y + top * self.scale,
                                         origin_x + width - right * self.scale, origin_y + height - bottom * self.scale,
                                         outline=RULER_TICK_COLOR, dash=(4, 3))
        if self.__dict__.get("show_grid_var") is None or self.show_grid_var.get():
            self._draw_grid(origin_x, origin_y, width, height)

        columns, gap, usable = _label_columns(label)
        if columns > 1:
            for index in range(columns - 1):
                gap_start = origin_x + (left + index * (usable + gap) + usable) * self.scale
                self.canvas.create_rectangle(gap_start, origin_y, gap_start + gap * self.scale, origin_y + height,
                                             fill=DESIGNER_BG if gap else "", outline=RULER_TICK_COLOR, dash=(3, 3))

        original_row = self.preview_row
        try:
            self.preview_row = self._preview_generated_row()
            for element in self._drawing_elements():
                self.draw_element(element)
        except ValueError as exc:
            self.status_var.set(f"미리보기 값 확인: {exc}")
        finally:
            self.preview_row = original_row
        if callable(getattr(self.canvas, "configure", None)):
            self.canvas.configure(scrollregion=(
                0, 0,
                max(self.canvas.winfo_width(), origin_x + width + LABEL_SHADOW_OFFSET + 20),
                max(self.canvas.winfo_height(), origin_y + height + LABEL_SHADOW_OFFSET + 20),
            ))
        self._refresh_menu_states()

    def change_zoom(self, direction: int) -> None:
        levels = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0)
        current = float(self.__dict__.get("zoom_factor", 1.0))
        index = min(range(len(levels)), key=lambda item: abs(levels[item] - current))
        self.zoom_factor = levels[max(0, min(len(levels) - 1, index + direction))]
        self.zoom_display_var.set(f"{round(self.zoom_factor * 100)}% · 맞춤 기준")
        self.redraw()

    def fit_zoom(self) -> None:
        self.zoom_factor = 1.0
        self.zoom_display_var.set("화면 맞춤")
        self.redraw()

    def zoom_100(self) -> None:
        label = self.template["label"]  # type: ignore[index]
        width_mm = float(label["width_mm"])  # type: ignore[index]
        height_mm = float(label["height_mm"])  # type: ignore[index]
        fit_scale, _x, _y, _w, _h = _calculate_canvas_label_layout(
            self.canvas.winfo_width(), self.canvas.winfo_height(), width_mm, height_mm,
        )
        # 100% means physical size at the display's logical DPI, not fit-to-window.
        target = self.winfo_fpixels("1i") / 25.4
        self.zoom_factor = max(0.1, target / fit_scale) if fit_scale else 1.0
        self.zoom_display_var.set("100%")
        self.redraw()

    def fit_zoom_axis(self, axis: str) -> None:
        label = self.template["label"]  # type: ignore[index]
        width_mm = float(label["width_mm"])  # type: ignore[index]
        height_mm = float(label["height_mm"])  # type: ignore[index]
        fit_scale, _x, _y, _w, _h = _calculate_canvas_label_layout(
            self.canvas.winfo_width(), self.canvas.winfo_height(), width_mm, height_mm,
        )
        if axis == "height":
            target = max(1.0, self.canvas.winfo_height() - RULER_SIZE - 32) / height_mm
            caption = "높이에 맞춤"
        else:
            target = max(1.0, self.canvas.winfo_width() - RULER_SIZE - 32) / width_mm
            caption = "너비에 맞춤"
        self.zoom_factor = max(0.1, target / fit_scale) if fit_scale else 1.0
        self.zoom_display_var.set(caption)
        self.redraw()

    def _drawing_elements(self) -> list[dict[str, object]]:
        elements = list(self.elements)
        preview = self.__dict__.get("_editor_preview_element")
        target_id = self.__dict__.get("_editor_preview_target_id")
        if isinstance(preview, dict) and target_id:
            for index, current in enumerate(elements):
                if str(current.get("id", "")) == str(target_id):
                    elements[index] = preview
                    break
        behind = [element for element in elements if str(element.get("arrange", "normal")) == "behind"]
        normal = [element for element in elements if str(element.get("arrange", "normal")) not in {"behind", "front"}]
        front = [element for element in elements if str(element.get("arrange", "normal")) == "front"]
        return behind + normal + front

    def _fit_canvas_scale(self, width_mm: float, height_mm: float) -> float:
        scale, _origin_x, _origin_y, _width, _height = _calculate_canvas_label_layout(
            self.canvas.winfo_width(),
            self.canvas.winfo_height(),
            width_mm,
            height_mm,
        )
        return scale

    def on_canvas_configure(self, _event: tk.Event) -> None:
        if self._redraw_after_id is not None:
            self.after_cancel(self._redraw_after_id)
        self._redraw_after_id = self.after(60, self._redraw_after_resize)

    def _redraw_after_resize(self) -> None:
        self._redraw_after_id = None
        self.redraw()

    def _draw_grid(self, origin_x: float, origin_y: float, width: float, height: float) -> None:
        step = 10 * self.scale
        x = origin_x + step
        while x < origin_x + width:
            self.canvas.create_line(x, origin_y, x, origin_y + height, fill=GRID_COLOR)
            x += step
        y = origin_y + step
        while y < origin_y + height:
            self.canvas.create_line(origin_x, y, origin_x + width, y, fill=GRID_COLOR)
            y += step

    def _draw_rulers(self, origin_x: float, origin_y: float, width: float, height: float) -> None:
        top = origin_y - RULER_SIZE
        left = origin_x - RULER_SIZE
        self.canvas.create_rectangle(origin_x, top, origin_x + width, origin_y - 2, fill=RULER_BG, outline=RULER_OUTLINE)
        self.canvas.create_rectangle(left, origin_y, origin_x - 2, origin_y + height, fill=RULER_BG, outline=RULER_OUTLINE)
        max_x = int(width / self.scale)
        max_y = int(height / self.scale)
        for mm in range(0, max_x + 1):
            x = origin_x + mm * self.scale
            tick = 11 if mm % 10 == 0 else 7 if mm % 5 == 0 else 4
            self.canvas.create_line(x, origin_y - 2, x, origin_y - 2 - tick, fill=RULER_TICK_COLOR)
            if mm % 10 == 0:
                self.canvas.create_text(
                    x + 3,
                    top + 9,
                    text=str(mm),
                    anchor="nw",
                    fill=RULER_LABEL_COLOR,
                    font=("Consolas", 9, "bold"),
                )
        for mm in range(0, max_y + 1):
            y = origin_y + mm * self.scale
            tick = 11 if mm % 10 == 0 else 7 if mm % 5 == 0 else 4
            self.canvas.create_line(origin_x - 2, y, origin_x - 2 - tick, y, fill=RULER_TICK_COLOR)
            if mm % 10 == 0:
                self.canvas.create_text(
                    left + 5,
                    y + 2,
                    text=str(mm),
                    anchor="nw",
                    fill=RULER_LABEL_COLOR,
                    font=("Consolas", 9, "bold"),
                )

    def _create_round_rect(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        radius: float,
        fill: str,
        outline: str,
        width: int = 1,
    ) -> None:
        radius = min(radius, (x2 - x1) / 2, (y2 - y1) / 2)
        self.canvas.create_rectangle(x1 + radius, y1, x2 - radius, y2, fill=fill, outline="")
        self.canvas.create_rectangle(x1, y1 + radius, x2, y2 - radius, fill=fill, outline="")
        self.canvas.create_oval(x1, y1, x1 + radius * 2, y1 + radius * 2, fill=fill, outline="")
        self.canvas.create_oval(x2 - radius * 2, y1, x2, y1 + radius * 2, fill=fill, outline="")
        self.canvas.create_oval(x1, y2 - radius * 2, x1 + radius * 2, y2, fill=fill, outline="")
        self.canvas.create_oval(x2 - radius * 2, y2 - radius * 2, x2, y2, fill=fill, outline="")
        self.canvas.create_arc(x1, y1, x1 + radius * 2, y1 + radius * 2, start=90, extent=90, outline=outline, width=width, style="arc")
        self.canvas.create_arc(x2 - radius * 2, y1, x2, y1 + radius * 2, start=0, extent=90, outline=outline, width=width, style="arc")
        self.canvas.create_arc(x1, y2 - radius * 2, x1 + radius * 2, y2, start=180, extent=90, outline=outline, width=width, style="arc")
        self.canvas.create_arc(x2 - radius * 2, y2 - radius * 2, x2, y2, start=270, extent=90, outline=outline, width=width, style="arc")
        self.canvas.create_line(x1 + radius, y1, x2 - radius, y1, fill=outline, width=width)
        self.canvas.create_line(x1 + radius, y2, x2 - radius, y2, fill=outline, width=width)
        self.canvas.create_line(x1, y1 + radius, x1, y2 - radius, fill=outline, width=width)
        self.canvas.create_line(x2, y1 + radius, x2, y2 - radius, fill=outline, width=width)

    def draw_element(self, element: dict[str, object]) -> None:
        x1, y1, x2, y2 = self.element_bbox(element)
        element_id = str(element["id"])
        element_type = str(element["type"])
        selected = element_id in self._selected_ids()
        outline = SELECT_COLOR if selected else ELEMENT_GUIDE_COLOR
        line_width = 2 if selected else 1
        stroke_width = _stroke_width_px(element, self.scale)
        tag = f"element:{element_id}"

        if element_type != "image" and element.get("printable") is False:
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=SELECT_COLOR if selected else "#945c18",
                                         width=line_width, dash=(5, 3), tags=(tag,))
            self.canvas.create_text(x1 + 2, y1 + 2, text="인쇄 제외", fill="#945c18",
                                    anchor="nw", font=("Malgun Gothic", 9), tags=(tag,))
            return
        if element.get("barcode_type") == "unconfirmed":
            self._draw_barcode_message(x1, y1, x2, y2, "바코드 종류 미확인\n두 번 클릭하여 설정", tag, fill="#904c00")
            return
        shape_color = SELECT_COLOR if selected else str(element.get("stroke_color") or outline)
        if element_type == "line":
            if _line_is_vertical(element):
                line_x = _line_center_x(x1, x2)
                self.canvas.create_line(line_x, y1, line_x, y2, fill=shape_color, width=stroke_width, dash=_canvas_dash(element), tags=(tag,))
            else:
                line_y = _line_center_y(y1, y2)
                self.canvas.create_line(x1, line_y, x2, line_y, fill=shape_color, width=stroke_width, dash=_canvas_dash(element), tags=(tag,))
        elif _element_rotation(element):
            try:
                renderer = self._render_2d_preview_bitmap if _barcode_first(element) else self._render_element_bitmap
                rotated_image = renderer(
                    element,
                    self.preview_row,
                    max(1, round(x2 - x1)),
                    max(1, round(y2 - y1)),
                    transparent=True,
                )
            except ValueError as exc:
                self._draw_barcode_message(x1, y1, x2, y2, str(exc), tag, fill="#b42318")
            else:
                photo = ImageTk.PhotoImage(rotated_image)
                self.canvas_images.append(photo)
                self.canvas.create_image(x1, y1, image=photo, anchor="nw", tags=(tag,))
                if selected:
                    self.canvas.create_rectangle(x1, y1, x2, y2, outline=outline, width=line_width, tags=(tag,))
        elif element_type in TEXT_ELEMENT_TYPES:
            text = render_element_text(element, self.preview_row)
            image = _render_text_box_image(text, max(1, round(x2 - x1)), max(1, round(y2 - y1)), element, transparent=True)
            photo = ImageTk.PhotoImage(image)
            self.canvas_images.append(photo)
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=outline if selected else "", width=1, tags=(tag,))
            self.canvas.create_image(x1, y1, image=photo, anchor="nw", tags=(tag,))
        elif element_type in {"barcode", "qr"}:
            code_type = _barcode_type(element)
            try:
                value = _designer_code_value(element, self.preview_row)
            except ValueError as exc:
                self._draw_barcode_message(x1, y1, x2, y2, str(exc), tag, fill="#b42318")
                return
            if selected:
                self.canvas.create_rectangle(x1, y1, x2, y2, outline=ELEMENT_GUIDE_COLOR if _barcode_first(element) else outline,
                                             width=1 if _barcode_first(element) else line_width,
                                             dash=(4, 3) if _barcode_first(element) else (), tags=(tag,))
            if code_type in BARCODE_2D_TYPES:
                self._draw_2d_code_preview(x1, y1, x2, y2, value, code_type, element, tag)
            elif code_type in BARCODE_1D_BITMAP_TYPES:
                self._draw_1d_barcode_preview(x1, y1, x2, y2, value, code_type, element, tag)
            else:
                self._draw_unsupported_barcode_preview(x1 + 5, y1 + 5, x2 - 5, y2 - 5, code_type, tag)
        elif element_type == "box":
            self.canvas.create_rectangle(
                x1, y1, x2, y2, outline=shape_color, width=stroke_width, dash=_canvas_dash(element),
                fill=str(element.get("fill_color") or "") if element.get("fill_enabled") else "", tags=(tag,))
        elif element_type == "table":
            self._draw_table_on_canvas(x1, y1, x2, y2, outline, tag, element)
        elif element_type == "image":
            self._draw_image_on_canvas(x1, y1, x2, y2, outline, tag, element)

        if selected:
            if _barcode_first(element):
                self.canvas.create_rectangle(x1 - 4, y1 - 4, x2 + 4, y2 + 4, outline=ELEMENT_GUIDE_COLOR, dash=(4, 3))
                bounds = self._barcode_canvas_bounds(element)
                if bounds is not None:
                    x1, y1, x2, y2 = bounds
            self.canvas.create_rectangle(x1 - 4, y1 - 4, x2 + 4, y2 + 4, outline=SELECT_COLOR, width=2)
            if element_id == self.selected_id and not element.get("locked"):
                if not _barcode_first(element) or (bounds is not None and element["barcode_layout"]["size_mode"] == "size"):
                    self._draw_resize_handles(x1, y1, x2, y2, tag)

    def _draw_resize_handles(self, x1: float, y1: float, x2: float, y2: float, tag: str) -> None:
        for _handle, hx, hy in self._resize_handle_points(x1, y1, x2, y2):
            half = HANDLE_SIZE / 2
            self.canvas.create_rectangle(
                hx - half,
                hy - half,
                hx + half,
                hy + half,
                fill=SELECT_COLOR,
                outline="#ffffff",
                width=1,
                tags=(tag, "resize-handle"),
            )

    def _draw_table_on_canvas(self, x1: float, y1: float, x2: float, y2: float, outline: str, tag: str, element: dict[str, object]) -> None:
        stroke_width = _stroke_width_px(element, self.scale)
        if str(element.get("id")) != self.selected_id and element.get("stroke_color"):
            outline = str(element["stroke_color"])
        self.canvas.create_rectangle(
            x1, y1, x2, y2, outline=outline, width=stroke_width, dash=_canvas_dash(element),
            fill=str(element.get("fill_color") or "") if element.get("fill_enabled") else "", tags=(tag,))
        selected = str(element.get("id")) == self.selected_id
        for ratio in _table_axis_positions(element, "col"):
            x = x1 + ((x2 - x1) * ratio)
            self.canvas.create_line(x, y1, x, y2, fill=outline, width=stroke_width, tags=(tag,))
            if selected:
                self.canvas.create_oval(x - 4, ((y1 + y2) / 2) - 4, x + 4, ((y1 + y2) / 2) + 4, fill=SELECT_COLOR, outline="#ffffff", tags=(tag, "table-divider"))
        for ratio in _table_axis_positions(element, "row"):
            y = y1 + ((y2 - y1) * ratio)
            self.canvas.create_line(x1, y, x2, y, fill=outline, width=stroke_width, tags=(tag,))
            if selected:
                self.canvas.create_oval(((x1 + x2) / 2) - 4, y - 4, ((x1 + x2) / 2) + 4, y + 4, fill=SELECT_COLOR, outline="#ffffff", tags=(tag, "table-divider"))

    def _draw_image_on_canvas(self, x1: float, y1: float, x2: float, y2: float, outline: str, tag: str, element: dict[str, object]) -> None:
        image = self._load_element_image(element, max(1, round(x2 - x1)), max(1, round(y2 - y1)))
        if image is None:
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=outline, width=1, dash=(4, 3), tags=(tag,))
            self.canvas.create_text((x1 + x2) / 2, (y1 + y2) / 2, text="그림 없음", fill=COLORS.text_secondary, font=("Malgun Gothic", 9), tags=(tag,))
            return
        if not bool(element.get("printable", True)):
            image = image.copy()
            alpha = image.getchannel("A").point(lambda value: round(value * 0.38))
            image.putalpha(alpha)
        photo = ImageTk.PhotoImage(image)
        self.canvas_images.append(photo)
        self.canvas.create_image(x1, y1, image=photo, anchor="nw", tags=(tag,))
        if not bool(element.get("printable", True)):
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=COLORS.accent, width=1, dash=(5, 3), tags=(tag,))
            self.canvas.create_text(x1 + 8, y1 + 8, text="참고 도안 - 출력 제외", anchor="nw", fill=COLORS.accent, font=("Malgun Gothic", 9), tags=(tag,))
        else:
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=outline if str(element.get("id")) == self.selected_id else "", width=1, tags=(tag,))

    def _load_element_image(self, element: dict[str, object], width: int, height: int) -> Image.Image | None:
        if "artist_picture_png" in element:
            from .artist_picture import decode_picture
            image = decode_picture(element["artist_picture_png"])
        else:
            path = self._element_image_path(element)
            if path is None:
                return None
            try:
                image = _open_design_image(path)
            except (OSError, ValueError, Image.DecompressionBombError):
                return None
        if str(element.get("image_fit", "contain")) == "stretch":
            return image.resize((max(1, width), max(1, height)), Image.Resampling.LANCZOS)
        image.thumbnail((max(1, width), max(1, height)), Image.Resampling.LANCZOS)
        canvas_image = Image.new("RGBA", (max(1, width), max(1, height)), (255, 255, 255, 0))
        offset = ((canvas_image.width - image.width) // 2, (canvas_image.height - image.height) // 2)
        canvas_image.alpha_composite(image, offset)
        return canvas_image

    def _render_element_bitmap(
        self,
        element: dict[str, object],
        row: dict[str, str],
        width: int,
        height: int,
        *,
        transparent: bool,
    ) -> Image.Image:
        """Render one element into its final object bounds, including rotation.

        A rotated element uses a bitmap for every printer language.  This keeps
        text, codes, pictures, lines, boxes, and tables visually identical
        without relying on unverified brand-specific rotation commands.
        """
        if _barcode_first(element) and "_render_dpi" not in element:
            element = dict(element, _render_dpi=self._validation_dpi())
        rotation = _element_rotation(element)
        source_width, source_height = _rotation_source_size(width, height, rotation)
        element_type = str(element.get("type", "text"))

        if element_type in TEXT_ELEMENT_TYPES:
            image = _render_text_box_image(
                render_element_text(element, row),
                source_width,
                source_height,
                element,
                transparent=transparent,
            )
            return _rotate_element_bitmap(image, rotation)

        if element_type in {"barcode", "qr"}:
            code_type = _barcode_type(element)
            value = _designer_code_value(element, row)
            if code_type in BARCODE_1D_BITMAP_TYPES:
                image = _render_1d_barcode_image(code_type, value, source_width, source_height, element)
            elif code_type in BARCODE_2D_BITMAP_TYPES:
                image = _render_2d_barcode_image(code_type, value, source_width, source_height, element)
            else:
                raise ValueError(f"{BARCODE_TYPES.get(code_type, code_type)} 타입은 회전 출력에 지원되지 않습니다.")
            if transparent:
                image = _barcode_image_to_transparent_rgba(image)
            return _rotate_element_bitmap(image, rotation)

        if transparent:
            image = Image.new("RGBA", (source_width, source_height), (255, 255, 255, 0))
            stroke_fill: int | tuple[int, int, int, int] = (17, 24, 32, 255)
        else:
            image = Image.new("1", (source_width, source_height), 1)
            stroke_fill = 0
        draw = ImageDraw.Draw(image)
        stroke_width = self._element_bitmap_stroke_width(element, source_width, source_height, rotation)

        if element_type == "box":
            fill_value = None
            if element.get("fill_enabled"):
                fill_value = stroke_fill if not transparent else str(element.get("fill_color") or "#ffffff")
            draw.rectangle((0, 0, source_width - 1, source_height - 1), outline=stroke_fill, fill=fill_value, width=stroke_width)
        elif element_type == "line":
            line_y = _line_bitmap_y(source_height, stroke_width)
            draw.line((0, line_y, source_width - 1, line_y), fill=stroke_fill, width=stroke_width)
        elif element_type == "table":
            draw.rectangle((0, 0, source_width - 1, source_height - 1), outline=stroke_fill, width=stroke_width)
            for ratio in _table_axis_positions(element, "col"):
                x = round((source_width - 1) * ratio)
                draw.line((x, 0, x, source_height - 1), fill=stroke_fill, width=stroke_width)
            for ratio in _table_axis_positions(element, "row"):
                y = round((source_height - 1) * ratio)
                draw.line((0, y, source_width - 1, y), fill=stroke_fill, width=stroke_width)
        elif element_type == "image":
            loaded = self._load_element_image(element, source_width, source_height)
            if loaded is None:
                draw.rectangle((0, 0, source_width - 1, source_height - 1), outline="#8a94a6" if transparent else 0, width=1)
                draw.text((4, 4), "그림 없음", fill="#657085" if transparent else 0, font=_load_font(10))
            elif transparent:
                image = loaded
            else:
                background = Image.new("RGBA", (source_width, source_height), "white")
                background.alpha_composite(loaded.convert("RGBA"))
                image = background.convert("1")

        return _rotate_element_bitmap(image, rotation)

    def _render_2d_preview_bitmap(self, element: dict[str, object], row: dict[str, str],
                                 width: int, height: int, *, transparent: bool = False) -> Image.Image:
        """Scale a print-DPI bitmap only for display; never recompute its modules."""
        dpi = self._validation_dpi()
        canonical = self._render_element_bitmap(
            dict(element, _render_dpi=dpi, _preview_only=True), row,
            mm_to_dots(float(element["width"]), dpi),
            mm_to_dots(float(element["height"]), dpi), transparent=transparent)
        base_width = max(1, mm_to_dots(float(element["width"]), dpi))
        base_height = max(1, mm_to_dots(float(element["height"]), dpi))
        displayed = canonical.resize((max(1, round(canonical.width * width / base_width)),
                                      max(1, round(canonical.height * height / base_height))), Image.Resampling.NEAREST)
        displayed.info.update(canonical.info)
        displayed.info["print_bitmap_size"] = canonical.size
        return displayed

    def _element_bitmap_stroke_width(self, element: dict[str, object], width: int, height: int, rotation: int) -> int:
        logical_width_mm = float(element.get("height" if rotation in {90, 270} else "width", 1))
        logical_height_mm = float(element.get("width" if rotation in {90, 270} else "height", 1))
        pixels_per_mm = min(
            max(1.0, width / max(0.1, logical_width_mm)),
            max(1.0, height / max(0.1, logical_height_mm)),
        )
        return max(1, round(_stroke_width_mm(element) * pixels_per_mm))

    def _animate_selected_element(self) -> None:
        element = self.selected_element()
        if element is None:
            return
        try:
            x1, y1, x2, y2 = self.element_bbox(element)
        except tk.TclError:
            return
        colors = (COLORS.accent, "#57b08b", COLORS.border_strong)

        def frame(step: int) -> None:
            self.canvas.delete("selection-pulse")
            if step >= len(colors):
                return
            pad = 4 + (step * 3)
            self.canvas.create_rectangle(
                x1 - pad,
                y1 - pad,
                x2 + pad,
                y2 + pad,
                outline=colors[step],
                width=max(1, 3 - step),
                tags=("selection-pulse",),
            )
            self.after(90, lambda: frame(step + 1))

        frame(0)

    def _resize_handle_points(self, x1: float, y1: float, x2: float, y2: float) -> list[tuple[str, float, float]]:
        return [
            ("nw", x1, y1),
            ("ne", x2, y1),
            ("sw", x1, y2),
            ("se", x2, y2),
        ]

    def _barcode_canvas_bounds(self, element: dict[str, object]) -> tuple[float, float, float, float] | None:
        try:
            dpi = self._validation_dpi()
            width, height = mm_to_dots(float(element["width"]), dpi), mm_to_dots(float(element["height"]), dpi)
            rotation = _element_rotation(element)
            sw, sh = _rotation_source_size(width, height, rotation)
            source = encode_barcode_image(_barcode_type(element), _designer_code_value(element, self.preview_row),
                                          dict(_barcode_options(element), cell_size=1))
            left, top, right, bottom = symbol_geometry(source, element, sw, sh, dpi, check_bounds=False).bounds
            if rotation == 90:
                left, top, right, bottom = sh-bottom, left, sh-top, right
            elif rotation == 180:
                left, top, right, bottom = sw-right, sh-bottom, sw-left, sh-top
            elif rotation == 270:
                left, top, right, bottom = top, sw-right, bottom, sw-left
            x, y, _, _ = self.element_bbox(element)
            ratio = self.scale * 25.4 / dpi
            return x+left*ratio, y+top*ratio, x+right*ratio, y+bottom*ratio
        except ValueError:
            # Invalid data must remain selectable and correctable.
            if _barcode_first(element):
                x, y, _, _ = self.element_bbox(element)
                layout = element["barcode_layout"]
                return (x, y, x + max(1, float(layout["symbol_width_mm"])) * self.scale,
                        y + max(1, float(layout["symbol_height_mm"])) * self.scale)
            return None

    def _reflow_barcode_element(self, element: dict[str, object]) -> Image.Image:
        """Compute complete bounds from the code first; never alter the payload."""
        dpi = self._validation_dpi()
        kind = _barcode_type(element)
        value = _designer_code_value(element, self.preview_row)
        source = encode_barcode_image(kind, value, dict(_barcode_options(element), cell_size=1))
        layout = element["barcode_layout"]
        if layout["size_mode"] == "size" and float(layout["symbol_width_mm"]) > 0 and float(layout["symbol_height_mm"]) > 0:
            target = min(float(layout["symbol_width_mm"]) / source.width, float(layout["symbol_height_mm"]) / source.height)
            layout.update(symbol_width_mm=target * source.width, symbol_height_mm=target * source.height)
        if layout["size_mode"] == "size" and float(layout["symbol_width_mm"]) == float(layout["symbol_height_mm"]) == 0:
            seed = symbol_geometry(source, element, max(1, mm_to_dots(float(element["width"]), dpi)),
                                   max(1, mm_to_dots(float(element["height"]), dpi)), dpi, check_bounds=False)
            layout.update(symbol_width_mm=seed.actual_symbol_mm[0] + 1e-6,
                          symbol_height_mm=seed.actual_symbol_mm[1] + 1e-6)
        display = source.info.get("hri_value", value)
        if kind in GS1_TYPES:
            display = [f"({item.ai}){item.value}" for item in build_gs1(parse_gs1(value)).elements]
        rotation = _element_rotation(element)
        label = self.template["label"]
        budget = float(label["height_mm"] if rotation in {90, 270} else label["width_mm"])
        budget -= max(0, float(element["y"] if rotation in {90, 270} else element["x"]))
        image = measure_barcode_first(source, element, display, dpi, _load_font, max_width_mm=max(0.1, budget))
        width, height = image.size
        if rotation in {90, 270}:
            width, height = height, width
        element["width"], element["height"] = width * 25.4 / dpi, height * 25.4 / dpi
        element["barcode_layout"]["auto_bounds"] = True
        return image

    def _barcode_fit_candidate(self, element: dict[str, object]) -> dict[str, object]:
        if not _barcode_first(element):
            raise ValueError("2D 크기 방식에서 바코드 크기 우선 또는 모듈 크기 고정을 선택하세요.")
        value = _designer_code_value(element, self.preview_row)
        source = encode_barcode_image(_barcode_type(element), value, dict(_barcode_options(element), cell_size=1))
        dpi = self._validation_dpi()
        label = self.template["label"]
        current = symbol_geometry(source, element, max(1, mm_to_dots(float(element["width"]), dpi)),
                                  max(1, mm_to_dots(float(element["height"]), dpi)), dpi, check_bounds=False)
        scales = [current.module_dots] if element["barcode_layout"]["size_mode"] == "module" else range(current.module_dots, 0, -1)
        positions = [element["barcode_layout"]["hri_position"]]
        positions.append("below" if positions[0] == "right" else "right")
        for scale in scales:
            for position in positions:
                candidate = copy.deepcopy(element)
                candidate["x"] = candidate["y"] = 0.0
                candidate["barcode_layout"].update(symbol_width_mm=source.width * scale * 25.4 / dpi + 1e-6,
                    symbol_height_mm=source.height * scale * 25.4 / dpi + 1e-6, hri_position=position)
                image = self._reflow_barcode_element(candidate)
                if image.info.get("layout_error"):
                    continue
                if float(candidate["width"]) <= float(label["width_mm"]) + 1e-7 and float(candidate["height"]) <= float(label["height_mm"]) + 1e-7:
                    candidate["x"] = min(max(0, float(element["x"])), float(label["width_mm"]) - float(candidate["width"]))
                    candidate["y"] = min(max(0, float(element["y"])), float(label["height_mm"]) - float(candidate["height"]))
                    return candidate
        raise ValueError("현재 라벨에 원문과 표시문자를 함께 배치할 공간이 없습니다. 라벨 크기·문자 위치를 확인하세요. 고정 모듈과 필수 여백은 유지합니다.")

    def fit_selected_barcode(self) -> None:
        element = self.selected_element()
        if element is None or element.get("locked"):
            return
        try:
            candidate = self._barcode_fit_candidate(element)
        except ValueError as exc:
            messagebox.showerror("현재 라벨에 맞추기", str(exc), parent=self)
            return
        layout = candidate["barcode_layout"]
        if not messagebox.askyesno("라벨 맞춤 미리보기",
            f"현재 라벨: {self.template['label']['width_mm']} × {self.template['label']['height_mm']} mm\n"
            f"전체 크기: {element['width']:.2f} × {element['height']:.2f} → {candidate['width']:.2f} × {candidate['height']:.2f} mm\n"
            f"문자 위치: {'아래' if layout['hri_position'] == 'below' else '오른쪽'}\n원문은 유지합니다. 적용 후 실행취소할 수 있습니다.", parent=self):
            return
        element.clear()
        element.update(candidate)
        self.redraw()
        self._record_history()
        self._save_recovery()
        self.status_var.set("현재 라벨에 맞췄습니다. 전체 데이터 검증에서 데이터와 실제 크기를 확인하세요.")

    def resize_handle_at(self, x: float, y: float, element: dict[str, object] | None) -> str | None:
        if element is None:
            return None
        x1, y1, x2, y2 = self.element_bbox(element)
        if _barcode_first(element):
            if element["barcode_layout"]["size_mode"] == "module":
                return None
            bounds = self._barcode_canvas_bounds(element)
            if bounds is None:
                return None
            x1, y1, x2, y2 = bounds
        hit_size = HANDLE_SIZE + 5
        for handle, hx, hy in self._resize_handle_points(x1, y1, x2, y2):
            if abs(x - hx) <= hit_size and abs(y - hy) <= hit_size:
                return handle
        return None

    def table_divider_at(self, x: float, y: float, element: dict[str, object] | None) -> tuple[str, int] | None:
        if element is None or str(element.get("type")) != "table":
            return None
        x1, y1, x2, y2 = self.element_bbox(element)
        tolerance = max(TABLE_DIVIDER_HIT_PX, self.scale * 0.35)
        if not (x1 - tolerance <= x <= x2 + tolerance and y1 - tolerance <= y <= y2 + tolerance):
            return None
        for index, ratio in enumerate(_table_axis_positions(element, "col")):
            line_x = x1 + ((x2 - x1) * ratio)
            if abs(x - line_x) <= tolerance and y1 <= y <= y2:
                return "col", index
        for index, ratio in enumerate(_table_axis_positions(element, "row")):
            line_y = y1 + ((y2 - y1) * ratio)
            if abs(y - line_y) <= tolerance and x1 <= x <= x2:
                return "row", index
        return None

    def _draw_1d_barcode_preview(self, x1: float, y1: float, x2: float, y2: float, value: str, code_type: str, element: dict[str, object], tag: str) -> None:
        width = max(1, round(x2 - x1))
        height = max(1, round(y2 - y1))
        try:
            image = _render_1d_barcode_image(code_type, value, width, height, element)
        except ValueError as exc:
            self._draw_barcode_message(x1, y1, x2, y2, str(exc), tag, fill="#b42318")
            return
        photo = ImageTk.PhotoImage(_barcode_image_to_transparent_rgba(image))
        self.canvas_images.append(photo)
        self.canvas.create_image(x1, y1, image=photo, anchor="nw", tags=(tag,))

    def _draw_unsupported_barcode_preview(self, x1: float, y1: float, x2: float, y2: float, code_type: str, tag: str) -> None:
        label = BARCODE_TYPES.get(code_type, code_type)
        self._draw_barcode_message(x1, y1, x2, y2, f"{label}\n인쇄 준비 중", tag, fill="#8a4b00")

    def _draw_barcode_message(self, x1: float, y1: float, x2: float, y2: float, message: str, tag: str, *, fill: str) -> None:
        self.canvas.create_rectangle(x1, y1, x2, y2, fill="#fff8e8", outline="#f0c36d", tags=(tag,))
        self.canvas.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=message, anchor="center", fill=fill, font=("Malgun Gothic", 9, "bold"), tags=(tag,))

    def _draw_barcode_preview(self, x1: float, y1: float, x2: float, y2: float, value: str, tag: str) -> None:
        if y2 <= y1:
            return
        width = max(1, int(x2 - x1))
        seed = sum(ord(char) for char in value) or 1
        cursor = x1
        index = 0
        while cursor < x2:
            bar_width = 1 + ((seed + index) % 4)
            gap = 1 + ((seed // (index + 1)) % 2)
            if index % 2 == 0:
                self.canvas.create_rectangle(cursor, y1, min(cursor + bar_width, x2), y2, fill="#111820", outline="", tags=(tag,))
            cursor += bar_width + gap
            index += 1
            if index > width:
                break

    def _draw_code128_preview(self, x1: float, y1: float, x2: float, y2: float, value: str, tag: str) -> None:
        if x2 <= x1 or y2 <= y1:
            return
        try:
            modules = _code128_module_widths(sanitize_barcode(value))
        except ValueError:
            return
        total_modules = sum(modules) + 20
        scale = max(0.1, (x2 - x1) / max(1, total_modules))
        cursor = x1 + (10 * scale)
        black = True
        for module_width in modules:
            bar_width = module_width * scale
            if black:
                self.canvas.create_rectangle(cursor, y1, cursor + bar_width, y2, fill="#111820", outline="", tags=(tag,))
            cursor += bar_width
            black = not black

    def _draw_2d_code_preview(self, x1: float, y1: float, x2: float, y2: float, value: str, code_type: str, element: dict[str, object], tag: str) -> None:
        width = max(1, round(x2 - x1))
        height = max(1, round(y2 - y1))
        if code_type in BARCODE_2D_BITMAP_TYPES:
            try:
                image = (self._render_2d_preview_bitmap(element, self.preview_row, width, height)
                         if _barcode_first(element) else
                         _render_2d_barcode_image(code_type, value, width, height, element))
            except ValueError as exc:
                self._draw_barcode_message(x1, y1, x2, y2, str(exc), tag, fill="#b42318")
                return
            photo = ImageTk.PhotoImage(_barcode_image_to_transparent_rgba(image))
            self.canvas_images.append(photo)
            self.canvas.create_image(x1, y1, image=photo, anchor="nw", tags=(tag,))
            return
        self._draw_barcode_message(
            x1,
            y1,
            x2,
            y2,
            f"{BARCODE_TYPES.get(code_type, code_type)}\n미리보기/인쇄 준비 중",
            tag,
            fill="#8a4b00",
        )

    def _draw_matrix_preview(self, x1: float, y1: float, x2: float, y2: float, value: str, code_type: str, tag: str) -> None:
        size = min(x2 - x1, y2 - y1)
        if size <= 0:
            return
        x1 += ((x2 - x1) - size) / 2
        y1 += ((y2 - y1) - size) / 2
        cells = 10 if code_type == "datamatrix" else 9
        cell = size / cells
        seed = sum(ord(char) for char in value + code_type) or 1
        for row in range(cells):
            for col in range(cells):
                finder = code_type == "qr" and ((row < 3 and col < 3) or (row < 3 and col > cells - 4) or (row > cells - 4 and col < 3))
                data_cell = ((row * 7 + col * 5 + row * col + seed) % 3) == 0
                border_cell = code_type == "datamatrix" and (row == 0 or col == 0 or row == cells - 1 or col == cells - 1)
                if finder or data_cell or border_cell:
                    self.canvas.create_rectangle(x1 + col * cell, y1 + row * cell, x1 + (col + 1) * cell, y1 + (row + 1) * cell, fill="#111820", outline="", tags=(tag,))

    def _draw_pdf417_preview(self, x1: float, y1: float, x2: float, y2: float, value: str, tag: str) -> None:
        if y2 <= y1 or x2 <= x1:
            return
        seed = sum(ord(char) for char in value) or 1
        rows = 5
        row_height = max(2, (y2 - y1) / rows)
        for row in range(rows):
            cursor = x1
            index = 0
            while cursor < x2:
                bar_width = 1 + ((seed + row + index) % 5)
                gap = 1 + ((seed // (index + 1) + row) % 2)
                if (index + row) % 2 == 0:
                    self.canvas.create_rectangle(cursor, y1 + row * row_height, min(cursor + bar_width, x2), y1 + (row + 0.75) * row_height, fill="#111820", outline="", tags=(tag,))
                cursor += bar_width + gap
                index += 1

    def element_bbox(self, element: dict[str, object]) -> tuple[float, float, float, float]:
        x1 = self.origin_x + float(element.get("x", 0)) * self.scale
        y1 = self.origin_y + float(element.get("y", 0)) * self.scale
        x2 = x1 + float(element.get("width", 1)) * self.scale
        y2 = y1 + float(element.get("height", 1)) * self.scale
        return x1, y1, x2, y2

    def add_element(self, element_type: str) -> None:
        if element_type == "table":
            self._open_table_dialog()
            return
        text_field = ""
        text_value = "새 텍스트"
        if element_type == "text" and getattr(self, "data_source_path", None) is not None:
            text_field = _preferred_text_db_field(
                getattr(self, "db_rows", []),
                tuple(getattr(self, "data_source_headers", ())),
            )
            if text_field:
                text_value = "{{" + text_field + "}}"
        barcode_text, barcode_field = _new_code_element_values(
            data_source_connected=self.__dict__.get("data_source_path") is not None,
        )
        defaults = {
            "text": _element("text", text_value, 5, 5, 22, 5, field=text_field, font_size=10),
            "multiline_text": _element("multiline_text", "첫째 줄\n둘째 줄", 5, 5, 34, 12, font_size=9),
            "field": _element("field", "텍스트", 5, 5, 30, 5, field="", font_size=10, align="center"),
            "barcode": _element("barcode", barcode_text, 7, 14, 36, 12, field=barcode_field, font_size=10, align="center"),
            "qr": _element("qr", barcode_text, 16, 12, 18, 18, field=barcode_field, align="center"),
            "box": _element("box", "", 5, 5, 20, 10),
            "line": _element("line", "", 5, 5, 20, 0.5),
            "table": _element("table", "", 5, 5, 35, 18),
            "image": _element("image", "그림", 5, 5, 25, 18, align="center"),
        }
        element = defaults[element_type]
        self.elements.append(element)
        self.selected_id = str(element["id"])
        self.load_selected_properties()
        self.redraw()
        self._animate_selected_element()
        if element_type == "text" and text_field:
            field_label = FIELD_LABELS.get(text_field, text_field)
            self.status_var.set(f"텍스트 요소를 DB 열 '{field_label}'에 연결했습니다.")
        else:
            self.status_var.set(f"{ELEMENT_TYPES[element_type]} 요소를 추가했습니다.")

    def add_image_element(self) -> None:
        self._add_image_from_dialog(title="그림 추가", fit_to_label=False)

    def add_label_image_element(self) -> None:
        self._add_image_template_from_dialog()

    def _add_image_from_dialog(self, *, title: str, fit_to_label: bool) -> None:
        source = filedialog.askopenfilename(
            parent=self,
            initialdir=self.base_dir,
            title=title,
            filetypes=IMAGE_FILE_TYPES,
        )
        if not source:
            return
        try:
            element = self._image_element_from_source(Path(source), fit_to_label=fit_to_label)
        except Exception as exc:
            messagebox.showerror(title, f"그림 파일을 불러올 수 없습니다.\n{exc}")
            return
        self.elements.append(element)
        self.selected_id = str(element["id"])
        self.load_selected_properties()
        self.redraw()
        self._animate_selected_element()
        self.status_var.set("이미지를 라벨 크기에 맞춰 적용했습니다." if fit_to_label else "그림을 추가했습니다.")

    def _image_element_from_source(self, source_path: Path, *, fit_to_label: bool) -> dict[str, object]:
        source_path = Path(source_path)
        image_dir = self.base_dir / "assets" / "images"
        target, image_size = _save_design_image_asset(source_path, image_dir)
        label = self.template["label"]  # type: ignore[index]
        return _image_element_for_label(
            str(target.relative_to(self.base_dir)),
            source_path.stem,
            label,
            image_size,
            fit_to_label=fit_to_label,
        )

    def _add_image_template_from_dialog(self) -> bool:
        source = filedialog.askopenfilename(
            parent=self,
            initialdir=self.base_dir,
            title="도안 불러오기 · 그림 또는 BarTender 미리보기",
            filetypes=[("그림 및 BarTender 도안", IMAGE_FILE_TYPES[0][1] + " *.btw"),
                       ("BarTender 미리보기", "*.btw"), *IMAGE_FILE_TYPES],
        )
        if not source:
            return False
        return self._add_design_reference(Path(source))

    def _add_design_reference(self, source: Path) -> bool:
        original_label = self.template["label"]
        try:
            if not self.elements and Path(source).suffix.lower() == ".btw":
                size = read_bartender_preview(source).info.get("sheet_cell_mm")
                if size:
                    width, height = size
                    if not messagebox.askyesno(
                            "참고 도안 · 한 장 규격 확인",
                            f"저장된 한 장의 크기는 {width:g} × {height:g} mm입니다. 이 크기로 대조할까요?\n"
                            "서식·자동 강조·스크립트·DB는 복원되지 않습니다. 인쇄 전에 실제 용지와 값을 확인하세요.",
                            parent=self, default="no"):
                        return False
                    self.template["label"] = dict(original_label, width_mm=width, height_mm=height, columns=1)
            elements = self._editable_template_elements_from_source(source)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            self.template["label"] = original_label
            messagebox.showerror("도안 템플릿 생성", f"도안 파일을 불러올 수 없습니다.\n{exc}")
            return False
        if self.template["label"] is not original_label:
            self._load_values_to_controls()
        self.elements.extend(elements)
        self.selected_id = str(elements[0]["id"]) if elements else None
        self.load_selected_properties()
        self.redraw()
        self._animate_selected_element()
        if Path(source).suffix.lower() == ".btw":
            self.status_var.set("BTW 참고 그림 · 인쇄 제외 · 실제 용지 크기와 방향을 확인하세요. 문자 추출은 OCR 도안 인식에서 진행합니다.")
        else:
            self.status_var.set("도안을 불러왔습니다. 도안 적용을 누르면 선, 텍스트, 바코드 후보를 생성합니다.")
        return True

    def _editable_template_elements_from_source(self, source_path: Path) -> list[dict[str, object]]:
        source_path = Path(source_path)
        image_dir = self.base_dir / "assets" / "images"
        target, image_size = _save_design_image_asset(source_path, image_dir, reference=True)
        label = self.template["label"]  # type: ignore[index]
        relative_path = str(target.relative_to(self.base_dir))
        guide = _image_element_for_label(
            relative_path,
            f"{source_path.stem} 참고 도안",
            label,
            image_size,
            fit_to_label=True,
            printable=False,
        )
        guide["arrange"] = "behind"
        guide["text"] = f"{source_path.stem} 참고 도안"
        guide["template_role"] = DESIGN_REFERENCE_ROLE
        guide["source_path"] = str(source_path)
        guide["source_image_size"] = list(image_size)
        guide["analysis_applied"] = False
        return [guide]

    def open_ocr_tools(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("OCR 도안 인식")
        dialog.transient(self)
        classic_dialog_window(dialog)
        body = ttk.Frame(dialog, padding=16, style="Dialog.TFrame")
        body.pack(fill="both", expand=True)
        engine = _resolve_tesseract_executable(self.base_dir)
        folder = _tesseract_data_dir(engine, self.base_dir) if engine else None
        options = {ml.AUTO: "auto", **ml.available(folder)}
        remembered = self.template["label"].get("ocr_preference")
        # Preserve a saved choice even when its files need repair. Only installed
        # models are offered in the dropdown.
        previous = next((name for name, code in OCR_LANGUAGE_OPTIONS.items() if code == remembered), ml.AUTO)
        remember = tk.BooleanVar(value=remembered is not None)
        ttk.Checkbutton(body, text="이 도안에 인식 언어만 기억", variable=remember).pack(anchor="w")
        selection = tk.StringVar(value=previous)
        ttk.Label(body, text="인식 언어 · 이름이나 코드로 검색", style="Dialog.TLabel").pack(anchor="w")
        chooser = ttk.Combobox(body, textvariable=selection, values=tuple(options), width=38)
        chooser.pack(fill="x", pady=(4, 8))
        def search(_event):
            term = selection.get().strip().casefold()
            chooser["values"] = tuple(k for k, code in options.items()
                                      if term in k.casefold() or term in code.casefold()) or tuple(options)
        chooser.bind("<KeyRelease>", search)
        ttk.Label(body, text="이미지는 이 PC에서만 처리합니다. 짧은 품번과 혼합 문자는 원본과 대조하세요.",
                  wraplength=420, style="DialogHint.TLabel").pack(anchor="w", pady=(2, 8))
        rule_entry = ttk.Entry(body)
        ttk.Label(body, text="표 검사 (선택) · 열/글자 수/시작 문자   예) 2/10/0").pack(anchor="w")
        rule_entry.pack(fill="x", pady=(3, 8))
        readiness = tk.StringVar(master=dialog)

        def check_models(*_args) -> bool:
            engine = _resolve_tesseract_executable(self.base_dir)
            if engine is None:
                readiness.set("OCR 엔진을 찾지 못했습니다. 전체 설치 파일로 다시 설치하세요.")
                return False
            choice = selection.get()
            selected = DEFAULT_OCR_LANGUAGE if choice == ml.AUTO else OCR_LANGUAGE_OPTIONS.get(choice)
            if not selected:
                readiness.set("검색 후 목록에서 인식 언어를 선택하세요.")
                return False
            token = _OCR_LANGUAGE.set(selected)
            try:
                folder = _tesseract_data_dir(engine, self.base_dir)
                language = _tesseract_language(folder)
                if folder is not None:
                    empty = [code for code in language.split("+")
                             if not (folder / f"{code}.traineddata").stat().st_size]
                    if empty:
                        raise ValueError("비어 있는 OCR 언어 파일 " + ", ".join(empty))
                    if choice == ml.AUTO:
                        osd = folder / "osd.traineddata"
                        ready = osd.is_file() and osd.stat().st_size > 0
                        readiness.set("문자 종류 자동 감지 · 혼합 문서" if ready else "감지 파일 없음 · 한영 기본 판독")
                    else:
                        readiness.set(f"언어 파일 확인 완료 · {language}")
                elif engine.name.lower() == "tesseract.exe" and engine.parent.name.lower() == "ocr":
                    readiness.set("인식 언어 폴더가 없습니다. 전체 설치 파일로 복구하세요.")
                    return False
                else:
                    readiness.set("시스템 OCR 엔진 사용 · 인식할 때 언어 지원을 확인합니다.")
                return True
            except (OSError, ValueError) as exc:
                readiness.set(f"{exc} · 전체 설치 파일로 복구하세요.")
                return False
            finally:
                _OCR_LANGUAGE.reset(token)

        selection.trace_add("write", check_models)
        check_models()
        ttk.Label(body, textvariable=readiness, wraplength=420, style="Dialog.TLabel").pack(
            anchor="w", pady=(0, 8))

        def recognize(load_image: bool) -> None:
            if not check_models():
                messagebox.showwarning("OCR 설치 확인", readiness.get(), parent=dialog)
                return
            try:
                rule = ocr_rules.parse(rule_entry.get())
            except ValueError as exc:
                messagebox.showwarning("표 검사", str(exc), parent=dialog)
                return
            self._ocr_language_label = selection.get()
            remember_language = remember.get()
            dialog.destroy()
            if load_image and not self._add_image_template_from_dialog():
                return
            self.start_apply_design_template(rule=rule, remember=remember_language)

        def review() -> None:
            dialog.destroy()
            self.open_ocr_review_dialog()

        ttk.Button(body, text="이미지 선택 후 인식", command=lambda: recognize(True)).pack(fill="x", pady=3)
        ttk.Button(body, text="현재 도안 인식", command=lambda: recognize(False),
                   state="normal" if self._selected_or_latest_design_reference() else "disabled").pack(fill="x", pady=3)
        ttk.Button(body, text="인식 값 전체 확인", command=review).pack(fill="x", pady=3)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()

    def start_apply_design_template(self, *, rule=None, remember=None) -> None:
        reference = self._selected_or_latest_design_reference()
        if reference is None:
            messagebox.showwarning("도안 적용", "먼저 도안 템플릿으로 PSD/사진 파일을 불러오세요.")
            return
        path = self._element_image_path(reference)
        if path is None:
            messagebox.showerror("도안 적용", "참고 도안 이미지 파일을 찾을 수 없습니다.", parent=self)
            return
        label = copy.deepcopy(self.template["label"])
        reference_id = str(reference["id"])
        signature = self._current_payload_signature()
        language = OCR_LANGUAGE_OPTIONS.get(self.__dict__.get("_ocr_language_label"), "auto")

        if remember is None:
            language = label.get("ocr_preference", "auto")

        def analyze() -> object:
            image = _open_design_image(path)
            with ml.session(image, self.base_dir, language):
                token = ocr_rules.ACTIVE_RULE.set(rule)
                try:
                    return _design_template_elements_from_image(image, label, base_dir=self.base_dir)
                finally:
                    ocr_rules.ACTIVE_RULE.reset(token)

        def apply_generated(result: object) -> None:
            if self._current_payload_signature() != signature:
                self.status_var.set("도안 분석 중 라벨이 변경되어 결과를 적용하지 않았습니다. 다시 시도하세요.")
                return
            current_reference = next(
                (element for element in self.elements if str(element.get("id")) == reference_id),
                None,
            )
            if current_reference is None:
                self.status_var.set("참고 도안이 삭제되어 분석 결과를 적용하지 않았습니다.")
                return
            if not result:
                messagebox.showinfo("도안 적용", "적용할 개체를 찾지 못했습니다.", parent=self)
                return
            if self._confirm_artwork_candidates(label, current_reference, result):
                if self._current_payload_signature() == signature:
                    self._record_history()
                    if remember:
                        self.template["label"]["ocr_preference"] = language
                    elif remember is False:
                        self.template["label"].pop("ocr_preference", None)
                    self._apply_generated_design_template(current_reference, result)

        self._start_background_job("도안 분석", analyze, apply_generated)

    def _confirm_artwork_candidates(self, label, reference, candidates) -> bool:
        # The guide is intentionally excluded from print rendering. Use the
        # stored pixels for comparison, never change the guide's print flag.
        path = self._element_image_path(reference)
        if path is None:
            messagebox.showerror("도안 후보 확인", "원본 이미지를 찾을 수 없습니다.", parent=self)
            return False
        try:
            original = _design_image_on_white(_open_design_image(path))
            if any("_retry" in item for item in candidates):
                from .table_retry import review
                if not review(self, original, candidates):
                    return False
            for item in candidates:
                if item.get("review_source") == "ocr_estimate":
                    ml.pick_font(item, _font_registry())
            output = _render_elements_preview(label, candidates, self.base_dir)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            messagebox.showerror("도안 후보 확인", f"비교 화면을 만들 수 없습니다.\n{exc}", parent=self)
            return False
        dialog = tk.Toplevel(self)
        dialog.title("도안 후보 확인")
        classic_dialog_window(dialog)
        dialog.transient(self)
        dialog.columnconfigure((0, 1), weight=1, uniform="art")
        dialog.rowconfigure(1, weight=1)
        margin = 18
        panel_width = max(240, min(480, (dialog.winfo_screenwidth() - 100) // 2))
        panel_height = max(100, min(350, dialog.winfo_screenheight() - 240))
        ttk.Label(dialog, text="원본과 분석 결과를 비교하세요.", style="Title.TLabel").grid(
            row=0, column=0, columnspan=2, padx=margin, pady=(14, 4), sticky="w")
        for column, (title, image) in enumerate((("원본 이미지 · 인쇄 제외", original),
                                                   ("분석 결과 · 편집할 개체", output))):
            frame = ttk.Frame(dialog)
            frame.grid(row=1, column=column, sticky="nsew", padx=(margin if not column else 6,
                       6 if not column else margin), pady=8)
            frame.columnconfigure(0, weight=1)
            frame.rowconfigure(1, weight=1)
            ttk.Label(frame, text=title, style="PanelTitle.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 5))
            picture = ReviewPicture(frame)
            picture.page.configure(width=panel_width, height=panel_height)
            picture.grid(row=1, column=0, sticky="nsew")
            picture.display(image)
        buttons = ttk.Frame(dialog)
        buttons.grid(row=2, column=0, columnspan=2, sticky="ew", padx=margin, pady=(5, 14))
        buttons.columnconfigure(0, weight=1)
        ttk.Label(buttons, text="적용한 뒤 글자와 바코드 값을 확인하세요.",
                  wraplength=max(140, panel_width*2-280)).grid(row=0, column=0, sticky="w")
        accepted = False

        def accept() -> None:
            nonlocal accepted
            accepted = True
            dialog.destroy()

        ttk.Button(buttons, text="적용", command=accept, style="Primary.TButton").grid(row=0, column=1, padx=(8, 6))
        ttk.Button(buttons, text="취소", command=dialog.destroy, style="Secondary.TButton").grid(row=0, column=2)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        set_initial_window_size(dialog, preferred_width=panel_width*2 + 50, preferred_height=panel_height + 156,
                                minimum_width=540, minimum_height=330)
        dialog.grab_set()
        self.wait_window(dialog)
        return accepted

    def apply_design_template(self) -> None:
        reference = self._selected_or_latest_design_reference()
        if reference is None:
            messagebox.showwarning("도안 적용", "먼저 도안 템플릿으로 PSD/사진 파일을 불러오세요.")
            return
        try:
            generated = self._template_elements_from_reference(reference)
        except Exception as exc:
            messagebox.showerror("도안 적용", f"도안을 분석할 수 없습니다.\n{exc}")
            return
        self._apply_generated_design_template(reference, generated)

    def _apply_generated_design_template(
        self,
        reference: dict[str, object],
        generated: list[dict[str, object]],
    ) -> None:
        if not generated:
            messagebox.showinfo("도안 적용", "생성할 수 있는 선, 텍스트, 바코드 후보를 찾지 못했습니다.")
            return
        review_image_path = str(reference.get("image_path", ""))
        for candidate in generated:
            if candidate.get("review_source"):
                candidate["review_image_path"] = review_image_path
                if candidate.get("type") in TEXT_ELEMENT_TYPES:
                    ml.pick_font(candidate, _font_registry())
        reference_id = str(reference.get("id", ""))
        self.elements = [element for element in self.elements if str(element.get("id")) != reference_id]
        self.elements.extend(generated)
        self.selected_ids = set()
        reference["analysis_applied"] = True
        review_target = next((element for element in generated if str(element.get("type")) in TEXT_ELEMENT_TYPES or _is_code_element(element)), generated[0])
        self.selected_id = str(review_target["id"])
        self.load_selected_properties()
        self.redraw()
        self._animate_selected_element()
        counts = {
            "table": sum(1 for element in generated if str(element.get("type")) == "table"),
            "line": sum(1 for element in generated if str(element.get("type")) == "line"),
            "box": sum(1 for element in generated if str(element.get("type")) == "box"),
            "text": sum(1 for element in generated if str(element.get("type")) in TEXT_ELEMENT_TYPES),
            "barcode": sum(1 for element in generated if _is_code_element(element)),
        }
        status = f"도안 적용 완료: 표 {counts['table']}개, 선 {counts['line']}개, 박스 {counts['box']}개, 텍스트 {counts['text']}개, 바코드 {counts['barcode']}개"
        if counts["text"] or counts["barcode"]:
            status += " - 텍스트와 바코드 값을 확인하세요."
        if counts["text"] and _resolve_tesseract_executable(self.base_dir) is None:
            status += " (OCR 엔진 없음: 텍스트 후보는 직접 수정)"
        self.status_var.set(status)
        if any(candidate.get("review_source") for candidate in generated):
            self.after(100, self.open_ocr_review_dialog)

    def _recognition_review_candidates(self) -> list[dict[str, object]]:
        return [
            element for element in self.elements
            if element.get("printable", True) and element.get("review_source")
            and str(element.get("type")) in TEXT_ELEMENT_TYPES | {"barcode", "qr"}
        ]

    def confirm_recognized_values(self, values: dict[str, str]) -> int:
        """Validate the entire requested batch before changing any recognition state."""
        by_id = {str(element["id"]): element for element in self._recognition_review_candidates()}
        staged: list[tuple[dict[str, object], dict[str, object]]] = []
        for key, raw_value in values.items():
            if key not in by_id:
                raise ValueError("도안이 변경되었습니다. '인식 값 전체 확인'을 다시 열어 주세요.")
            element = by_id[key]
            if element.get("barcode_type") == "unconfirmed":
                raise ValueError("바코드를 두 번 클릭해 종류와 값을 먼저 확인하세요.")
            code = element.get("type") in ("barcode", "qr")
            literal = element.get("review_source") in ("btw", "lafx")
            # str.strip also discards ASCII group/record separators.
            value = raw_value if literal or code else raw_value.strip()
            if not value.strip() or (element.get("review_source") == "placeholder" and value.strip() == BARCODE_FALLBACK_VALUE):
                raise ValueError(f"'{element.get('text', '')}' 항목의 빈 값 또는 임시 값을 원본 값으로 수정하세요.")
            if element.get("locked") and value != str(element.get("text", "")):
                raise ValueError("잠긴 개체의 값은 편집 → 잠금/해제 후 수정하세요.")
            changed = value != element.get("text", "")
            if (literal or (code and changed)) and ("{{" in value or "}}" in value):
                raise ValueError("표시할 고정값을 입력하세요. 데이터 연결은 개체 속성에서 설정하세요.")
            updates = {"text": value}
            if code:
                if "\0" in value:
                    raise ValueError("바코드 값에는 NUL을 사용할 수 없습니다.")
                parts = element.get("gs1_elements") or []
                linked = (element.get("field") or element.get("udi_data") or element.get("serialization")
                          or any(part.get("source_field") or part.get("value_format") for part in parts))
                if linked and changed:
                    raise ValueError("연결된 바코드 값은 개체 속성에서 수정하세요.")
                if parts and _barcode_type(element) not in GS1_TYPES:
                    raise ValueError("GS1 데이터와 바코드 종류를 개체 속성에서 확인하세요.")
                if not linked and _barcode_type(element) in GS1_TYPES:
                    # The renderer uses gs1_elements before text. Keep the two in sync
                    # and validate the entire batch before mutating any element.
                    payload = build_gs1(parse_gs1(value))
                    if not changed and parts and build_gs1(parts).hri != payload.hri:
                        raise ValueError("GS1 표시 값과 인쇄 값이 다릅니다. 개체 속성에서 확인하세요.")
                    if changed or not parts:
                        updates["gs1_elements"] = [dict(ai=x.ai, value=x.value, source_field="")
                                                   for x in payload.elements]
                        updates["text"] = payload.hri
            staged.append((element, updates))
        changes = {element["id"]: updates for element, updates in staged}
        pending = [dict(e, **changes.get(e["id"], {})) for e in by_id.values()
                   if e["id"] in changes or ocr_layout.confirmed(e)]
        ocr_layout.validate_identifiers(pending)
        for element, updates in staged:
            element.update(updates)
            if "gs1_elements" in updates:
                element.pop("recognition_error", None)
            element["review_confirmed"] = True
            ocr_layout.mark_reviewed(element)
        if staged:
            self.load_selected_properties()
            self.redraw()
        return len(staged)

    def open_ocr_review_dialog(self, *, then_print: bool = False) -> None:
        candidates = self._recognition_review_candidates()
        for item in candidates:
            if not ocr_layout.confirmed(item):
                item["review_confirmed"] = False
        if not candidates:
            messagebox.showinfo("인식 값 전체 확인", "검토할 도안 인식 값이 없습니다.", parent=self)
            return

        dialog = tk.Toplevel(self)
        origins = {{"lafx": "Label Artist-II", "btw": "BarTender"}.get(str(i["review_source"]), "OCR")
                   for i in candidates}
        origin = next(iter(origins)) if len(origins) == 1 else "도안"
        dialog.title(f"{origin} · 인쇄 전 확인" if then_print else "인식 값 전체 확인")
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        classic_dialog_window(dialog)
        dialog.transient(self)
        dialog.grab_set()
        set_initial_window_size(dialog, preferred_width=1020, preferred_height=650, minimum_width=760, minimum_height=500)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(1, weight=1)
        ttk.Label(
            dialog,
            text=("BarTender 저장값입니다. DB·스크립트·자동 강조는 적용되지 않습니다. 원본과 값·강조 표시·배치를 대조하세요."
                  if "BarTender" in origins else "문자·바코드 값과 배치를 확인하세요. 원본 DB는 자동 연결되지 않습니다. 다음 화면에서 프린터와 매수를 선택합니다."
                  if then_print else "원본과 값을 대조한 뒤 '전체 값 확인'을 누르세요. 잘못된 값은 먼저 수정하세요."),
            style="Title.TLabel", wraplength=720,
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(16, 10))
        body = ttk.Frame(dialog, padding=(18, 0, 18, 12))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(1, weight=1)
        top_left = ttk.Frame(body)
        top_left.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        heading = tk.StringVar(master=dialog)
        ttk.Label(top_left, textvariable=heading, style="PanelTitle.TLabel").pack(side="left")
        ttk.Label(body, text="인쇄할 값 확인" if then_print else "추정 결과 · 미확인 표시",
                  style="PanelTitle.TLabel").grid(row=0, column=1, sticky="w", padx=(14, 0), pady=(0, 6))
        picture = ReviewPicture(body)
        picture.grid(row=1, column=0, sticky="nsew")
        show_original = tk.BooleanVar(master=dialog, value=not then_print)
        cache_key = None
        page = None

        def display_selection() -> None:
            nonlocal cache_key, page
            if active_key is None:
                return
            item = by_id[active_key]
            path = str(item.get("review_image_path", ""))
            if show_original.get() and self.template["label"].get("btw_proof"):
                from .artist_picture import decode_picture
                heading.set("BTW 저장 당시 그림")
                picture.display(decode_picture(self.template["label"]["btw_proof"]), item.get("ocr_source_region"))
                return
            if not show_original.get() or item.get("review_source") in ("btw", "lafx"):
                heading.set("편집 중인 도안")
                try:
                    picture.display(self.render_preview_image())
                except (OSError, ValueError) as exc:
                    picture.display(None, notice=f"도안 미리보기 실패\n{exc}")
                return
            heading.set("원본 도안")
            if not path:
                picture.display(None)
                return
            angle = item.get("ocr_analysis_rotation", 0)
            try:
                if cache_key != (path, angle):
                    original = _design_image_on_white(_open_design_image(self.base_dir / Path(path)))
                    page = original.rotate(angle, expand=True) if angle else original
                    cache_key = (path, angle)
                picture.display(page, item.get("ocr_source_region"))
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                picture.display(None, notice=f"원본을 열 수 없습니다.\n{exc}")

        if self.template["label"].get("btw_proof") or any(item.get("review_image_path") for item in candidates):
            ttk.Checkbutton(top_left, text="원본 대조", variable=show_original,
                            command=display_selection).pack(side="right")

        result_frame = ttk.Frame(body)
        result_frame.grid(row=1, column=1, sticky="nsew", padx=(14, 0))
        result_frame.columnconfigure(0, weight=1)
        result_frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(result_frame, columns=("source", "value", "state"), show="headings", selectmode="browse")
        for key, title, width in (("source", "근거", 112), ("value", "인식 값", 220), ("state", "상태", 70)):
            tree.heading(key, text=title)
            tree.column(key, width=width, minwidth=60, stretch=key == "value")
        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(result_frame, orient="vertical", command=tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scrollbar.set)
        source_labels = {
            "btw": "BTW 본문", "lafx": "LAFX 본문",
            "code_read": "코드 판독", "text_inference": "문자에서 추정", "placeholder": "임시 값",
            "ocr_estimate": "문자 인식", "ocr_fallback": "영역 추정",
        }
        by_id = {str(element["id"]): element for element in candidates}
        tree.tag_configure("attention", foreground="#96430a", background="#fff0d9")
        for element in candidates:
            key = str(element["id"])
            state = review_state(element)
            tree.insert("", "end", iid=key, tags=("attention",) if state == "재확인" else (), values=(
                source_labels.get(str(element.get("review_source")), "추정"),
                str(element.get("text", "")),
                state,
            ))
        value_var = tk.StringVar()
        ttk.Label(result_frame, text="선택한 값 수정").grid(row=1, column=0, sticky="w", pady=(12, 4))
        value_entry = ttk.Entry(result_frame, textvariable=value_var)
        value_entry.grid(row=2, column=0, sticky="ew")

        drafts = {key: str(element.get("text", "")) for key, element in by_id.items()}
        active_key = None
        scripts = tk.StringVar()
        ttk.Label(result_frame, textvariable=scripts, wraplength=350,
                  style="DialogHint.TLabel").grid(row=3, column=0, sticky="w", pady=(3, 0))

        retry_lang = tk.StringVar(value="영어")
        retry_codes = {}
        if any(c.get("ocr_source_region") for c in candidates):
            retry_row = ttk.Frame(result_frame)
            retry_row.grid(row=5, column=0, sticky="ew", pady=(5, 0))
            engine = _resolve_tesseract_executable(self.base_dir)
            options = ml.available(_tesseract_data_dir(engine, self.base_dir) if engine else None)
            ttk.Combobox(retry_row, textvariable=retry_lang, values=tuple(options),
                         state="readonly", width=18).pack(side="left")

            def reread(use_candidate=False):
                from .ocr_review import line_detail
                item = by_id.get(active_key, {})
                if not item.get("ocr_source_region") or not item.get("review_image_path") or item.get("locked"):
                    return
                try:
                    if use_candidate and item.get("region_candidate"):
                        code, result = item["region_candidate"]
                    else:
                        code = options.get(retry_lang.get())
                        if not code:
                            return
                        image = _open_design_image(self.base_dir / Path(item["review_image_path"]))
                        image = image.rotate(item.get("ocr_analysis_rotation", 0), expand=True)
                        result = ml.line_read(line_detail(image, item["ocr_source_region"]), self.base_dir, code)
                except (OSError, ValueError) as exc:
                    messagebox.showwarning("다시 읽기", str(exc), parent=dialog)
                    return
                if not result:
                    messagebox.showinfo("다시 읽기", "읽을 수 없습니다. 원본을 대조하세요.", parent=dialog)
                elif messagebox.askyesno("검수 후보", f"{code} · {result}\n수정란에 넣을까요?", parent=dialog):
                    retry_codes[active_key] = (code, result)
                    value_var.set(result)

            ttk.Button(retry_row, text="이 줄 다시 읽기", command=reread).pack(side="left")
            if any(c.get("region_candidate") for c in candidates):
                ttk.Button(retry_row, text="자동 후보", command=lambda: reread(True)).pack(side="left")

        def toggle_russian() -> None:
            current = by_id.get(active_key)
            if not current or current.get("locked"):
                return
            text, alt = str(current["text"]), current.get("ocr_alternative")
            if second_reading(text, alt) and value_var.get() in (text, alt):
                value_var.set(alt if value_var.get() == text else text)

        suggestion = ttk.Button(result_frame, text="러시아어 후보 적용", command=toggle_russian)
        suggestion.grid(row=4, column=0, sticky="w", pady=(5, 0))
        suggestion.grid_remove()

        def update_draft(*_args) -> None:
            if active_key is None:
                return
            value = value_var.get()
            drafts[active_key] = value
            tree.set(active_key, "value", value)
            unchanged = value == str(by_id[active_key].get("text", ""))
            state = review_state(by_id[active_key]) if unchanged else "수정 중"
            tree.set(active_key, "state", state)
            tree.item(active_key, tags=("attention",) if state == "재확인" else ())
            # Expose the actual script of visually similar letters without changing the customer's text.
            latin = "ABCEHKMOPTXYaceopxy"
            cyrillic = "АВСЕНКМОРТХУасеорху"
            hint = []
            for name, alphabet in (("영문", latin), ("키릴", cyrillic)):
                letters = "".join(ch for ch in alphabet if ch in value)
                if letters:
                    hint.append(f"{name} {letters}")
            notes = []
            if by_id[active_key].get("ocr_min_confidence", 100) < 70:
                notes.append("확신도가 낮은 단어가 있습니다. 원본과 대조하세요.")
            if hint and (_has_cyrillic(value) or "rus" in str(by_id[active_key].get("ocr_language", ""))):
                notes.append("닮은 문자 구분 · " + " / ".join(hint))
                if not _has_cyrillic(value) and re.search("[A-Za-z]{3,}", value):
                    notes.append("영문으로만 읽었습니다. 러시아어 문구인지 확인하세요.")
            if re.search(r"[A-Za-z][Ѐ-ԯ]|[Ѐ-ԯ][A-Za-z]", value):
                notes.append("한 단어 안에 영문과 키릴 문자가 섞여 있습니다.")
            current = by_id[active_key]
            if current.get("region_candidate"):
                notes.append("자동 후보 · " + current["region_candidate"][1])
            alt = current.get("ocr_alternative")
            different = second_reading(str(current["text"]), alt)
            if different and value in (str(current["text"]), alt) and not current.get("locked"):
                source_word, russian = different
                notes.insert(0, f"러시아어로 다시 읽은 결과 · {source_word} → {russian}")
                suggestion.configure(text="러시아어 후보 적용" if unchanged else "처음 판독값으로 되돌리기")
                suggestion.grid()
            else:
                suggestion.grid_remove()
                suspect = next(ambiguous_words(value), None)
                if suspect and "rus" in str(current.get("ocr_language", "")):
                    notes.insert(0, f"‘{suspect[0]}’에 영문이 있습니다. 원본과 대조하세요.")
            if current.get("locked"):
                notes.append("잠긴 개체입니다. 수정하려면 편집 → 잠금/해제를 누르세요.")
            if current.get("source_symbol") in BARCODE_TYPES:
                original_symbol = BARCODE_TYPES[current["source_symbol"]]
                chosen = BARCODE_TYPES.get(current.get("barcode_type"), "종류 미확인")
                notes.append(f"원본 규격 {original_symbol} · 현재 {chosen}")
            code_info = current.get("barcode_recognition")
            if isinstance(code_info, dict) and current.get("barcode_type") == "unconfirmed":
                notes.append("미판독 · 검토 창을 닫고 파일 → 가져오기 → 미확인 바코드 찾기에서 종류와 값을 지정하세요.")
            elif isinstance(code_info, dict) and code_info.get("method") in ("grid", "stacked"):
                notes.append("저해상도 막대 폭 보정 후 판독 · 실물 스캔 값과 대조하세요.")
            elif isinstance(code_info, dict):
                note = {
                    "pattern_match": "저장값 또는 표시 문자를 막대 패턴과 대조한 복원 후보입니다. 원본 스캔값을 확인하세요.",
                    "overlap_match": "원본 막대가 겹쳐 있습니다. 인쇄 전에 두 바코드를 분리하고 스캔값을 대조하세요.",
                    "tlc39": "TLC39 연결형 MicroPDF417입니다. 원본 연결 데이터와 배치를 유지하세요.",
                    "tlc39_marker": "TLC39 끝 표식입니다. 단독 스캔 대상이 아닙니다.",
                    "hex_grid": "MaxiCode 점 배열 복원 · 기본 메시지, 모드와 보조 메시지를 대조하세요.",
                    "shared_sscc": "글자만 보이는 공유 SSCC입니다. 중복 인쇄를 막기 위해 인쇄하지 않습니다.",
                    "postnet": "POSTNET 길이와 검증 숫자를 확인했습니다. 원본 우편번호와 대조하세요."
                }.get(code_info.get("method"))
                if note:
                    notes.append(note)
            if current.get("recognition_error"):
                notes.append(str(current["recognition_error"]))
            if current.get("source_width_mm"):
                notes.append(f"바코드 여백 포함 폭 {current['source_width_mm']:g} → {current['width']:g} mm · 배치를 확인하세요.")
            if by_id[active_key].get("source_field_hint") and not by_id[active_key].get("field"):
                notes.append(f"원본 필드 {by_id[active_key]['source_field_hint']} 미연결 · 표시된 고정값을 확인하세요.")
            scripts.set("\n".join(notes))

        value_var.trace_add("write", update_draft)

        def select_candidate(_event: tk.Event | None = None) -> None:
            nonlocal active_key
            selection = tree.selection()
            if selection and selection[0] != active_key:
                active_key = selection[0]
                value_entry.configure(state="readonly" if by_id[active_key].get("locked") else "normal")
                value_var.set(drafts[active_key])
                display_selection()

        tree.bind("<<TreeviewSelect>>", select_candidate)

        def apply_review(*, all_values: bool) -> None:
            selection = tree.selection()
            if not selection and not all_values:
                return
            select_candidate()
            values = drafts.copy() if all_values else {selection[0]: drafts[selection[0]]}
            try:
                self.confirm_recognized_values(values)
            except ValueError as exc:
                messagebox.showwarning("인식 값 전체 확인", str(exc), parent=dialog)
                return
            for key in values:
                if key in retry_codes and retry_codes[key][1] == by_id[key]["text"]:
                    by_id[key]["ocr_language"] = retry_codes[key][0]
                    ml.pick_font(by_id[key], _font_registry())
                drafts[key] = str(by_id[key]["text"])
                tree.set(key, "value", drafts[key])
                tree.set(key, "state", "확인")
                tree.item(key, tags=())
            if active_key in values:
                value_var.set(drafts[active_key])
            if then_print:
                if all_values:
                    dialog.destroy()
                    self.open_print_dialog()
                    return
                display_selection()
            remaining = [item for item in candidates if not item.get("review_confirmed")]
            if remaining:
                tree.selection_set(str(remaining[0]["id"]))
                tree.see(str(remaining[0]["id"]))
            else:
                self.status_var.set("도안 인식 값을 모두 검토했습니다. 원본과 첫 장 출력을 대조하세요.")

        controls = ttk.Frame(dialog, padding=(18, 0, 18, 16))
        controls.grid(row=2, column=0, sticky="ew")
        controls.columnconfigure(0, weight=1)
        ttk.Button(controls, text="전체 확인 후 인쇄 설정" if then_print else "전체 값 확인", command=lambda: apply_review(all_values=True), style="Primary.TButton").grid(row=0, column=1, padx=(0, 8))
        ttk.Button(controls, text="선택 값 수정·확인", command=lambda: apply_review(all_values=False), style="Secondary.TButton").grid(row=0, column=2, padx=(0, 8))
        ttk.Button(controls, text="닫기", command=dialog.destroy, style="Secondary.TButton").grid(row=0, column=3)
        if candidates:
            first = next((e for e in candidates if review_state(e) == "재확인"), candidates[0])
            tree.selection_set(str(first["id"]))
            tree.see(str(first["id"]))
            select_candidate()

    def _selected_or_latest_design_reference(self) -> dict[str, object] | None:
        selected = self.selected_element()
        if selected is not None and self._is_design_reference(selected):
            return selected
        for element in reversed(self.elements):
            if self._is_design_reference(element):
                return element
        return None

    def _is_design_reference(self, element: dict[str, object]) -> bool:
        return (
            str(element.get("type")) == "image"
            and str(element.get("template_role")) == DESIGN_REFERENCE_ROLE
            and not bool(element.get("printable", True))
        )

    def _template_elements_from_reference(self, reference: dict[str, object]) -> list[dict[str, object]]:
        path = self._element_image_path(reference)
        if path is None:
            raise FileNotFoundError("참고 도안 이미지 파일을 찾을 수 없습니다.")
        image = _open_design_image(path)
        label = self.template["label"]  # type: ignore[index]
        return _design_template_elements_from_image(image, label, base_dir=self.base_dir)

    def _element_image_path(self, element: dict[str, object]) -> Path | None:
        raw_path = str(element.get("image_path", "")).strip()
        if not raw_path:
            return None
        path = Path(raw_path)
        if not path.is_absolute():
            path = self.base_dir / path
        return path if path.exists() else None

    def add_barcode_element(self, barcode_type: str = "code128") -> None:
        width = 18 if barcode_type in BARCODE_2D_TYPES else 36
        height = 18 if barcode_type in BARCODE_2D_TYPES else 12
        if barcode_type in {"gs1_composite", "maxicode"}:
            width = height = 32
        text, field = _new_code_element_values(data_source_connected=self.__dict__.get("data_source_path") is not None)
        element = _element(
            "barcode",
            text,
            7 if width > 20 else 16,
            12,
            width,
            height,
            field=field,
            font_size=10,
            align="center",
            barcode_type=barcode_type,
        )
        self.elements.append(element)
        self.selected_id = str(element["id"])
        self.load_selected_properties()
        self.redraw()
        self._animate_selected_element()
        self.status_var.set(f"{BARCODE_TYPES.get(barcode_type, 'Code 128')} 요소를 추가했습니다.")

    def add_field_element(self, field: str) -> None:
        label = FIELD_LABELS.get(field, field)
        element = _element("field", f"{label}: {{{{{field}}}}}", 5, 5, 30, 5, field=field, font_size=10, align="left")
        self.elements.append(element)
        self.selected_id = str(element["id"])
        self.load_selected_properties()
        self.redraw()
        self.status_var.set(f"{label} 값을 붙였습니다.")

    def on_canvas_press(self, event: tk.Event) -> None:
        self.canvas.focus_set()
        pointer_x, pointer_y = self._canvas_point(event)
        selected = self.selected_element()
        resize_handle = self.resize_handle_at(pointer_x, pointer_y, selected) if selected is not None and not selected.get("locked") else None
        if selected is not None and resize_handle is not None:
            self.drag_state = {
                "mode": "resize",
                "handle": resize_handle,
                "id": str(selected["id"]),
                "start_x": pointer_x,
                "start_y": pointer_y,
                "element_x": float(selected.get("x", 0)),
                "element_y": float(selected.get("y", 0)),
                "element_w": float(selected.get("width", 1)),
                "element_h": float(selected.get("height", 1)),
            }
            if _barcode_first(selected):
                self.drag_state["barcode_layout"] = dict(selected["barcode_layout"])
                self.drag_state["symbol_bounds"] = self._barcode_canvas_bounds(selected)
            return
        table_divider = self.table_divider_at(pointer_x, pointer_y, selected) if selected is not None and not selected.get("locked") else None
        if selected is not None and table_divider is not None:
            axis, index = table_divider
            self.drag_state = {
                "mode": "table-divider",
                "axis": axis,
                "index": float(index),
                "id": str(selected["id"]),
                "start_x": pointer_x,
                "start_y": pointer_y,
            }
            return

        element = self.find_element_at(pointer_x, pointer_y)
        if element is None:
            self.selected_id = None
            self.selected_ids = set()
            self.drag_state = None
            self.clear_property_panel()
            self.redraw()
            return
        element_id = str(element["id"])
        if int(getattr(event, "state", 0)) & 0x0004:
            selected_ids = self._selected_ids()
            if element_id in selected_ids:
                selected_ids.remove(element_id)
            else:
                selected_ids.add(element_id)
            self.selected_ids = selected_ids
            self.selected_id = element_id if element_id in selected_ids else next(iter(selected_ids), None)
            self.drag_state = None
            self.load_selected_properties()
            self.redraw()
            return
        group_id = str(element.get("group_id", ""))
        if group_id:
            self.selected_ids = {str(item["id"]) for item in self.elements if str(item.get("group_id", "")) == group_id}
        elif element_id not in self._selected_ids():
            self.selected_ids = {element_id}
        self.selected_id = element_id
        if element.get("locked"):
            self.drag_state = None
            self.load_selected_properties()
            self.redraw()
            return
        self.drag_state = {
            "mode": "move",
            "id": self.selected_id,
            "start_x": pointer_x,
            "start_y": pointer_y,
            "element_x": float(element.get("x", 0)),
            "element_y": float(element.get("y", 0)),
            "positions": {
                str(item["id"]): (float(item.get("x", 0)), float(item.get("y", 0)))
                for item in self._selected_elements() if not item.get("locked")
            },
        }
        self.load_selected_properties()
        self.redraw()

    def on_canvas_drag(self, event: tk.Event) -> None:
        if not self.drag_state:
            return
        element = self.selected_element()
        if element is None:
            return
        pointer_x, pointer_y = self._canvas_point(event)
        dx = (pointer_x - float(self.drag_state["start_x"])) / self.scale
        dy = (pointer_y - float(self.drag_state["start_y"])) / self.scale
        if self.drag_state.get("mode") == "table-divider":
            x1, y1, x2, y2 = self.element_bbox(element)
            axis = str(self.drag_state.get("axis", "col"))
            index = int(float(self.drag_state.get("index", 0)))
            if axis == "col":
                ratio = (pointer_x - x1) / max(1.0, x2 - x1)
            else:
                ratio = (pointer_y - y1) / max(1.0, y2 - y1)
            _set_table_axis_position(element, axis, index, ratio)
            self.load_selected_properties()
            self.redraw()
            return
        if self.drag_state.get("mode") == "resize":
            handle = str(self.drag_state.get("handle", "se"))
            if "barcode_layout" in self.drag_state:
                layout = dict(self.drag_state["barcode_layout"])
                dw = dx if "e" in handle else -dx
                dh = dy if "s" in handle else -dy
                if _element_rotation(element) in {90, 270}:
                    dw, dh = dh, dw
                start_w = max(0.1, float(layout["symbol_width_mm"]))
                start_h = max(0.1, float(layout["symbol_height_mm"]))
                # One-axis and diagonal gestures use one common aspect scale.
                ratio = 1 + (dw / start_w if abs(dw / start_w) >= abs(dh / start_h) else dh / start_h)
                try:
                    source = encode_barcode_image(_barcode_type(element), _designer_code_value(element, self.preview_row),
                                                  dict(_barcode_options(element), cell_size=1))
                    dpi = self._validation_dpi()
                    minimum = max(source.width * 25.4 / dpi / start_w, source.height * 25.4 / dpi / start_h)
                    ratio = max(minimum, ratio)
                except ValueError:
                    ratio = max(0.05, ratio)
                layout["symbol_width_mm"] = round(start_w * ratio, 6)
                layout["symbol_height_mm"] = round(start_h * ratio, 6)
                candidate = dict(element, barcode_layout=layout)
                candidate["x"] = float(self.drag_state["element_x"])
                candidate["y"] = float(self.drag_state["element_y"])
                try:
                    image = self._reflow_barcode_element(candidate)
                    sw, sh = image.info["actual_symbol_mm"]
                    self.status_var.set(f"실제 바코드 {sw:.3f} × {sh:.3f} mm · {image.info['module_dots']} dot · 오류 중에도 편집 가능합니다.")
                except ValueError as exc:
                    self.status_var.set(f"데이터 확인 필요: {exc} · 크기 조절 내용은 유지합니다.")
                before = self.drag_state.get("symbol_bounds")
                after = self._barcode_canvas_bounds(candidate)
                if before is not None and after is not None:
                    # Opposite corner remains fixed, including rotated groups.
                    anchor_x = 2 if "w" in handle else 0
                    anchor_y = 3 if "n" in handle else 1
                    candidate["x"] += (before[anchor_x] - after[anchor_x]) / self.scale
                    candidate["y"] += (before[anchor_y] - after[anchor_y]) / self.scale
                element.update(candidate)
                self.redraw()
                return
            start_x = float(self.drag_state["element_x"])
            start_y = float(self.drag_state["element_y"])
            start_w = float(self.drag_state["element_w"])
            start_h = float(self.drag_state["element_h"])
            new_x = start_x
            new_y = start_y
            new_w = start_w
            new_h = start_h
            if "e" in handle:
                new_w = max(MIN_ELEMENT_MM, start_w + dx)
            if "s" in handle:
                new_h = max(0.5, start_h + dy)
            if "w" in handle:
                new_x = start_x + dx
                new_w = start_w - dx
                if new_w < MIN_ELEMENT_MM:
                    new_x = start_x + start_w - MIN_ELEMENT_MM
                    new_w = MIN_ELEMENT_MM
            if "n" in handle:
                new_y = start_y + dy
                new_h = start_h - dy
                if new_h < 0.5:
                    new_y = start_y + start_h - 0.5
                    new_h = 0.5
            element["x"] = round(max(0, new_x), 1)
            element["y"] = round(max(0, new_y), 1)
            element["width"] = round(new_w, 1)
            element["height"] = round(new_h, 1)
        else:
            positions = self.drag_state.get("positions")
            if isinstance(positions, dict):
                for item in self._selected_elements():
                    start = positions.get(str(item["id"]))
                    if start is None or item.get("locked"):
                        continue
                    item["x"] = self._drag_coordinate(float(start[0]) + dx)
                    item["y"] = self._drag_coordinate(float(start[1]) + dy)
            else:
                element["x"] = self._drag_coordinate(float(self.drag_state["element_x"]) + dx)
                element["y"] = self._drag_coordinate(float(self.drag_state["element_y"]) + dy)
        self.load_selected_properties()
        self.redraw()

    def on_canvas_release(self, _event: tk.Event) -> None:
        self.drag_state = None
        self._record_history()

    def on_canvas_double_click(self, event: tk.Event) -> None:
        pointer_x, pointer_y = self._canvas_point(event)
        element = self.find_element_at(pointer_x, pointer_y)
        if element is None:
            element = self.selected_element()
        if element is None:
            return
        self.selected_id = str(element["id"])
        self.drag_state = None
        self.load_selected_properties()
        self.redraw()
        self.open_element_editor(element)

    def on_delete_key(self, event: tk.Event) -> str | None:
        widget_class = ""
        try:
            widget_class = str(event.widget.winfo_class())
        except tk.TclError:
            pass
        if widget_class in {"Entry", "TEntry", "TSpinbox", "TCombobox", "Spinbox", "Text"}:
            return None
        self.delete_selected()
        return "break"

    # --- R06/R07 reference property dialogs -------------------------------
    def _property_dialog(self, title: str, width: int, height: int) -> tuple[tk.Toplevel, ttk.Frame]:
        dialog = tk.Toplevel(self)
        dialog.title(title)
        classic_dialog_window(dialog)
        set_initial_window_size(dialog, preferred_width=width, preferred_height=height,
                                minimum_width=min(width, 480), minimum_height=min(height, 420))
        dialog.transient(self)
        body = scrolling_body(dialog)
        body.columnconfigure(1, weight=1)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        return dialog, body

    @staticmethod
    def _dialog_buttons(body: ttk.Frame, row: int, dialog: tk.Toplevel, apply: Callable[[], None]) -> None:
        buttons = getattr(dialog, "_fixed_actions", None)
        if buttons is None:
            buttons = ttk.Frame(body, style="Dialog.TFrame")
            buttons.grid(row=row, column=0, columnspan=4, sticky="e", pady=(16, 0))
        ttk.Button(buttons, text="취소", command=dialog.destroy, style="Dialog.TButton", width=14).pack(side="right")
        ttk.Button(buttons, text="확인", command=apply, style="DialogPrimary.TButton", width=14).pack(side="right", padx=(0, 8))

    def _db_field_choices(self) -> tuple[list[str], dict[str, str]]:
        headers = tuple(getattr(self, "data_source_headers", ()) or ())
        if not headers and getattr(self, "db_rows", None):
            headers = _db_headers_from_rows(self.db_rows)
        labels = [FIELD_LABELS.get(header, header) for header in headers]
        return labels, {FIELD_LABELS.get(header, header): header for header in headers}

    def _build_db_transform_groups(
        self, body: ttk.Frame, start_row: int, element: dict[str, object],
        state: dict[str, object], base_text: Callable[[], str], open_serial_settings: Callable[[], None],
    ) -> int:
        """Database + transform groups shared by text/barcode dialogs (R06)."""
        db_group = ttk.Labelframe(body, text="데이터베이스", style="Dialog.TLabelframe", padding=12)
        db_group.grid(row=start_row, column=0, columnspan=4, sticky="ew", pady=(12, 0))
        db_group.columnconfigure(1, weight=1)
        db_group.columnconfigure(3, weight=1)
        use_var = tk.BooleanVar(value=bool(str(element.get("field", "")).strip()))
        state["db_use_var"] = use_var
        ttk.Checkbutton(db_group, text="DB 필드 사용", variable=use_var).grid(row=0, column=0, sticky="w")
        ttk.Button(db_group, text="DB 연결...", command=self.connect_data_source_async,
                   style="Dialog.TButton", width=14).grid(row=0, column=3, sticky="e")
        file_label = ttk.Label(db_group, style="Dialog.TLabel")
        file_label.grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 4))
        ttk.Label(db_group, text="테이블", style="Dialog.TLabel").grid(row=2, column=0, sticky="w", padx=(0, 8))
        table_var = tk.StringVar()
        table_box = ttk.Combobox(db_group, textvariable=table_var, state="disabled")
        table_box.grid(row=2, column=1, sticky="ew", padx=(0, 16))
        ttk.Label(db_group, text="필드", style="Dialog.TLabel").grid(row=2, column=2, sticky="w", padx=(0, 8))
        labels, label_to_key = self._db_field_choices()
        current_field = str(element.get("field", "")).strip()
        field_var = tk.StringVar(value=FIELD_LABELS.get(current_field, current_field))
        field_box = ttk.Combobox(db_group, textvariable=field_var, values=labels, state="readonly")
        field_box.grid(row=2, column=3, sticky="ew")
        hint_var = tk.StringVar()
        ttk.Label(db_group, textvariable=hint_var, style="Dialog.TLabel").grid(
            row=3, column=0, columnspan=4, sticky="w", pady=(10, 0))
        state["db_field_var"] = field_var
        state["db_label_to_key"] = label_to_key

        def refresh_db() -> None:
            connected = getattr(self, "data_source_path", None) is not None
            file_label.configure(text=self.data_source_path.name if connected else "")
            table_var.set(self.data_source_path.stem if connected else "")
            new_labels, new_map = self._db_field_choices()
            field_box.configure(values=new_labels)
            state["db_label_to_key"] = new_map
            if field_var.get() not in new_labels and new_labels:
                field_var.set(new_labels[0])
            field_box.configure(state="readonly" if use_var.get() and connected else "disabled")
            hint_var.set("DB 필드 값을 사용합니다." if use_var.get() and connected
                         else "직접 입력한 내용을 사용합니다.")

        use_var.trace_add("write", lambda *_args: refresh_db())
        body.bind("<FocusIn>", lambda _event: refresh_db(), add="+")
        refresh_db()

        transform = ttk.Labelframe(body, text="변환", style="Dialog.TLabelframe", padding=12)
        transform.grid(row=start_row + 1, column=0, columnspan=4, sticky="ew", pady=(12, 0))
        transform.columnconfigure(1, weight=1)
        state["serialization"] = _normalize_serialization(element.get("serialization"))
        state["prefix"] = str(element.get("prefix", ""))
        state["suffix"] = str(element.get("suffix", ""))
        serial_var = tk.StringVar(value=_serialization_summary(state["serialization"]))
        affix_var = tk.StringVar(value=(
            f"{state['prefix']}…{state['suffix']}" if state["prefix"] or state["suffix"] else "<없음>"))
        result_var = tk.StringVar()
        state["transform_result_var"] = result_var

        def refresh_result() -> None:
            serial_var.set(_serialization_summary(state["serialization"]))
            affix_var.set(f"{state['prefix']}…{state['suffix']}"
                          if state["prefix"] or state["suffix"] else "<없음>")
            result_var.set(f"변환 결과: {state['prefix']}{base_text()}{state['suffix']}")

        state["refresh_transform"] = refresh_result
        ttk.Label(transform, text="일련화(E):", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=4, padx=(0, 12))
        ttk.Entry(transform, textvariable=serial_var, state="readonly").grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Button(transform, text="설정", width=6, style="Dialog.TButton",
                   command=open_serial_settings).grid(row=0, column=2, padx=(8, 0), pady=4)
        ttk.Label(transform, text="접두사 및 접미사(P):", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=4, padx=(0, 12))
        ttk.Entry(transform, textvariable=affix_var, state="readonly").grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Button(transform, text="설정", width=6, style="Dialog.TButton",
                   command=lambda: self._open_prefix_suffix_dialog(
                       body.winfo_toplevel(), str(state["prefix"]), str(state["suffix"]),
                       lambda prefix, suffix: (state.__setitem__("prefix", prefix),
                                               state.__setitem__("suffix", suffix), refresh_result())),
                   ).grid(row=1, column=2, padx=(8, 0), pady=4)
        ttk.Label(transform, textvariable=result_var, style="Dialog.TLabel").grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(10, 0))
        refresh_result()
        return start_row + 2

    @staticmethod
    def _apply_db_transform(element: dict[str, object], state: dict[str, object],
                            content: str) -> None:
        use_var = state["db_use_var"]  # type: ignore[assignment]
        field_var = state["db_field_var"]  # type: ignore[assignment]
        label_to_key = state["db_label_to_key"]  # type: ignore[assignment]
        if use_var.get():  # type: ignore[attr-defined]
            field = label_to_key.get(field_var.get(), field_var.get())  # type: ignore[attr-defined]
            element["field"] = field
            element["text"] = "{{" + field + "}}"
        else:
            element["field"] = ""
            element["text"] = content
        for key in ("prefix", "suffix"):
            if state[key]:
                element[key] = state[key]
            else:
                element.pop(key, None)
        if state["serialization"]:
            element["serialization"] = state["serialization"]
        else:
            element.pop("serialization", None)

    def _open_text_properties(self, element: dict[str, object]) -> None:
        dialog, body = self._property_dialog("텍스트 속성", 640, 760)
        is_multiline = str(element.get("type")) == "multiline_text"
        field = str(element.get("field", "")).strip()
        initial = render_element_text(element, self.preview_row) if field else str(element.get("text", ""))
        content_var = tk.StringVar(value=initial)
        ttk.Label(body, text="내용", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=6, padx=(0, 16))
        if is_multiline:
            content_text = tk.Text(body, height=3, font=TYPOGRAPHY.body)
            content_text.insert("1.0", initial)
            content_text.grid(row=0, column=1, columnspan=3, sticky="ew", pady=6)
            get_content = lambda: content_text.get("1.0", "end-1c")
        else:
            ttk.Entry(body, textvariable=content_var).grid(row=0, column=1, columnspan=3, sticky="ew", pady=6)
            get_content = content_var.get
        ttk.Label(body, text="글꼴", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=6, padx=(0, 16))
        font_var = tk.StringVar(value=str(element.get("font_name") or DEFAULT_FONT_NAME))
        ttk.Combobox(body, textvariable=font_var, values=self.font_choices, state="readonly").grid(
            row=1, column=1, columnspan=3, sticky="ew", pady=6)
        ttk.Label(body, text="크기 (pt)", style="Dialog.TLabel").grid(row=2, column=0, sticky="w", pady=6, padx=(0, 16))
        size_var = tk.StringVar(value=f"{float(element.get('font_size', 12)):.2f}")
        ttk.Spinbox(body, textvariable=size_var, from_=4, to=144, increment=0.5, width=12).grid(
            row=2, column=1, sticky="w", pady=6)
        scale_var = tk.StringVar(value=f"{float(element.get('text_scale_x', 1)) * 100:g}")
        ttk.Label(body, text="장평 (%)", style="Dialog.TLabel").grid(row=2, column=2, sticky="e", padx=(8, 4))
        ttk.Spinbox(body, textvariable=scale_var, from_=1, to=500, increment=1, width=8).grid(
            row=2, column=3, sticky="w", pady=6)
        fit_ink = tk.BooleanVar(master=dialog, value=bool(element.get("fit_source_ink")))
        style_group = ttk.Labelframe(body, text="글꼴 스타일", style="Dialog.TLabelframe", padding=12)
        style_group.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(10, 0))
        if element.get("review_source") == "btw":
            ttk.Checkbutton(style_group, text="원본 글자 영역에 맞춤", variable=fit_ink).grid(
                row=1, column=0, columnspan=4, sticky="w", pady=(4, 0))
        style_vars = {}
        for column, (key, label) in enumerate((("bold", "굵게"), ("italic", "기울임"),
                                               ("underline", "밑줄"), ("strikethrough", "취소선"))):
            var = tk.BooleanVar(value=bool(element.get(key)))
            style_vars[key] = var
            ttk.Checkbutton(style_group, text=label, variable=var).grid(row=0, column=column, sticky="w", padx=(0, 48))
        ttk.Label(body, text="글자 색", style="Dialog.TLabel").grid(row=4, column=0, sticky="w", pady=(14, 6), padx=(0, 16))
        color_state = {"value": str(element.get("text_color") or "#111820")}
        color_button = tk.Button(body, text=" ", width=18, bg=color_state["value"],
                                 activebackground=color_state["value"], relief="groove", bd=1)
        color_button.grid(row=4, column=1, sticky="w", pady=(14, 6))

        def pick_color() -> None:
            _rgb, chosen = colorchooser.askcolor(color=color_state["value"], parent=dialog, title="글자 색")
            if chosen:
                color_state["value"] = chosen
                color_button.configure(bg=chosen, activebackground=chosen)

        color_button.configure(command=pick_color)
        align_labels = {"left": "왼쪽 정렬", "center": "가운데 정렬", "right": "오른쪽 정렬"}
        align_var = tk.StringVar(value=align_labels.get(str(element.get("align", "left")), "왼쪽 정렬"))
        if element.get("review_source") == "btw":
            for setting in (size_var, font_var, scale_var, align_var):
                setting.trace_add("write", lambda *_args: fit_ink.set(False))
        ttk.Combobox(body, textvariable=align_var, values=tuple(align_labels.values()), state="readonly").grid(
            row=4, column=2, columnspan=2, sticky="ew", padx=(16, 0), pady=(14, 6))
        state: dict[str, object] = {}
        next_row = self._build_db_transform_groups(body, 5, element, state, get_content,
                                                   lambda: apply(page="serial"))
        content_var.trace_add("write", lambda *_args: state["refresh_transform"]())  # type: ignore[operator]

        def apply(*, page: str = "") -> None:
            try:
                font_size = float(size_var.get())
            except ValueError:
                messagebox.showerror("텍스트 속성", "크기는 숫자로 입력하세요.", parent=dialog)
                return
            if not 4 <= font_size <= 144:
                messagebox.showerror("텍스트 속성", "크기는 4~144pt 범위여야 합니다.", parent=dialog)
                return
            scale = _float_value(scale_var.get(), 0)
            if not 1 <= scale <= 500:
                messagebox.showerror("텍스트 속성", "장평은 1~500% 범위의 숫자로 입력하세요.", parent=dialog)
                return
            draft = copy.deepcopy(element)
            if fit_ink.get() and element.get("review_source") == "btw":
                draft["fit_source_ink"] = True
            else:
                draft.pop("fit_source_ink", None)
                if element.get("review_source") == "btw" and font_size != element.get("font_size"):
                    draft["fit_text_to_box"] = False
            if scale == 100:
                draft.pop("text_scale_x", None)
            else:
                draft["text_scale_x"] = round(scale / 100, 5)
            self._apply_db_transform(draft, state, get_content())
            draft["font_name"] = font_var.get()
            draft["font_size"] = int(font_size) if font_size == int(font_size) else font_size
            draft["align"] = {label: key for key, label in align_labels.items()}[align_var.get()]
            for key, var in style_vars.items():
                if var.get():
                    draft[key] = True
                else:
                    draft.pop(key, None)
            if color_state["value"].lower() != "#111820":
                draft["text_color"] = color_state["value"]
            else:
                draft.pop("text_color", None)
            dialog.destroy()
            if page:
                self.open_element_editor(element, advanced=True, initial_page=page, initial_draft=draft)
                return
            element.clear()
            element.update(draft)
            self.load_selected_properties()
            self.redraw()
            self.status_var.set("텍스트 속성을 적용했습니다.")

        self._dialog_buttons(body, next_row, dialog, apply)
        dialog.grab_set()

    def _open_barcode_properties(self, element: dict[str, object]) -> None:
        dialog, body = self._property_dialog("바코드 속성", 720, 850)
        ttk.Label(body, text="바코드 종류", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=6, padx=(0, 16))
        type_labels = {label: key for key, label in BARCODE_TYPES.items()}
        type_var = tk.StringVar(value=BARCODE_TYPES.get(_barcode_type(element), "Code 128"))
        ttk.Combobox(body, textvariable=type_var, values=tuple(type_labels), state="readonly").grid(
            row=0, column=1, columnspan=3, sticky="ew", pady=6)
        ttk.Label(body, text="데이터", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=6, padx=(0, 16))
        field = str(element.get("field", "")).strip()
        initial = render_element_text(element, self.preview_row) if field else str(element.get("text", ""))
        data_var = tk.StringVar(value=initial)
        ttk.Entry(body, textvariable=data_var).grid(row=1, column=1, columnspan=3, sticky="ew", pady=6)

        group = ttk.Labelframe(body, text="바코드", style="Dialog.TLabelframe", padding=12)
        group.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(12, 0))
        group.columnconfigure(1, weight=1)
        options = _barcode_options(element)
        ttk.Label(group, text="데이터 위치", style="Dialog.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        show_var = tk.BooleanVar(value=bool(options.get("human_readable", True)))
        ttk.Radiobutton(group, text="보이기", value=True, variable=show_var).grid(row=1, column=0, sticky="w", pady=6)
        ttk.Radiobutton(group, text="숨기기", value=False, variable=show_var).grid(row=1, column=1, sticky="w", pady=6)
        layout = element.get("barcode_layout") if isinstance(element.get("barcode_layout"), dict) else None
        position_var = tk.StringVar(value="바코드 오른쪽" if layout and layout.get("hri_position") == "right" else "바코드 아래")
        ttk.Combobox(group, textvariable=position_var, values=("바코드 아래", "바코드 오른쪽"),
                     state="readonly" if layout else "disabled", width=14).grid(row=1, column=2, sticky="w", pady=6)
        ttk.Label(group, text="텍스트", style="Dialog.TLabel").grid(row=2, column=0, columnspan=3, sticky="w", pady=(10, 4))
        ttk.Label(group, text="글꼴", style="Dialog.TLabel").grid(row=3, column=0, sticky="w", pady=4, padx=(0, 12))
        font_var = tk.StringVar(value=str(element.get("font_name") or "Arial"))
        ttk.Combobox(group, textvariable=font_var, values=self.font_choices, state="readonly").grid(
            row=3, column=1, columnspan=2, sticky="ew", pady=4)
        ttk.Label(group, text="크기 (pt)", style="Dialog.TLabel").grid(row=4, column=0, sticky="w", pady=4, padx=(0, 12))
        size_var = tk.StringVar(value=f"{float(element.get('font_size', 9)):.2f}")
        ttk.Spinbox(group, textvariable=size_var, from_=4, to=72, increment=0.5, width=10).grid(
            row=4, column=1, sticky="w", pady=4)
        bold_var = tk.BooleanVar(value=bool(element.get("bold")))
        italic_var = tk.BooleanVar(value=bool(element.get("italic")))
        ttk.Checkbutton(group, text="진하게", variable=bold_var).grid(row=5, column=0, sticky="w", pady=(8, 0))
        ttk.Checkbutton(group, text="기울임", variable=italic_var).grid(row=5, column=1, sticky="w", pady=(8, 0))

        preview = tk.Canvas(body, width=200, height=200, bg="#ffffff",
                            highlightbackground="#9aa9b7", highlightthickness=1)
        preview.grid(row=2, column=2, columnspan=2, sticky="ne", padx=(16, 0), pady=(12, 0))
        preview_images: list[object] = []

        def refresh_preview(*_args: object) -> None:
            preview.delete("all")
            value = data_var.get() or BARCODE_FALLBACK_VALUE
            code_type = type_labels.get(type_var.get(), "code128")
            try:
                active = {k: v for k, v in options.items() if k in option_definitions(code_type)}
                image = encode_barcode_image(code_type, value, dict(active, human_readable=show_var.get()))
                image.thumbnail((200, 200))
                photo = ImageTk.PhotoImage(image, master=dialog)
                preview_images.clear()
                preview_images.append(photo)
                preview.create_image(120, 105, image=photo, anchor="center")
                if show_var.get():
                    preview.create_text(120, 215, text=value, font=TYPOGRAPHY.body)
            except Exception as exc:
                preview.create_text(120, 120, text=str(exc), width=210, font=TYPOGRAPHY.caption)

        type_var.trace_add("write", refresh_preview)
        data_var.trace_add("write", refresh_preview)
        show_var.trace_add("write", refresh_preview)
        refresh_preview()

        state: dict[str, object] = {}
        next_row = self._build_db_transform_groups(body, 3, element, state, data_var.get,
                                                   lambda: apply(page="serial"))
        data_var.trace_add("write", lambda *_args: state["refresh_transform"]())  # type: ignore[operator]

        def apply(*, page: str = "") -> None:
            if not page and not state["db_use_var"].get() and not data_var.get().strip():  # type: ignore[attr-defined]
                messagebox.showerror("바코드 속성", "데이터를 입력하세요.", parent=dialog)
                return
            try:
                font_size = float(size_var.get())
            except ValueError:
                messagebox.showerror("바코드 속성", "크기는 숫자로 입력하세요.", parent=dialog)
                return
            if not 4 <= font_size <= 72:
                messagebox.showerror("바코드 속성", "크기는 4~72pt 범위여야 합니다.", parent=dialog)
                return
            code_type = type_labels.get(type_var.get(), "code128")
            draft = copy.deepcopy(element)
            self._apply_db_transform(draft, state, data_var.get())
            draft["barcode_type"] = code_type
            draft["type"] = "qr" if code_type == "qr" else "barcode"
            if code_type not in BARCODE_2D_TYPES:
                draft.pop("barcode_layout", None)
            new_options = {key: value for key, value in _barcode_options(draft).items()
                           if key in option_definitions(code_type)}
            new_options["human_readable"] = bool(show_var.get())
            draft["barcode_options"] = new_options
            if layout is not None and code_type in BARCODE_2D_TYPES:
                draft["barcode_layout"] = dict(layout, hri_position=(
                    "right" if position_var.get() == "바코드 오른쪽" else "below"))
            draft["font_name"] = font_var.get()
            draft["font_size"] = int(font_size) if font_size == int(font_size) else font_size
            for key, var in (("bold", bold_var), ("italic", italic_var)):
                if var.get():
                    draft[key] = True
                else:
                    draft.pop(key, None)
            dialog.destroy()
            if page:
                self.open_element_editor(element, advanced=True, initial_page=page, initial_draft=draft)
                return
            element.clear()
            element.update(draft)
            self.load_selected_properties()
            self.redraw()
            self.status_var.set("바코드 속성을 적용했습니다.")

        ttk.Button(dialog._fixed_actions, text="고급 바코드 편집 (GS1 / UDI)",
                   command=lambda: apply(page="data"), style="Dialog.TButton").pack(side="left")
        self._dialog_buttons(body, next_row + 1, dialog, apply)
        dialog.grab_set()

    def _open_shape_properties(self, element: dict[str, object]) -> None:
        dialog, body = self._property_dialog("도형 속성", 520, 420)
        ttk.Label(body, text="선 두께 (pt)", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=8, padx=(0, 20))
        width_var = tk.StringVar(value=f"{_stroke_width_mm(element) * 72 / 25.4:.2f}")
        ttk.Spinbox(body, textvariable=width_var, from_=0.25, to=14, increment=0.25, width=16).grid(
            row=0, column=1, columnspan=3, sticky="ew", pady=8)
        style_labels = {"solid": "실선 ─────", "dash": "파선 - - -", "dot": "점선 ·····", "dashdot": "일점쇄선 -·-·-"}
        ttk.Label(body, text="선 스타일", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=8, padx=(0, 20))
        style_var = tk.StringVar(value=style_labels.get(str(element.get("line_style", "solid")), "실선 ─────"))
        ttk.Combobox(body, textvariable=style_var, values=tuple(style_labels.values()), state="readonly").grid(
            row=1, column=1, columnspan=3, sticky="ew", pady=8)
        ttk.Label(body, text="선 종류", style="Dialog.TLabel").grid(row=2, column=0, sticky="w", pady=8, padx=(0, 20))
        kind_box = ttk.Combobox(body, values=("실선 ─────",), state="disabled")
        kind_box.current(0)
        kind_box.grid(row=2, column=1, columnspan=3, sticky="ew", pady=8)
        ttk.Label(body, text="선 색상", style="Dialog.TLabel").grid(row=3, column=0, sticky="w", pady=8, padx=(0, 20))
        stroke_state = {"value": str(element.get("stroke_color") or "#000000")}
        stroke_button = tk.Button(body, text="선 색상 선택...", bg=stroke_state["value"],
                                  fg="#ffffff" if stroke_state["value"].lower() in {"#000000", "#111820"} else "#111820",
                                  activebackground=stroke_state["value"], relief="groove", bd=1)
        stroke_button.grid(row=3, column=1, columnspan=3, sticky="ew", pady=8)

        def pick(target: dict[str, str], button: tk.Button, title: str) -> None:
            _rgb, chosen = colorchooser.askcolor(color=target["value"], parent=dialog, title=title)
            if chosen:
                target["value"] = chosen
                button.configure(bg=chosen, activebackground=chosen)

        stroke_button.configure(command=lambda: pick(stroke_state, stroke_button, "선 색상"))
        fill_var = tk.BooleanVar(value=bool(element.get("fill_enabled")))
        ttk.Checkbutton(body, text="채우기 사용", variable=fill_var).grid(row=4, column=0, sticky="w", pady=8, padx=(0, 20))
        fill_state = {"value": str(element.get("fill_color") or "#ffffff")}
        fill_button = tk.Button(body, text="채우기 색상 선택...", bg=fill_state["value"],
                                activebackground=fill_state["value"], relief="groove", bd=1)
        fill_button.grid(row=4, column=1, columnspan=3, sticky="ew", pady=8)
        fill_button.configure(command=lambda: pick(fill_state, fill_button, "채우기 색상"))

        def refresh_fill(*_args: object) -> None:
            fill_button.configure(state="normal" if fill_var.get() else "disabled")

        fill_var.trace_add("write", refresh_fill)
        refresh_fill()

        def apply(*, advanced: bool = False) -> None:
            try:
                points = float(width_var.get())
            except ValueError:
                messagebox.showerror("도형 속성", "선 두께는 숫자로 입력하세요.", parent=dialog)
                return
            draft = copy.deepcopy(element)
            draft["stroke_width"] = round(max(MIN_STROKE_WIDTH_MM,
                                                 min(MAX_STROKE_WIDTH_MM, points * 25.4 / 72)), 3)
            draft["line_style"] = {label: key for key, label in style_labels.items()}[style_var.get()]
            draft["stroke_color"] = stroke_state["value"]
            if fill_var.get():
                draft["fill_enabled"] = True
                draft["fill_color"] = fill_state["value"]
            else:
                draft.pop("fill_enabled", None)
                draft.pop("fill_color", None)
            dialog.destroy()
            if advanced:
                self.open_element_editor(element, advanced=True, initial_page="size", initial_draft=draft)
                return
            element.clear()
            element.update(draft)
            self.load_selected_properties()
            self.redraw()
            self.status_var.set("도형 속성을 적용했습니다.")

        ttk.Button(body, text="위치·크기 설정…", command=lambda: apply(advanced=True),
                   style="Dialog.TButton").grid(row=5, column=0, sticky="w")
        self._dialog_buttons(body, 6, dialog, apply)
        dialog.grab_set()

    def _open_table_dialog(self, element: dict[str, object] | None = None) -> None:
        dialog, body = self._property_dialog("표 삽입", 520, 340)
        ttk.Label(body, text="행 수", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=10, padx=(0, 24))
        rows_var = tk.StringVar(value=str(element.get("table_rows", 3) if element else 3))
        rows_entry = ttk.Entry(body, textvariable=rows_var)
        rows_entry.grid(row=0, column=1, columnspan=3, sticky="ew", pady=10)
        ttk.Label(body, text="열 수", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=10, padx=(0, 24))
        cols_var = tk.StringVar(value=str(element.get("table_cols", 3) if element else 3))
        ttk.Entry(body, textvariable=cols_var).grid(row=1, column=1, columnspan=3, sticky="ew", pady=10)
        ttk.Label(body, text="위치와 크기는 작업장에서 드래그해 정합니다.", style="Dialog.TLabel").grid(
            row=2, column=0, columnspan=4, sticky="w", pady=(16, 0))

        def apply(*, advanced: bool = False) -> None:
            try:
                rows, cols = int(rows_var.get()), int(cols_var.get())
            except ValueError:
                messagebox.showerror("표 삽입", "행 수와 열 수는 정수로 입력하세요.", parent=dialog)
                return
            if not (1 <= rows <= 20 and 1 <= cols <= 20):
                messagebox.showerror("표 삽입", "행 수와 열 수는 1~20 범위여야 합니다.", parent=dialog)
                return
            if element is None:
                new_element = _element("table", "", 5, 5, 35, 18)
                target = new_element
            else:
                target = copy.deepcopy(element)
            if target.get("table_rows") != rows:
                target["table_row_positions"] = _even_table_positions(rows)
            if target.get("table_cols") != cols:
                target["table_col_positions"] = _even_table_positions(cols)
            target["table_rows"] = rows
            target["table_cols"] = cols
            dialog.destroy()
            if element is None:
                self.elements.append(target)
            elif advanced:
                self.open_element_editor(element, advanced=True, initial_page="size", initial_draft=target)
                return
            else:
                element.update(target)
            self.selected_id = str(target["id"])
            self.load_selected_properties()
            self.redraw()
            self.status_var.set(f"표 {rows}행 × {cols}열을 적용했습니다.")

        if element is not None:
            ttk.Button(body, text="위치·크기 설정…", command=lambda: apply(advanced=True),
                       style="Dialog.TButton").grid(row=3, column=0, sticky="w")
        self._dialog_buttons(body, 4, dialog, apply)
        rows_entry.focus_set()
        rows_entry.select_range(0, "end")
        dialog.grab_set()

    def _open_serialization_dialog(self, parent: tk.Misc, current: object, base_text: str,
                                   on_apply: Callable[[dict[str, object]], None]) -> None:
        dialog = tk.Toplevel(parent)
        dialog.title("일련화")
        classic_dialog_window(dialog)
        set_initial_window_size(dialog, preferred_width=620, preferred_height=460,
                                minimum_width=520, minimum_height=400)
        dialog.transient(parent)  # type: ignore[arg-type]
        dialog.resizable(False, False)
        body = ttk.Frame(dialog, style="Dialog.TFrame", padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        notebook = ttk.Notebook(body)
        notebook.grid(row=0, column=0, sticky="nsew")
        page = ttk.Frame(notebook, style="Dialog.TFrame", padding=14)
        page.columnconfigure(1, weight=1)
        notebook.add(page, text="일련화")
        reset_page = ttk.Frame(notebook, style="Dialog.TFrame", padding=14)
        notebook.add(reset_page, text="다시 설정")
        config = _normalize_serialization(current)
        mode_var = tk.StringVar(value=str(config.get("mode", "off")))
        for column, (value, label) in enumerate((("off", "일련화하지 않음(N)"),
                                                 ("increase", "증가(I)"), ("decrease", "감소(D)"))):
            ttk.Radiobutton(page, text=label, value=value, variable=mode_var).grid(
                row=0, column=column, sticky="w", padx=(0, 32), pady=(0, 14))
        ttk.Label(page, text="방법(M):", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=6, padx=(0, 16))
        method_var = tk.StringVar(value=str(config.get("method", "사전순 및/또는 숫자순")))
        ttk.Combobox(page, textvariable=method_var, values=("사전순 및/또는 숫자순", "숫자순", "사전순"),
                     state="readonly").grid(row=1, column=1, columnspan=2, sticky="ew", pady=6)
        ttk.Label(page, text="문자(L):", style="Dialog.TLabel").grid(row=2, column=0, sticky="w", pady=6, padx=(0, 16))
        charset_var = tk.StringVar(value=str(config.get("charset", "대문자 A-Z")))
        ttk.Combobox(page, textvariable=charset_var, values=("대문자 A-Z", "소문자 a-z", "숫자 0-9"),
                     state="readonly").grid(row=2, column=1, columnspan=2, sticky="ew", pady=6)
        preserve_var = tk.BooleanVar(value=bool(config.get("preserve_length", False)))
        ttk.Checkbutton(page, text="문자 수 보존(P)", variable=preserve_var).grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(10, 6))
        ttk.Label(page, text="증가분", style="Dialog.TLabel").grid(row=4, column=0, sticky="w", pady=6, padx=(0, 16))
        step_var = tk.StringVar(value=str(config.get("step", 1)))
        ttk.Spinbox(page, textvariable=step_var, from_=1, to=9999, width=12).grid(row=4, column=1, sticky="w", pady=6)
        ttk.Label(page, text="문자 수 보존: 자릿수를 넘으면 처음 값으로 순환합니다.",
                  style="DialogHint.TLabel").grid(row=5, column=0, columnspan=3, sticky="w", pady=(12, 0))
        example_var = tk.StringVar()
        ttk.Label(body, textvariable=example_var, style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=(12, 0))
        reset_var = tk.StringVar(value=str(config.get("reset", "never")))
        ttk.Radiobutton(reset_page, text="다시 설정하지 않음", value="never", variable=reset_var).grid(row=0, column=0, sticky="w", pady=6)
        ttk.Radiobutton(reset_page, text="인쇄할 때마다 처음 값부터", value="each_print", variable=reset_var).grid(row=1, column=0, sticky="w", pady=6)

        def current_config() -> dict[str, object]:
            try:
                step = max(1, int(step_var.get()))
            except ValueError:
                step = 1
            return _normalize_serialization({
                "mode": mode_var.get(), "method": method_var.get(), "charset": charset_var.get(),
                "preserve_length": preserve_var.get(), "step": step, "reset": reset_var.get(),
            })

        def refresh_example(*_args: object) -> None:
            example_var.set(" → ".join(_serialization_examples(base_text or "예시", current_config())))

        for var in (mode_var, method_var, charset_var, preserve_var, step_var):
            var.trace_add("write", refresh_example)
        refresh_example()

        def apply() -> None:
            on_apply(current_config())
            dialog.destroy()

        self._dialog_buttons(body, 2, dialog, apply)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()

    def _open_prefix_suffix_dialog(self, parent: tk.Misc, prefix: str, suffix: str,
                                   on_apply: Callable[[str, str], None]) -> None:
        dialog = tk.Toplevel(parent)
        dialog.title("접두사 및 접미사")
        classic_dialog_window(dialog)
        set_initial_window_size(dialog, preferred_width=640, preferred_height=340,
                                minimum_width=520, minimum_height=300)
        dialog.transient(parent)  # type: ignore[arg-type]
        dialog.resizable(False, False)
        body = ttk.Frame(dialog, style="Dialog.TFrame", padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        group = ttk.Labelframe(body, text="입력 텍스트", style="Dialog.TLabelframe", padding=16)
        group.grid(row=0, column=0, sticky="ew")
        group.columnconfigure(1, weight=1)
        ttk.Label(group, text="접두어(P):", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=10, padx=(0, 20))
        prefix_var = tk.StringVar(value=prefix)
        ttk.Entry(group, textvariable=prefix_var).grid(row=0, column=1, sticky="ew", pady=10)
        ttk.Label(group, text="접미어(U):", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=10, padx=(0, 20))
        suffix_var = tk.StringVar(value=suffix)
        ttk.Entry(group, textvariable=suffix_var).grid(row=1, column=1, sticky="ew", pady=10)

        def apply() -> None:
            on_apply(prefix_var.get(), suffix_var.get())
            dialog.destroy()

        self._dialog_buttons(body, 1, dialog, apply)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()

    def open_element_editor(self, element: dict[str, object] | None = None, *, advanced: bool = False, initial_page: str = "data", initial_draft: dict | None = None) -> None:
        element = element or self.selected_element()
        if element is None:
            messagebox.showwarning("요소 편집", "선택된 요소가 없습니다.")
            return
        if element.get("locked"):
            messagebox.showwarning("요소 편집", "잠긴 개체입니다. 잠금/해제 버튼으로 해제한 뒤 편집하세요.")
            return
        element_type = str(element.get("type", ""))
        if element.get("barcode_type") == "unconfirmed":
            from .foreign_barcode import review_symbol
            review_symbol(self, element)
            return
        if element_type in TEXT_ELEMENT_TYPES and not advanced:
            self._open_text_properties(element)
            return
        if _is_code_element(element) and not advanced:
            self._open_barcode_properties(element)
            return
        if element_type in {"box", "line"} and not advanced:
            self._open_shape_properties(element)
            return
        if element_type == "table" and not advanced:
            self._open_table_dialog(element)
            return

        target_element = element
        editor_before = copy.deepcopy(target_element)
        is_barcode_editor = _is_code_element(target_element)
        is_text_editor = str(target_element.get("type", "")) in TEXT_ELEMENT_TYPES
        has_serial_editor = is_barcode_editor or is_text_editor
        editor_original_row = self.preview_row
        editor_row = dict(editor_original_row)
        self.preview_row = editor_row
        if is_barcode_editor:
            element = copy.deepcopy(initial_draft if initial_draft is not None else target_element)
            self._editor_preview_element = element
            self._editor_preview_target_id = str(target_element.get("id", ""))
        elif initial_draft is not None:
            # This editor previews non-barcode properties live. Cancel restores editor_before.
            element.clear()
            element.update(initial_draft)

        editor = tk.Toplevel(self)
        editor.title("바코드 속성" if is_barcode_editor else "요소 편집")
        set_initial_window_size(
            editor,
            preferred_width=1280 if is_barcode_editor else 1040,
            preferred_height=800 if is_barcode_editor else 820,
            minimum_width=840 if is_barcode_editor else 760,
            minimum_height=620 if is_barcode_editor else 560,
        )
        classic_dialog_window(editor)
        editor.transient(self)
        editor.columnconfigure(0, weight=0 if is_barcode_editor else 1)
        editor.rowconfigure(0, weight=0 if is_barcode_editor else 1)
        if is_barcode_editor:
            editor.columnconfigure(1, weight=1)
            editor.rowconfigure(1, weight=1)
            editor.rowconfigure(2, weight=0)
            header = ttk.Frame(editor, style="Surface.TFrame", padding=(18, 10))
            header.grid(row=0, column=0, columnspan=2, sticky="ew")
            heading = ttk.Frame(header, style="Surface.TFrame")
            heading.pack(fill="x")
            ttk.Label(heading, text="바코드 속성", style="PanelTitle.TLabel").pack(side="left")
            apply_window_icon(editor, base_dir=self.base_dir, install_dir=self.install_dir, app_role="designer")
            symbol_strip = ttk.Frame(header, style="Surface.TFrame")
            symbol_strip.pack(fill="x", pady=(8, 0))
            symbol_strip.columnconfigure(1, weight=1)
            ttk.Label(symbol_strip, text="바코드 종류").grid(row=0, column=0, sticky="w", padx=(0, 12))
            body_host = ttk.Frame(editor, style="Surface.TFrame")
            body_host.grid(row=1, column=0, columnspan=2, sticky="nsew")
            body_host.columnconfigure(1, weight=1)
            body_host.rowconfigure(0, weight=1)
            preview_panel = BarcodeEditorPreview(body_host)
            preview_panel.grid(row=0, column=2, sticky="nsew", padx=(0, 10))
            preview_canvas = preview_panel.canvas
            editor._barcode_preview_canvas = preview_canvas
            editor._barcode_preview_panel = preview_panel
            sidebar = ttk.Frame(body_host, style="Surface.TFrame", padding=(10, 8, 8, 8))
            sidebar.grid(row=0, column=0, rowspan=2, sticky="nsw")
            ttk.Label(sidebar, text="속성", style="HeaderTitle.TLabel").pack(anchor="w", padx=4, pady=(0, 8))
            navigation = ttk.Treeview(sidebar, show="tree", selectmode="browse", height=5, style="EditorNav.Treeview")
            navigation.pack(fill="y", expand=True)
            navigation.column("#0", width=165, minwidth=150, stretch=False)
            navigation.insert("", "end", iid="data", text="데이터 원본")
            navigation.insert("", "end", iid="serial", text="일련화")
            navigation.insert("", "end", iid="size", text="바코드 종류·크기")
            navigation.insert("", "end", iid="hri", text="표시문자")
            style = ttk.Style(editor)
            style.configure("EditorNav.Treeview", rowheight=26, background=DIALOG_BG,
                            foreground=COLORS.text_primary, fieldbackground=DIALOG_BG,
                            borderwidth=0, font=TYPOGRAPHY.body)
            style.map("EditorNav.Treeview", background=[("selected", "#cce4f7")],
                      foreground=[("selected", COLORS.text_primary)])
            page_host = ttk.Frame(body_host, style="Surface.TFrame")
            page_host.grid(row=0, column=1, sticky="nsew", padx=(0, 8), pady=(8, 0))
            page_host.columnconfigure(0, weight=1)
            page_host.rowconfigure(0, weight=1)
            content_tab = ttk.Frame(page_host, style="Surface.TFrame")
            size_tab = ttk.Frame(page_host, style="Surface.TFrame")
            hri_tab = ttk.Frame(page_host, style="Surface.TFrame")
            serial_tab = ttk.Frame(page_host, style="Surface.TFrame")
            advanced_tab = ttk.Frame(page_host, style="Surface.TFrame")
            for panel in (content_tab, size_tab, hri_tab, serial_tab, advanced_tab):
                panel.grid(row=0, column=0, sticky="nsew")
                panel.grid_remove()
                panel.columnconfigure(0, weight=1)
                panel.rowconfigure(0, weight=1)
            pages = {"data": content_tab, "serial": serial_tab, "size": size_tab, "hri": hri_tab, "advanced": advanced_tab}
            active_editor_page = "data"
            def layout_editor(_event=None):
                preview_panel.grid_remove()
            ttk.Button(symbol_strip, text="미리보기", command=preview_panel.open_large).grid(row=0, column=2, padx=(10, 0))
            body_host.bind("<Configure>", layout_editor)
            def show_editor_page(key: str) -> None:
                nonlocal active_editor_page
                active_editor_page = key
                if key == "serial" and hasattr(editor, "_serial_context_refresh"):
                    editor._serial_context_refresh()
                for panel in pages.values():
                    panel.grid_remove()
                pages[key].grid()
                if key in {"data", "serial", "size", "hri"} and navigation.selection() != (key,):
                    navigation.selection_set(key)
                if key == "advanced" and navigation.exists("advanced") and navigation.selection() != (key,):
                    navigation.selection_set("advanced")
                layout_editor()
            def select_editor_page(_event: tk.Event | None = None) -> None:
                selection = navigation.selection()
                if selection:
                    show_editor_page(str(selection[0]))
            navigation.bind("<<TreeviewSelect>>", select_editor_page)
            editor._barcode_nav = navigation
            editor._barcode_pages = pages
            editor._barcode_show_page = show_editor_page
            preview_status = ttk.Label(heading, style="Hint.TLabel")
            preview_status.pack(side="right")
        else:
            editor.rowconfigure(0, weight=0)
            editor.rowconfigure(1, weight=1)
            header = ttk.Frame(editor, style="Surface.TFrame", padding=(18, 10))
            header.grid(row=0, column=0, sticky="ew")
            property_type = str(target_element.get("type", ""))
            property_title = {"image": "그림 속성", "line": "선 속성", "box": "도형 속성", "table": "표 속성"}.get(property_type, "텍스트 속성")
            ttk.Label(header, text=property_title, style="PanelTitle.TLabel").pack(side="left")
            apply_window_icon(editor, base_dir=self.base_dir, install_dir=self.install_dir, app_role="designer")
            body_host = ttk.Frame(editor, style="Surface.TFrame")
            body_host.grid(row=1, column=0, sticky="nsew")
            body_host.columnconfigure(1, weight=1)
            body_host.rowconfigure(0, weight=1)
            sidebar = ttk.Frame(body_host, style="Surface.TFrame", padding=(10, 8, 8, 8))
            sidebar.grid(row=0, column=0, sticky="nsw")
            ttk.Label(sidebar, text="속성", style="HeaderTitle.TLabel").pack(anchor="w", padx=4, pady=(0, 8))
            navigation = ttk.Treeview(sidebar, show="tree", selectmode="browse", height=5, style="EditorNav.Treeview")
            navigation.pack(fill="y", expand=True)
            navigation.column("#0", width=165, minwidth=150, stretch=False)
            entries = (("data", "데이터 원본"), ("serial", "일련화"), ("hri", "글꼴·정렬"), ("size", "위치·크기")) if is_text_editor else (
                (("data", "표 구성"), ("hri", "셀 내용"), ("size", "위치·크기")) if property_type == "table" else
                (("data", "그림" if property_type == "image" else "모양"), ("size", "위치·크기")))
            for key, label in entries:
                navigation.insert("", "end", iid=key, text=label)
            style = ttk.Style(editor)
            style.configure("EditorNav.Treeview", rowheight=26, background=DIALOG_BG,
                            foreground=COLORS.text_primary, fieldbackground=DIALOG_BG,
                            borderwidth=0, font=TYPOGRAPHY.body)
            style.map("EditorNav.Treeview", background=[("selected", "#cce4f7")], foreground=[("selected", COLORS.text_primary)])
            page_host = ttk.Frame(body_host, style="Surface.TFrame")
            page_host.grid(row=0, column=1, sticky="nsew", padx=(0, 8), pady=(8, 0))
            page_host.columnconfigure(0, weight=1)
            page_host.rowconfigure(0, weight=1)
            content_tab, serial_tab, hri_tab, size_tab = (ttk.Frame(page_host, style="Surface.TFrame") for _ in range(4))
            pages = {"data": content_tab, "serial": serial_tab, "hri": hri_tab, "size": size_tab}
            for panel in pages.values():
                panel.grid(row=0, column=0, sticky="nsew")
                panel.grid_remove()
                panel.columnconfigure(0, weight=1)
                panel.rowconfigure(0, weight=1)
            active_editor_page = "data"
            def show_editor_page(key: str) -> None:
                nonlocal active_editor_page
                active_editor_page = key
                if key == "serial" and hasattr(editor, "_serial_context_refresh"):
                    editor._serial_context_refresh()
                for panel in pages.values():
                    panel.grid_remove()
                pages[key].grid()
                if navigation.selection() != (key,):
                    navigation.selection_set(key)
            navigation.bind("<<TreeviewSelect>>", lambda _e: show_editor_page(str(navigation.selection()[0])) if navigation.selection() else None)
            editor._property_nav = navigation
            editor._property_pages = pages
            editor._property_show_page = show_editor_page
            navigation.selection_set("data")
            show_editor_page("data")
        editor_body = ttk.Frame(content_tab, style="Surface.TFrame")
        editor_body.grid(row=0, column=0, sticky="nsew")
        editor_body.columnconfigure(0, weight=1)
        editor_body.rowconfigure(0, weight=1)
        editor_canvas = tk.Canvas(
            editor_body,
            width=420,
            height=360,
            bg=DIALOG_BG,
            highlightthickness=0,
            bd=0,
        )
        editor_canvas.grid(row=0, column=0, sticky="nsew")
        editor_scroll = ttk.Scrollbar(editor_body, orient="vertical", command=editor_canvas.yview)
        editor_scroll.grid(row=0, column=1, sticky="ns")
        editor_canvas.configure(yscrollcommand=editor_scroll.set)
        frame = ttk.Frame(editor_canvas, style="Surface.TFrame", padding=(18, 14, 18, 16))
        editor_window = editor_canvas.create_window((0, 0), window=frame, anchor="nw")
        frame.columnconfigure(1, weight=1)
        size_frame = frame
        hri_frame = frame
        if size_tab is not None:
            def make_scroll_page(tab):
                canvas = tk.Canvas(tab, bg=DIALOG_BG, highlightthickness=0)
                canvas.grid(row=0, column=0, sticky="nsew")
                scroll = ttk.Scrollbar(tab, orient="vertical", command=canvas.yview)
                scroll.grid(row=0, column=1, sticky="ns")
                canvas.configure(yscrollcommand=scroll.set)
                body = ttk.Frame(canvas, style="Surface.TFrame", padding=12)
                body.columnconfigure(0, weight=1)
                body.columnconfigure(1, weight=1)
                handle = canvas.create_window((0, 0), window=body, anchor="nw")
                body.bind("<Configure>", lambda _e:canvas.configure(scrollregion=canvas.bbox("all")))
                canvas.bind("<Configure>", lambda e:canvas.itemconfigure(handle, width=e.width))
                canvas.bind("<MouseWheel>", lambda e:canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
                return canvas, body
            size_canvas, size_frame = make_scroll_page(size_tab)
            hri_canvas, hri_frame = make_scroll_page(hri_tab)

        def sync_editor_scrollregion(_event: tk.Event | None = None) -> None:
            editor_canvas.configure(scrollregion=editor_canvas.bbox("all"))

        def sync_editor_width(event: tk.Event) -> None:
            editor_canvas.itemconfigure(editor_window, width=max(1, event.width))

        def scroll_editor(event: tk.Event) -> str:
            delta = -1 if event.delta > 0 else 1
            if is_barcode_editor and active_editor_page == "advanced":
                controller = controllers.get("active")
                if controller is not None and hasattr(controller, "scroll_canvas"):
                    controller.scroll_canvas.yview_scroll(delta, "units")
                return "break"
            canvas = {"size": size_canvas, "hri": hri_canvas}.get(active_editor_page, editor_canvas)
            if not is_barcode_editor or active_editor_page != "advanced":
                canvas.yview_scroll(delta, "units")
            return "break"

        frame.bind("<Configure>", sync_editor_scrollregion)
        editor_canvas.bind("<Configure>", sync_editor_width)
        editor.bind("<MouseWheel>", scroll_editor)
        def reveal_focused_input(event):
            if not is_barcode_editor or active_editor_page != "advanced":
                return
            controller = controllers.get("active")
            if controller is None or not hasattr(controller, "scroll_canvas"):
                return
            canvas = controller.scroll_canvas
            widget = event.widget
            ancestor = widget.master
            while ancestor is not None and ancestor is not canvas:
                ancestor = ancestor.master
            if ancestor is not canvas:
                return
            region = canvas.bbox("all")
            if not region:
                return
            top = widget.winfo_rooty() - canvas.winfo_rooty()
            bottom = top + widget.winfo_height()
            shift = top if top < 0 else bottom - canvas.winfo_height() if bottom > canvas.winfo_height() else 0
            if shift:
                canvas.yview_moveto(max(0, canvas.yview()[0] + shift / max(1, region[3]-region[1])))
        editor.bind("<FocusIn>", reveal_focused_input, add="+")

        type_var = tk.StringVar(value=ELEMENT_TYPES.get(str(element.get("type")), "텍스트"))
        code_var = tk.StringVar(value=BARCODE_TYPES.get(_barcode_type(element), "Code 128"))
        text_var = tk.StringVar(value=str(element.get("text", "")))
        field_var = tk.StringVar(value=str(element.get("field", "")))
        editor_headers = (tuple(getattr(self, "data_source_headers", ())) if self.data_source_path is not None and self.db_rows else ()) + tuple(str(rule["name"]) for rule in self.template.get("value_rules", []))
        editor_option_to_key, editor_key_to_option = _data_field_option_maps(editor_headers)
        value_rules_before = copy.deepcopy(self.template.get("value_rules", []))
        value_profile_before = self.template.get("value_profile_id", "")
        value_rules_changed = [False]

        def preview_generated_row(rules: list[dict[str, object]], source_row: dict[str, str] | None = None) -> dict[str, str]:
            from .value_rules import compile_generated_labels
            source = dict(editor_original_row if source_row is None else source_row)
            generated = compile_generated_labels([source], [1], rules)
            return generated[0].row if generated else source
        selected_field = field_var.get()
        if selected_field not in editor_key_to_option:
            selected_field = next(
                (header for header in editor_headers if canonical_db_field(header) == field_var.get()),
                "",
            )
        editor_field_option_var = tk.StringVar(value=editor_key_to_option.get(selected_field, "연결 안 함"))
        selected_serial = next((rule for rule in value_rules_before if rule.get("name") == selected_field and rule.get("kind") == "serial"), None)
        general_mode_var = tk.StringVar(value="db" if selected_field and selected_serial is None else "fixed")
        align_var = tk.StringVar(value=ALIGNMENTS.get(str(element.get("align", "left")), "왼쪽"))
        arrange_var = tk.StringVar(value=ARRANGE_MODES.get(str(element.get("arrange", "normal")), "일반"))
        rotation_var = tk.StringVar(value=ELEMENT_ROTATION_LABELS[_element_rotation(element)])
        x_var = tk.StringVar(value=str(element.get("x", 0)))
        y_var = tk.StringVar(value=str(element.get("y", 0)))
        w_var = tk.StringVar(value=str(element.get("width", 1)))
        h_var = tk.StringVar(value=str(element.get("height", 1)))
        font_var = tk.StringVar(value=str(element.get("font_size", 10)))
        font_name_var = tk.StringVar(value=str(element.get("font_name") or DEFAULT_FONT_NAME))
        reverse_var = tk.BooleanVar(value=bool(element.get("reverse", False)))
        required_var = tk.BooleanVar(value=bool(element.get("required", False)))
        table_rows_var = tk.StringVar(value=str(_table_shape(element)[0]))
        table_cols_var = tk.StringVar(value=str(_table_shape(element)[1]))
        stroke_width_var = tk.StringVar(value=f"{_stroke_width_mm(element):g}")
        barcode_options = _barcode_options(element) if _is_code_element(element) else dict(BARCODE_OPTION_DEFAULTS)
        module_width_var = tk.StringVar(value=str(barcode_options.get("module_width", 0)))
        wide_ratio_var = tk.StringVar(value=str(barcode_options.get("wide_ratio", 2.5)))
        quiet_zone_var = tk.StringVar(value=str(barcode_options.get("quiet_zone", 10)))
        human_readable_var = tk.BooleanVar(value=bool(barcode_options.get("human_readable", True)))
        check_digit_var = tk.StringVar(value=BARCODE_CHECK_DIGIT_LABELS.get(str(barcode_options.get("check_digit", "auto")), "자동"))
        cell_size_var = tk.StringVar(value=str(barcode_options.get("cell_size", 0)))
        initial_layout = element.get("barcode_layout") or _new_barcode_layout(float(element["width"]), float(element["height"]))
        layout_modes = {"기존 배치": "legacy", "바코드 크기 우선": "size", "모듈 크기 고정": "module"}
        layout_mode_var = tk.StringVar(value=("기존 배치" if "barcode_layout" not in element else
            next(label for label, key in layout_modes.items() if key == initial_layout["size_mode"])))
        symbol_w_var = tk.StringVar(value=str(initial_layout["symbol_width_mm"]))
        symbol_h_var = tk.StringVar(value=str(initial_layout["symbol_height_mm"]))
        hri_position_var = tk.StringVar(value="오른쪽" if initial_layout["hri_position"] == "right" else "아래")
        hri_gap_var = tk.StringVar(value=str(initial_layout["hri_gap_mm"]))
        hri_font_mode_var = tk.StringVar(value="자동 맞춤" if initial_layout["hri_font_mode"] == "auto" else "지정 크기")
        actual_size_var = tk.StringVar()
        qr_ecc_var = tk.StringVar(value=str(barcode_options.get("qr_ecc", "M")))
        pdf417_rows_var = tk.StringVar(value=str(barcode_options.get("pdf417_rows", 0)))
        pdf417_columns_var = tk.StringVar(value=str(barcode_options.get("pdf417_columns", 0)))
        pdf417_security_var = tk.StringVar(value=str(barcode_options.get("pdf417_security", 2)))
        editor_advanced_options = dict(barcode_options)
        last_editor_code_type = _barcode_type(element)
        type_option_cache = {last_editor_code_type:dict(barcode_options)}
        applying = False

        def add_row(row: int, label: str, widget: tk.Widget, parent=None) -> None:
            caption = ttk.Label(parent or frame, text=label)
            caption.grid(row=row, column=0, sticky="w", padx=(0, 10), pady=6)
            widget.grid(row=row, column=1, sticky="ew", pady=6)
            return caption

        type_combo = ttk.Combobox(frame, textvariable=type_var, values=[ELEMENT_TYPES[key] for key in VISIBLE_ELEMENT_TYPE_KEYS], state="readonly")
        code_combo = ttk.Combobox(symbol_strip if is_barcode_editor else frame, textvariable=code_var, values=list(BARCODE_TYPES.values()), state="readonly")
        text_editor = tk.Text(
            frame,
            height=4,
            wrap="word",
            undo=True,
            font=TYPOGRAPHY.body,
            bg=COLORS.surface,
            fg=COLORS.text_primary,
            relief="solid",
            bd=1,
        )
        text_editor.insert("1.0", text_var.get())
        editor_field_combo = ttk.Combobox(
            frame,
            textvariable=editor_field_option_var,
            values=list(editor_option_to_key),
            state="readonly",
        )
        serial_action = ttk.Frame(frame, style="Surface.TFrame")
        serial_action.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(4, 8))
        ttk.Label(serial_action, text="번호를 자동으로 만들거나 DB 값 일부를 바꿉니다.", style="Hint.TLabel").pack(side="left")
        serial_button = ttk.Button(serial_action, text="일련화 설정…")
        serial_button.pack(side="right")
        align_combo = ttk.Combobox(hri_frame if is_text_editor else size_frame, textvariable=align_var, values=list(ALIGNMENTS.values()), state="readonly")
        arrange_combo = ttk.Combobox(size_frame, textvariable=arrange_var, values=list(ARRANGE_MODES.values()), state="readonly")
        rotation_combo = ttk.Combobox(size_frame, textvariable=rotation_var, values=list(ELEMENT_ROTATION_LABELS.values()), state="readonly")
        font_combo = ttk.Combobox(hri_frame, textvariable=font_name_var, values=self.font_choices, state="readonly")
        if is_barcode_editor:
            code_combo.grid(row=0, column=1, sticky="ew")
            ttk.Label(frame, text="데이터 원본", style="HeaderTitle.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
            input_modes = ttk.Frame(frame, style="Surface.TFrame")
            input_modes.grid(row=2, column=0, columnspan=2, sticky="ew", pady=8)
            ttk.Radiobutton(input_modes, text="직접 입력", value="fixed", variable=general_mode_var,
                            command=lambda: change_general_input()).pack(side="left")
            ttk.Radiobutton(input_modes, text="DB / 엑셀 연결", value="db", variable=general_mode_var,
                            command=lambda: change_general_input()).pack(side="left", padx=12)
        elif not is_text_editor:
            # The selected element already determines its type.
            type_combo.grid_remove()
            code_combo.grid_remove()
        data_label = add_row(3 if is_barcode_editor else 2, "바코드 데이터" if is_barcode_editor else "텍스트/데이터", text_editor)
        editor_field_label = ttk.Label(frame, text="DB 열")
        editor_field_label.grid(row=4 if is_barcode_editor else 3, column=0, sticky="w", padx=(0, 10), pady=6)
        editor_field_combo.grid(row=4 if is_barcode_editor else 3, column=1, sticky="ew", pady=6)
        add_row(4, "정렬", align_combo, hri_frame if is_text_editor else size_frame)
        add_row(5, "배치", arrange_combo, size_frame)
        add_row(6, "방향", rotation_combo, size_frame)
        add_row(7, "글꼴", font_combo, hri_frame)
        if is_text_editor:
            add_row(8, "글자크기(pt)", ttk.Entry(hri_frame, textvariable=font_var), hri_frame)
        if is_barcode_editor:
            actual_value_var = tk.StringVar()
            ttk.Label(frame, text="현재 읽은 값", style="Hint.TLabel").grid(row=5, column=0, sticky="w", pady=(12,4))
            ttk.Label(frame, textvariable=actual_value_var, wraplength=480).grid(row=5, column=1, sticky="ew", pady=(12,4))
            ttk.Label(hri_frame, text="표시문자", style="HeaderTitle.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
            add_row(8, "글자크기(pt)", ttk.Entry(hri_frame, textvariable=font_var), hri_frame)

        numeric = ttk.Frame(size_frame, style="Surface.TFrame")
        numeric.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        for column in range(5):
            numeric.columnconfigure(column, weight=1)
        for column, (label, variable) in enumerate((("왼쪽 위치(mm)", x_var), ("위쪽 위치(mm)", y_var), ("전체 가로(mm)", w_var), ("전체 세로(mm)", h_var), ("글자크기(pt)", font_var))):
            ttk.Label(numeric, text=label).grid(row=0, column=column, sticky="w", padx=(0 if column == 0 else 6, 0))
            ttk.Entry(numeric, textvariable=variable, width=7).grid(row=1, column=column, sticky="ew", padx=(0 if column == 0 else 6, 0), pady=(4, 0))
        ttk.Checkbutton(numeric, text="텍스트 반전", variable=reverse_var).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Checkbutton(numeric, text="연결된 값 필수", variable=required_var).grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(8, 0)
        )
        ttk.Label(numeric, text="행").grid(row=2, column=2, sticky="w", padx=(6, 0), pady=(8, 0))
        ttk.Entry(numeric, textvariable=table_rows_var, width=7).grid(row=3, column=2, sticky="ew", padx=(6, 0), pady=(4, 0))
        ttk.Label(numeric, text="열").grid(row=2, column=3, sticky="w", padx=(6, 0), pady=(8, 0))
        ttk.Entry(numeric, textvariable=table_cols_var, width=7).grid(row=3, column=3, sticky="ew", padx=(6, 0), pady=(4, 0))
        stroke_width_label = ttk.Label(numeric, text="선두께(mm)")
        stroke_width_label.grid(row=2, column=4, sticky="w", padx=(6, 0), pady=(8, 0))
        stroke_width_entry = ttk.Entry(numeric, textvariable=stroke_width_var, width=7)
        stroke_width_entry.grid(row=3, column=4, sticky="ew", padx=(6, 0), pady=(4, 0))
        for widget in numeric.winfo_children():
            info = widget.grid_info()
            if int(info.get("row", -1)) >= 2 or int(info.get("column", -1)) == 4:
                widget.grid_remove()
        numeric.columnconfigure(4, weight=0)
        if is_text_editor:
            ttk.Checkbutton(hri_frame, text="텍스트 반전", variable=reverse_var).grid(row=9, column=0, columnspan=2, sticky="w")
            ttk.Checkbutton(frame, text="연결된 값 필수", variable=required_var).grid(row=9, column=0, columnspan=2, sticky="w")
        elif not is_barcode_editor:
            data_label.grid_remove()
            text_editor.grid_remove()
            serial_action.grid_remove()
            property_type = str(target_element.get("type", ""))
            if property_type == "image":
                ttk.Label(frame, text="그림 파일", style="HeaderTitle.TLabel").grid(row=0, column=0, sticky="w")
                source_name = (f"{element['text']} · 도안에 포함됨" if "artist_picture_png" in element
                               else str(element.get("image_path", "")))
                ttk.Label(frame, text=source_name, wraplength=500).grid(row=1, column=0, columnspan=2, sticky="w", pady=8)
            elif property_type == "table":
                add_row(0, "행 수", ttk.Entry(frame, textvariable=table_rows_var))
                add_row(1, "열 수", ttk.Entry(frame, textvariable=table_cols_var))
                ttk.Label(hri_frame, text="표 안의 글자는 텍스트 개체를 배치해 편집합니다.", wraplength=480).grid(row=1, column=0, columnspan=2, sticky="w")
            else:
                add_row(0, "선 두께(mm)", ttk.Entry(frame, textvariable=stroke_width_var))
            # Alignment, text arrangement and fonts do not affect geometric objects.
            for host in (size_frame, hri_frame):
                for child in host.winfo_children():
                    if child in (align_combo, arrange_combo, font_combo):
                        child.grid_remove()
                    elif isinstance(child, ttk.Label) and str(child.cget("text")) in {"정렬", "배치", "글꼴"}:
                        child.grid_remove()

        if is_barcode_editor:
            ttk.Label(size_frame, text="전체 개체 크기에는 바코드, 필수 여백과 표시문자가 포함됩니다.",
                      style="Hint.TLabel", wraplength=620).grid(row=11, column=0, columnspan=2, sticky="w", pady=(10, 0))
        barcode_frame = ttk.Frame(size_frame, style="Surface.TFrame")
        barcode_frame.grid(row=2 if is_barcode_editor else 9, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        for column in range(4):
            barcode_frame.columnconfigure(column, weight=1)
        ttk.Label(barcode_frame, text="바코드 옵션", style="PanelTitle.TLabel").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        option_widgets: list[tk.Widget] = []

        def option_entry(row: int, column: int, label: str, variable: tk.StringVar, width: int = 7) -> ttk.Entry:
            ttk.Label(barcode_frame, text=label).grid(row=row, column=column, sticky="w", padx=(0 if column == 0 else 8, 0), pady=(4, 2))
            entry = ttk.Entry(barcode_frame, textvariable=variable, width=width)
            entry.grid(row=row + 1, column=column, sticky="ew", padx=(0 if column == 0 else 8, 0))
            option_widgets.append(entry)
            return entry

        option_entry(1, 0, "좁은 막대 폭(dot, 0=자동)", module_width_var)
        option_entry(1, 1, "굵은 비율", wide_ratio_var)
        option_entry(1, 2, "추가 여백(모듈)", quiet_zone_var)
        check_combo = ttk.Combobox(barcode_frame, textvariable=check_digit_var, values=list(BARCODE_CHECK_DIGIT_LABELS.values()), state="readonly", width=8)
        ttk.Label(barcode_frame, text="체크디지트").grid(row=1, column=3, sticky="w", padx=(8, 0), pady=(4, 2))
        check_combo.grid(row=2, column=3, sticky="ew", padx=(8, 0))
        option_widgets.append(check_combo)
        hri_check = ttk.Checkbutton(hri_frame if is_barcode_editor else barcode_frame, text="바코드 값 표시" if is_barcode_editor else "데이터 표시 (HRI)", variable=human_readable_var)
        hri_check.grid(row=1 if is_barcode_editor else 3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        option_widgets.append(hri_check)
        option_entry(4, 0, "셀 크기(dot, 0=자동)", cell_size_var)
        qr_ecc_combo = ttk.Combobox(barcode_frame, textvariable=qr_ecc_var, values=["L", "M", "Q", "H"], state="readonly", width=7)
        ttk.Label(barcode_frame, text="QR 오류 복원 수준").grid(row=4, column=1, sticky="w", padx=(8, 0), pady=(4, 2))
        qr_ecc_combo.grid(row=5, column=1, sticky="ew", padx=(8, 0))
        option_widgets.append(qr_ecc_combo)
        option_entry(4, 2, "PDF 행", pdf417_rows_var)
        option_entry(4, 3, "PDF 열", pdf417_columns_var)
        option_entry(6, 0, "PDF 보안", pdf417_security_var)

        def set_advanced_options(options: dict[str, object]) -> None:
            nonlocal editor_advanced_options, applying
            was_applying = applying
            applying = True
            editor_advanced_options = dict(options)
            for key, variable in (("module_width",module_width_var),("cell_size",cell_size_var),
                                  ("quiet_zone",quiet_zone_var),("human_readable",human_readable_var),
                                  ("qr_ecc",qr_ecc_var),("pdf417_rows",pdf417_rows_var),
                                  ("pdf417_columns",pdf417_columns_var),("pdf417_security",pdf417_security_var)):
                variable.set(options.get(key,BARCODE_OPTION_DEFAULTS[key]))
            check_digit_var.set(BARCODE_CHECK_DIGIT_LABELS.get(str(options.get("check_digit","auto")),"자동"))
            applying = was_applying
            if not was_applying:
                apply_live()

        def open_advanced_options() -> None:
            value = _designer_code_value(element, self.preview_row)
            dpi = load_config(self.config_path).label.dpi
            width, height = _rotation_source_size(mm_to_dots(float(element.get("width", 1)), dpi), mm_to_dots(float(element.get("height", 1)), dpi), _element_rotation(element))
            def preview(options):
                candidate = dict(element, barcode_options=options, _render_dpi=dpi)
                return _render_engine_barcode_box(_barcode_key_from_label(code_var.get()), value, width, height, candidate)
            edit_barcode_options(editor,_barcode_key_from_label(code_var.get()),_barcode_options(element),set_advanced_options,
                                 preview_value=value, preview_renderer=preview, dpi=dpi)

        def set_gs1_items(items: list[dict[str, str]], hri: str) -> None:
            element["gs1_elements"] = items
            text_editor.delete("1.0","end"); text_editor.insert("1.0",hri)
            text_editor.edit_modified(False); text_var.set(hri); field_var.set("")
            apply_live()

        def open_gs1_items() -> None:
            edit_gs1_data(editor,element.get("gs1_elements",[]),self.preview_row,editor_headers,set_gs1_items,
                          value=text_var.get())

        advanced_button = ttk.Button(barcode_frame,text="바코드 세부 옵션",command=open_advanced_options)
        advanced_button.grid(row=8,column=0,columnspan=4,sticky="ew",pady=(10,0))
        data_actions = ttk.Frame(frame, style="Surface.TFrame")
        data_actions.grid(row=1 if is_barcode_editor else 6,column=0,columnspan=2,sticky="ew",pady=(8,0))
        data_actions.columnconfigure(0,weight=1)
        data_actions.columnconfigure(1,weight=1)
        gs1_button = ttk.Button(data_actions, text="GS1 데이터로 설정…", command=lambda:open_advanced_editor("gs1"))
        gs1_button.grid(row=0,column=0,sticky="ew")
        data_option_button = ttk.Menubutton(data_actions, text="기타 데이터 옵션…")
        data_option_menu = tk.Menu(data_option_button, tearoff=False)
        data_option_menu.add_command(label="의료기기 UDI 구성", command=lambda: open_advanced_editor("udi"))
        data_option_button.configure(menu=data_option_menu)
        data_option_button.grid(row=0,column=1,sticky="ew",padx=(8,0))

        layout_frame = ttk.LabelFrame(size_frame, text="2D 크기·문자 배치", padding=10)
        layout_frame.grid(row=1 if is_barcode_editor else 10, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        layout_frame.columnconfigure(1, weight=1)
        layout_frame.columnconfigure(3, weight=1)
        hri_layout = ttk.Frame(hri_frame if is_barcode_editor else layout_frame, style="Surface.TFrame")
        hri_layout.grid(row=2, column=0, columnspan=2, sticky="ew", pady=8)
        hri_layout.columnconfigure(1,weight=1)
        def layout_control(row, column, label, variable, choices=None, parent=None):
            host = parent or layout_frame
            ttk.Label(host, text=label).grid(row=row, column=column, sticky="w", padx=(0, 8), pady=5)
            widget = (ttk.Combobox(host, textvariable=variable, values=choices, state="readonly", width=16)
                       if choices else ttk.Entry(host, textvariable=variable, width=10))
            widget.grid(row=row, column=column+1, sticky="ew", padx=(0, 12), pady=5)
            return widget
        layout_control(0, 0, "크기 방식", layout_mode_var, list(layout_modes))
        layout_control(0, 0, "문자 위치", hri_position_var, ["오른쪽", "아래"], hri_layout)
        symbol_w_entry = layout_control(1, 0, "바코드 가로(mm)", symbol_w_var)
        symbol_h_entry = layout_control(1, 2, "바코드 세로(mm)", symbol_h_var)
        layout_control(1, 0, "문자 간격(mm)", hri_gap_var, parent=hri_layout)
        layout_control(2, 0, "문자 크기", hri_font_mode_var, ["자동 맞춤", "지정 크기"], hri_layout)
        ttk.Label(layout_frame, text="바코드 목표 크기는 필수 여백을 포함하며 문자는 제외합니다.\n크기 조절 시 전체 영역은 코드와 표시문자에 맞춰 계산합니다.",
                  wraplength=550).grid(row=3, column=0, columnspan=4, sticky="w", pady=6)
        ttk.Label(layout_frame, textvariable=actual_size_var, wraplength=550).grid(row=4, column=0, columnspan=4, sticky="w", pady=6)

        def refresh_editor_preview() -> None:
            if not is_barcode_editor:
                return
            try:
                validate_source_symbol()
                controller = controllers.get(source_kind_var.get())
                if controller is not None:
                    controller.set_symbol(_barcode_type(element))
                if controller is not None and not (controller.preview() if hasattr(controller, "preview") else controller.validate(True)):
                    raise ValueError(controller.status_var.get())
                value = _designer_code_value(element, self.preview_row)
                actual_value_var.set(f"현재 읽힌 값: {value}" if value else "현재 읽힌 값이 없습니다.")
                if not value or "{{" in value:
                    raise ValueError("미리보기 행에 바코드 값이 없습니다.")
                dpi = self._validation_dpi()
                bitmap = self._render_element_bitmap(dict(element, _preview_only=True, _render_dpi=dpi), self.preview_row,
                    mm_to_dots(float(element.get("width", 1)), dpi),
                    mm_to_dots(float(element.get("height", 1)), dpi), transparent=False)
                sw, sh = bitmap.info.get("actual_symbol_mm", (float(element.get("width", 1)), float(element.get("height", 1))))
                encoded = build_gs1(parse_gs1(value)).payload if _barcode_type(element) in GS1_TYPES else value
                preview_panel.set_result(bitmap, value=encoded, hri=str(bitmap.info.get("hri_value", value)),
                    metrics=f"{dpi} dpi · 전체 {float(element['width']):.2f} × {float(element['height']):.2f} mm\n바코드 {sw:.2f} × {sh:.2f} mm",
                    warning=str(bitmap.info.get("layout_error", "")))
                editor._barcode_preview_image = preview_panel.photo
            except (ValueError, KeyError, TypeError, OSError) as exc:
                editor._barcode_preview_image = None
                actual_value_var.set("현재 읽힌 값: 입력 확인 필요")
                preview_panel.set_error(str(exc))

        def refresh_actual_size():
            if not _barcode_first(element):
                actual_size_var.set("기존 도안 배치 유지 · 크기 방식을 선택하면 새 배치로 전환됩니다.")
                return
            try:
                dpi = self._validation_dpi()
                bitmap = self._render_element_bitmap(dict(element, _render_dpi=dpi), self.preview_row,
                    mm_to_dots(float(element["width"]), dpi), mm_to_dots(float(element["height"]), dpi), transparent=False)
                sw, sh = bitmap.info["actual_symbol_mm"]
                actual_size_var.set(f"실제 바코드 {sw:.3f} × {sh:.3f} mm · 모듈 {bitmap.info['module_dots']} dot · {dpi} dpi\n"
                    "정수 도트로 출력하므로 목표 mm보다 작을 수 있습니다.")
            except (ValueError, KeyError) as exc:
                actual_size_var.set(f"출력 전 조정 필요: {exc}")
        ttk.Button(layout_frame, text="실제 크기 확인", command=refresh_actual_size).grid(row=5, column=0, columnspan=4, sticky="w", pady=4)

        def fit_draft_to_label() -> None:
            try:
                candidate = self._barcode_fit_candidate(element)
            except ValueError as exc:
                messagebox.showerror("현재 라벨에 맞추기", str(exc), parent=editor)
                return
            layout = candidate["barcode_layout"]
            if not messagebox.askyesno("라벨 맞춤 미리보기",
                    f"현재 라벨: {self.template['label']['width_mm']} × {self.template['label']['height_mm']} mm\n"
                    f"전체 크기: {element['width']:.2f} × {element['height']:.2f} → "
                    f"{candidate['width']:.2f} × {candidate['height']:.2f} mm\n"
                    f"표시문자 위치: {'아래' if layout['hri_position'] == 'below' else '오른쪽'}\n"
                    "원문은 유지하며 편집 초안만 조정합니다. 확인 또는 적용 전까지 원본은 바뀌지 않습니다.", parent=editor):
                return
            nonlocal applying
            was_applying = applying
            applying = True
            element.clear()
            element.update(candidate)
            layout = element.get("barcode_layout", initial_layout)
            symbol_w_var.set(str(layout["symbol_width_mm"]))
            symbol_h_var.set(str(layout["symbol_height_mm"]))
            hri_position_var.set("아래" if layout["hri_position"] == "below" else "오른쪽")
            for variable, key in ((x_var, "x"), (y_var, "y"), (w_var, "width"), (h_var, "height")):
                variable.set(str(element[key]))
            applying = was_applying
            apply_live()
            actual_size_var.set(f"전체 크기 {element['width']:.3f} × {element['height']:.3f} mm · 라벨에 맞춤")

        ttk.Button(layout_frame, text="현재 라벨에 맞추기", command=fit_draft_to_label).grid(
            row=6, column=0, columnspan=4, sticky="w", pady=(4, 0))

        row_fields = {(1,0):"module_width",(1,1):"wide_ratio",(1,2):"quiet_zone",(1,3):"check_digit",
                      (3,0):"human_readable",(4,0):"cell_size",(4,1):"qr_ecc",
                      (4,2):"pdf417_rows",(4,3):"pdf417_columns",(6,0):"pdf417_security"}
        basic_option_fields = {}
        for widget in barcode_frame.winfo_children():
            if isinstance(widget, (ttk.Button, ttk.Menubutton)):
                continue
            info=widget.grid_info()
            cell=(int(info.get("row",0)),int(info.get("column",0)))
            field=row_fields.get(cell) or row_fields.get((cell[0]-1,cell[1]))
            if field:
                basic_option_fields[widget]=field

        def sync_data_field_state() -> None:
            element_type = _element_type_from_label(type_var.get(), str(element.get("type", "text")))
            serial_active = bool(getattr(editor, "_serial_editor", None) and editor._serial_editor.mode.get() != "off")
            visible = (bool(editor_headers) and not serial_active and element_type in DB_MAPPABLE_ELEMENT_TYPES
                       and (not is_barcode_editor or (source_kind_var.get() == "general" and general_mode_var.get() == "db")))
            if visible:
                editor_field_label.grid()
                editor_field_combo.grid()
                editor_field_combo.configure(state="readonly")
                return
            editor_field_label.grid_remove()
            editor_field_combo.grid_remove()

        def apply_editor_data_field(*_args: object) -> None:
            element_type = _element_type_from_label(type_var.get(), str(element.get("type", "text")))
            if element_type not in DB_MAPPABLE_ELEMENT_TYPES or (is_barcode_editor and source_kind_var.get() != "general"):
                return
            field = editor_option_to_key.get(editor_field_option_var.get(), "")
            element.pop("gs1_elements",None)
            element.pop("udi_data",None)
            element.pop("udi_profile",None)
            element.pop("barcode_purpose",None)
            previous_field = field_var.get()
            previous_token = "{{" + previous_field + "}}" if previous_field else ""
            if field:
                token = "{{" + field + "}}"
                field_var.set(field)
                text_editor.delete("1.0", "end")
                text_editor.insert("1.0", token)
                text_editor.edit_modified(False)
                text_var.set(token)
                return
            if previous_token and text_var.get() == previous_token:
                fallback = BARCODE_FALLBACK_VALUE if element_type in {"barcode", "qr"} else "새 텍스트"
                value = str(self.preview_row.get(previous_field, "")) or fallback
                text_editor.delete("1.0", "end")
                text_editor.insert("1.0", value)
                text_editor.edit_modified(False)
                text_var.set(value)
            field_var.set("")

        def open_serial_settings() -> None:
            if has_serial_editor:
                show_editor_page("serial")

        serial_button.configure(command=open_serial_settings)

        def sync_code_state() -> None:
            nonlocal last_editor_code_type, editor_advanced_options, applying
            element_type = _element_type_from_label(type_var.get(), str(element.get("type", "text")))
            if element_type == "qr":
                code_var.set(BARCODE_TYPES["qr"])
                code_combo.configure(state="disabled")
            elif element_type == "barcode":
                code_combo.configure(state="readonly")
            else:
                code_combo.configure(state="disabled")
            active = element_type in {"barcode", "qr"}
            specs = option_definitions("qr" if element_type == "qr" else _barcode_key_from_label(code_var.get())) if active else {}
            allowed = set(specs)
            current_type = "qr" if element_type == "qr" else _barcode_key_from_label(code_var.get())
            if active and current_type != last_editor_code_type:
                type_option_cache[last_editor_code_type] = dict(_barcode_options(element))
                previous = type_option_cache.get(current_type,{})
                candidate = {key:previous.get(key,spec["default"]) for key,spec in specs.items()}
                was_linear = last_editor_code_type not in BARCODE_2D_TYPES
                last_editor_code_type = current_type
                was_applying = applying
                applying = True
                if current_type in BARCODE_2D_TYPES and was_linear:
                    layout_mode_var.set("바코드 크기 우선")
                set_advanced_options(candidate)
                applying = was_applying
            if "check_digit" in specs:
                check_combo.configure(values=[BARCODE_CHECK_DIGIT_LABELS.get(str(x),str(x)) for x in specs["check_digit"]["choices"]])
            if "qr_ecc" in specs:
                qr_ecc_combo.configure(values=specs["qr_ecc"]["choices"])
            for widget, field in basic_option_fields.items():
                visible = field in allowed and not (field == "cell_size" and layout_mode_var.get() == "바코드 크기 우선")
                widget.grid() if visible else widget.grid_remove()
            barcode_frame.grid() if active else barcode_frame.grid_remove()
            advanced_button.grid() if active else advanced_button.grid_remove()
            advanced_button.configure(state="normal" if active else "disabled")
            current_kind = _barcode_key_from_label(code_var.get())
            data_actions.grid() if active else data_actions.grid_remove()
            hri_layout.grid() if active and current_type in BARCODE_2D_TYPES else hri_layout.grid_remove()
            layout_frame.grid() if active and current_type in BARCODE_2D_TYPES else layout_frame.grid_remove()
            symbol_w_entry.configure(state="normal" if layout_mode_var.get() == "바코드 크기 우선" else "disabled")
            symbol_h_entry.configure(state="normal" if layout_mode_var.get() == "바코드 크기 우선" else "disabled")
            for widget in numeric.winfo_children():
                info = widget.grid_info()
                row = int(info.get("row", -1))
                column = int(info.get("column", -1))
                if isinstance(widget, ttk.Entry) and row == 1 and column in (2, 3):
                    widget.configure(state="readonly" if active and current_type in BARCODE_2D_TYPES and layout_mode_var.get() != "기존 배치" else "normal")
                if active and row in (2, 3, 4):
                    widget.grid_remove()


        def sync_stroke_state() -> None:
            element_type = _element_type_from_label(type_var.get(), str(element.get("type", "text")))
            state = "normal" if element_type in STROKE_ELEMENT_TYPES else "disabled"
            stroke_width_label.configure(state=state)
            stroke_width_entry.configure(state=state)
            if state == "normal" and not stroke_width_var.get().strip():
                stroke_width_var.set(f"{DEFAULT_STROKE_WIDTH_MM:g}")

        def apply_live(*_args: object) -> None:
            nonlocal applying
            if applying:
                return
            current_code = "qr" if type_var.get() == ELEMENT_TYPES["qr"] else _barcode_key_from_label(code_var.get())
            if current_code in BARCODE_2D_TYPES and _args and str(_args[0]) in (str(symbol_w_var), str(symbol_h_var)):
                try:
                    source = encode_barcode_image(current_code, _designer_code_value(element, self.preview_row),
                                                  dict(_barcode_options(element), cell_size=1))
                    edited_width = str(_args[0]) == str(symbol_w_var)
                    value = float(symbol_w_var.get() if edited_width else symbol_h_var.get())
                    if math.isfinite(value) and value > 0:
                        applying = True
                        if edited_width:
                            symbol_h_var.set(f"{value * source.height / source.width:.6f}")
                        else:
                            symbol_w_var.set(f"{value * source.width / source.height:.6f}")
                except ValueError as exc:
                    actual_size_var.set(f"크기 또는 데이터 확인: {exc}")
                finally:
                    applying = False
            candidate_layout = None
            if current_code in BARCODE_2D_TYPES and layout_mode_var.get() != "기존 배치":
                try:
                    candidate_layout = _normalize_barcode_layout({"version": 2,
                        "size_mode": layout_modes[layout_mode_var.get()],
                        "symbol_width_mm": symbol_w_var.get(), "symbol_height_mm": symbol_h_var.get(),
                        "hri_position": "right" if hri_position_var.get() == "오른쪽" else "below",
                        "hri_gap_mm": hri_gap_var.get(),
                        "hri_font_mode": "auto" if hri_font_mode_var.get() == "자동 맞춤" else "fixed"})
                except ValueError as exc:
                    actual_size_var.set(str(exc))
                    return
                if candidate_layout["size_mode"] == "module":
                    try:
                        module_value = float(cell_size_var.get())
                    except ValueError:
                        actual_size_var.set("모듈 크기는 1 이상의 정수 도트로 입력하세요.")
                        return
                    if not math.isfinite(module_value) or module_value < 0 or not module_value.is_integer():
                        actual_size_var.set("모듈 크기는 1 이상의 정수 도트로 입력하세요.")
                        return
            applying = True
            try:
                reverse_align = {label: key for key, label in ALIGNMENTS.items()}
                reverse_arrange = {label: key for key, label in ARRANGE_MODES.items()}
                element_type = _element_type_from_label(type_var.get(), str(element.get("type", "text")))
                element["type"] = element_type
                serial_widget = getattr(editor, "_serial_editor", None)
                serial_enabled = bool(serial_widget and serial_widget.mode.get() != "off")
                serial_general = not is_barcode_editor or source_kind_var.get() == "general"
                element["text"] = ("{{" + field_var.get() + "}}") if serial_enabled and serial_general and field_var.get() else text_var.get()
                element["field"] = field_var.get()
                element["align"] = reverse_align.get(align_var.get(), str(element.get("align", "left")))
                element["arrange"] = reverse_arrange.get(arrange_var.get(), str(element.get("arrange", "normal")))
                element["rotation"] = ELEMENT_ROTATION_VALUES.get(rotation_var.get(), 0)
                if element_type in {"barcode", "qr"}:
                    element["barcode_type"] = "qr" if element_type == "qr" else _barcode_key_from_label(code_var.get())
                    element["barcode_options"] = _normalize_barcode_options(
                        {
                            **editor_advanced_options,
                            "module_width": module_width_var.get(),
                            "wide_ratio": wide_ratio_var.get(),
                            "quiet_zone": quiet_zone_var.get(),
                            "human_readable": human_readable_var.get(),
                            "check_digit": BARCODE_CHECK_DIGIT_VALUES.get(check_digit_var.get(), "auto"),
                            "cell_size": cell_size_var.get(),
                            "qr_ecc": qr_ecc_var.get(),
                            "pdf417_rows": pdf417_rows_var.get(),
                            "pdf417_columns": pdf417_columns_var.get(),
                            "pdf417_security": pdf417_security_var.get(),
                        }
                    )
                    active_specs = option_definitions(str(element["barcode_type"]))
                    element["barcode_options"] = {key: value for key, value in element["barcode_options"].items() if key in active_specs}
                    if candidate_layout is not None:
                        element["barcode_layout"] = candidate_layout
                        if candidate_layout["size_mode"] == "module":
                            element["barcode_options"]["cell_size"] = int(module_value)
                        if candidate_layout["size_mode"] == "module" and int(element["barcode_options"].get("cell_size", 0)) < 1:
                            element["barcode_options"]["cell_size"] = 1
                            cell_size_var.set("1")
                    else:
                        element.pop("barcode_layout", None)
                else:
                    element.pop("barcode_type", None)
                    element.pop("barcode_options", None)
                    element.pop("barcode_layout", None)
                element["x"] = _float_value(x_var.get(), float(element.get("x", 0)))
                element["y"] = _float_value(y_var.get(), float(element.get("y", 0)))
                element["width"] = max(1.0, _float_value(w_var.get(), float(element.get("width", 1))))
                element["height"] = max(0.5, _float_value(h_var.get(), float(element.get("height", 1))))
                element["font_size"] = _font_points(font_var.get(), str(element.get("type")), float(element.get("font_size", 10)))
                element["font_name"] = font_name_var.get() or DEFAULT_FONT_NAME
                element["reverse"] = bool(reverse_var.get())
                if element_type in TEXT_ELEMENT_TYPES:
                    element["required"] = bool(required_var.get())
                else:
                    element.pop("required", None)
                if element_type == "table":
                    _apply_table_shape(
                        element,
                        max(1, min(20, int(_float_value(table_rows_var.get(), 3)))),
                        max(1, min(20, int(_float_value(table_cols_var.get(), 3)))),
                    )
                else:
                    element.pop("table_rows", None)
                    element.pop("table_cols", None)
                    element.pop("table_row_positions", None)
                    element.pop("table_col_positions", None)
                if element_type in STROKE_ELEMENT_TYPES:
                    element["stroke_width"] = _normalize_stroke_width(stroke_width_var.get())
                else:
                    element.pop("stroke_width", None)
                if _barcode_first(element):
                    try:
                        self._reflow_barcode_element(element)
                        w_var.set(f"{element['width']:.3f}")
                        h_var.set(f"{element['height']:.3f}")
                        symbol_w_var.set(f"{element['barcode_layout']['symbol_width_mm']:.6f}")
                        symbol_h_var.set(f"{element['barcode_layout']['symbol_height_mm']:.6f}")
                    except ValueError as exc:
                        actual_size_var.set(f"데이터 확인 필요: {exc}")
                self.selected_id = str(element["id"])
                self.redraw()
                if is_barcode_editor:
                    editor.after_idle(refresh_editor_preview)
                    self.status_var.set("바코드 편집 초안을 미리보기에 반영했습니다. 확인 또는 적용 전까지 저장값은 그대로입니다.")
                else:
                    self._save_recovery()
                    self.status_var.set("편집 내용을 미리보기에 반영했습니다.")
            finally:
                applying = False
            refresh_actual_size()

        def on_type_change(*_args: object) -> None:
            sync_code_state()
            sync_data_field_state()
            sync_stroke_state()
            apply_live()

        for variable in (
            text_var,
            field_var,
            align_var,
            arrange_var,
            rotation_var,
            code_var,
            x_var,
            y_var,
            w_var,
            h_var,
            font_var,
            font_name_var,
            reverse_var,
            table_rows_var,
            table_cols_var,
            stroke_width_var,
            module_width_var,
            wide_ratio_var,
            quiet_zone_var,
            human_readable_var,
            check_digit_var,
            cell_size_var,
            qr_ecc_var,
            pdf417_rows_var,
            pdf417_columns_var,
            pdf417_security_var,
            layout_mode_var, symbol_w_var, symbol_h_var, hri_position_var, hri_gap_var, hri_font_mode_var,
        ):
            variable.trace_add("write", apply_live)
        type_var.trace_add("write", on_type_change)
        code_var.trace_add("write", lambda *_args:sync_code_state())
        layout_mode_var.trace_add("write", lambda *_args:sync_code_state())

        def on_text_modified(_event: tk.Event) -> None:
            if not text_editor.edit_modified():
                return
            text_editor.edit_modified(False)
            if has_serial_editor and getattr(editor, "_serial_editor", None) and editor._serial_editor.mode.get() != "off":
                return
            if is_barcode_editor and source_kind_var.get() != "general":
                return
            value = text_editor.get("1.0", "end-1c")
            if text_var.get() != value:
                element.pop("gs1_elements",None)
                element.pop("udi_data",None)
                element.pop("udi_profile",None)
                element.pop("barcode_purpose",None)
                text_var.set(value)

        text_editor.bind("<<Modified>>", on_text_modified)
        editor_field_combo.bind("<<ComboboxSelected>>", apply_editor_data_field)
        controllers = {}
        source_kind = "udi" if element.get("udi_profile") or element.get("udi_data") else (
            "gs1" if element.get("gs1_elements") or element.get("barcode_purpose") in {"GS1", "물류 SSCC"} else "general")
        source_kind_var = tk.StringVar(value=source_kind)
        source_status_var = tk.StringVar(value={"general":"현재 원본: 고정값 또는 DB 열", "gs1":"현재 원본: GS1 응용식별자(AI)", "udi":"현재 원본: 의료기기 UDI"}[source_kind])
        purpose_frame = ttk.Frame(frame, style="Surface.TFrame")
        purpose_frame.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(12, 4))
        purpose_frame.columnconfigure(1, weight=1)
        ttk.Label(purpose_frame, textvariable=source_status_var, style="Hint.TLabel").grid(row=0, column=0, sticky="w")
        builder_host = ttk.Frame(advanced_tab if is_barcode_editor else frame, style="Surface.TFrame", padding=8)
        builder_host.columnconfigure(0, weight=1)
        builder_host.rowconfigure(0, weight=1)
        if is_barcode_editor:
            advanced_tab.rowconfigure(0, weight=0)
            advanced_tab.rowconfigure(1, weight=1)
            builder_host.grid(row=1, column=0, sticky="nsew")
        option_host = ttk.Frame(advanced_tab if is_barcode_editor else frame, style="Surface.TFrame")
        if is_barcode_editor:
            option_host.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 0))
            option_host.columnconfigure(1, weight=1)
        source_keys = ("text", "field", "gs1_elements", "udi_data", "udi_profile", "barcode_purpose", "barcode_type", "type")
        source_drafts = {source_kind: {key: copy.deepcopy(element[key]) for key in source_keys if key in element}}
        general_fixed_text = text_var.get() if not field_var.get() else ""
        general_db_field = field_var.get() if selected_serial is None else ""
        editor._barcode_controllers = controllers

        serial_state = {"kind": None, "name": None, "existing": None, "draft_rules": copy.deepcopy(value_rules_before),
                        "fallback_field": "", "fallback_value": "", "changing": False}

        def _serial_binding(kind):
            if kind == "gs1" or (kind == "udi" and str(element.get("udi_profile", "GS1")) == "GS1"):
                record = next((item for item in element.get("gs1_elements", []) if str(item.get("ai")) == "21"), None)
                return None if record is None else (str(record.get("source_field", "")), str(record.get("value", "")))
            if kind == "udi":
                data = element.get("udi_data", {})
                if not isinstance(data, dict) or data.get("input_mode") != "structured":
                    return None
                descriptor = data.get("fields", {}).get("serial")
                return None if not isinstance(descriptor, dict) else (str(descriptor.get("source_field", "")), str(descriptor.get("value", "")))
            return field_var.get(), text_var.get()

        def _serial_referenced_elsewhere(name):
            token = "{{" + name + "}}"
            def contains(value):
                if isinstance(value, str):
                    return value == name or token in value
                if isinstance(value, dict):
                    return any(contains(v) for v in value.values())
                if isinstance(value, (list, tuple)):
                    return any(contains(v) for v in value)
                return False
            others = [item for item in self.elements if str(item.get("id", "")) != str(target_element.get("id", ""))]
            dependent = [rule for rule in value_rules_before if rule.get("name") != name]
            return contains(others) or contains(dependent)

        def _set_serial_binding(kind, name, display_value):
            nonlocal applying
            prior = applying
            applying = True
            try:
                if kind == "general":
                    field_var.set(name)
                    if name:
                        general_mode_var.set("fixed")
                    text_editor.configure(state="normal")
                    text_editor.delete("1.0", "end")
                    text_editor.insert("1.0", display_value)
                    text_editor.edit_modified(False)
                    text_var.set(display_value)
                    if name:
                        text_editor.configure(state="disabled")
                elif kind == "gs1" or (kind == "udi" and str(element.get("udi_profile", "GS1")) == "GS1"):
                    record = next((item for item in element.get("gs1_elements", []) if str(item.get("ai")) == "21"), None)
                    if record is None:
                        raise ValueError("먼저 GS1 데이터 설정에서 AI 21 일련번호를 추가하세요.")
                    record["source_field"] = name
                    record["value"] = "" if name else display_value
                else:
                    descriptor = element.get("udi_data", {}).get("fields", {}).get("serial")
                    if not isinstance(descriptor, dict):
                        raise ValueError("UDI 구성에서 일련번호 항목을 먼저 추가하세요.")
                    descriptor["source_field"] = name
                    descriptor["value"] = "" if name else display_value
            finally:
                applying = prior

        def _serial_changed():
            if serial_state["changing"]:
                return
            widget = getattr(editor, "_serial_editor", None)
            if widget is None:
                return
            draft = widget.draft()
            if widget.status.get():
                return
            kind, name, existing = serial_state["kind"], serial_state["name"], serial_state["existing"]
            rules = copy.deepcopy(value_rules_before)
            if draft is None:
                if existing is not None:
                    rules = [r for r in rules if r.get("name") != name or _serial_referenced_elsewhere(name)]
                    fallback_field = str(existing.get("target_field", ""))
                else:
                    fallback_field = serial_state["fallback_field"]
                fallback_value = serial_state["fallback_value"]
                _set_serial_binding(kind, fallback_field, fallback_value)
                if kind == "general" and fallback_field:
                    general_mode_var.set("db")
                serial_state["draft_rules"] = rules
            else:
                replaced = False
                for i, rule in enumerate(rules):
                    if rule.get("name") == name:
                        rules[i] = draft
                        replaced = True
                        break
                if not replaced:
                    rules.append(draft)
                try:
                    from .value_rules import compile_generated_labels, validate_value_rules
                    rules = validate_value_rules(rules, tuple(getattr(self, "data_source_headers", ())))
                    row = dict(editor_original_row)
                    labels = compile_generated_labels([row], [1], rules)
                    if labels:
                        row.update(labels[0].row)
                    value = str(row.get(name, widget.start.get()))
                except (ValueError, KeyError) as exc:
                    widget.status.set(f"입력 확인: {exc}")
                    return
                editor_row.clear()
                editor_row.update(row)
                _set_serial_binding(kind, name, value)
                serial_state["draft_rules"] = rules
                if is_barcode_editor and kind in {"gs1", "udi"} and kind in controllers:
                    # Rebuild later from the changed element, so a stale builder cannot
                    # overwrite the AI/UDI serial binding on confirmation.
                    controllers.pop(kind).destroy()
                    controllers.pop("active", None)
                    controllers.pop("active_kind", None)
            sync_data_field_state()
            apply_live()
            if is_barcode_editor:
                editor.after_idle(refresh_editor_preview)

        def _serial_context_refresh():
            nonlocal editor_headers
            kind = source_kind_var.get() if is_barcode_editor else "general"
            if serial_state["kind"] == kind and hasattr(editor, "_serial_editor"):
                return
            for child in serial_tab.winfo_children():
                child.destroy()
            binding = _serial_binding(kind)
            serial_state["kind"] = kind
            if binding is None:
                if hasattr(editor, "_serial_editor"):
                    del editor._serial_editor
                ttk.Label(serial_tab, text="GS1 / UDI 데이터 설정에서 일련번호 항목을 먼저 추가하세요.",
                          style="Hint.TLabel", wraplength=460).grid(row=0, column=0, sticky="nw", padx=18, pady=18)
                return
            source_field, source_value = binding
            existing = next((rule for rule in value_rules_before if rule.get("name") == source_field and rule.get("kind") == "serial"), None)
            name = str(existing["name"]) if existing else f"일련번호_{uuid4().hex[:8]}"
            fallback = str(editor_original_row.get(source_field, "")) if source_field else source_value
            if existing:
                fallback = str(editor_original_row.get(name, "")) or str(existing.get("start", "1"))
            serial_state.update(name=name, existing=existing, fallback_field=source_field,
                                fallback_value=fallback, draft_rules=copy.deepcopy(value_rules_before))
            from .serial_editor import SerialEditor
            widget = SerialEditor(serial_tab, name=name, existing=existing, initial_value=fallback,
                                  sample_row=editor_original_row, headers=tuple(getattr(self, "data_source_headers", ())))
            widget.grid(row=0, column=0, sticky="nsew")
            editor._serial_editor = widget
            widget._on_change = _serial_changed
            if name not in editor_headers:
                editor_headers += (name,)
            if existing:
                _serial_changed()

        if has_serial_editor:
            editor._serial_context_refresh = _serial_context_refresh
            _serial_context_refresh()

        editor._barcode_source_kind_var = source_kind_var

        def validate_source_symbol() -> None:
            kind = source_kind_var.get()
            code = _barcode_type(element)
            if kind == "gs1" and code not in GS1_TYPES:
                raise ValueError("GS1 데이터에는 GS1 바코드 종류를 선택하세요. 일반 코드는 일반 데이터 원본으로 전환한 뒤 사용하세요.")
            if kind == "udi" and code not in GS1_TYPES and not code.startswith("hibc"):
                raise ValueError("UDI 데이터에는 GS1 또는 HIBC 바코드를 선택하세요.")

        def sync_source_controls() -> None:
            kind = source_kind_var.get()
            labels = {"general":"현재 원본: 고정값 또는 DB 열", "gs1":"현재 원본: GS1 응용식별자(AI)", "udi":"현재 원본: 의료기기 UDI"}
            source_status_var.set(labels.get(kind, labels["general"]))
            if kind == "general":
                serial_action.grid()
                serial_on = bool(getattr(editor, "_serial_editor", None) and editor._serial_editor.mode.get() != "off")
                text_editor.configure(state="disabled" if serial_on else "normal")
                sync_data_field_state()
                general_source_button.grid_remove()
                gs1_button.configure(text="GS1 데이터로 설정…")
            else:
                serial_action.grid_remove()
                text_editor.configure(state="disabled")
                editor_field_label.grid_remove()
                editor_field_combo.grid_remove()
                general_source_button.grid()
                gs1_button.configure(text="GS1 데이터 수정…" if kind == "gs1" else "GS1 데이터로 설정…")

        def change_general_input() -> None:
            nonlocal general_fixed_text, general_db_field
            if source_kind_var.get() != "general":
                if not switch_to_general_source(confirmed=True):
                    return
            widget = getattr(editor, "_serial_editor", None)
            if widget is not None and widget.mode.get() != "off":
                widget.mode.set("off")
            if general_mode_var.get() == "fixed":
                general_db_field = field_var.get() or general_db_field
                field_var.set("")
                text_var.set(general_fixed_text)
            else:
                general_fixed_text = text_var.get()
                field_var.set(general_db_field)
                text_var.set("{{" + general_db_field + "}}" if general_db_field else "")
            text_editor.configure(state="normal")
            text_editor.delete("1.0", "end")
            text_editor.insert("1.0", text_var.get())
            text_editor.edit_modified(False)
            sync_data_field_state()
            apply_live()

        def switch_source(kind: str) -> bool:
            nonlocal applying
            current = source_kind_var.get()
            if current == kind:
                return True
            serial_widget = getattr(editor, "_serial_editor", None)
            if serial_state["kind"] == current and serial_widget is not None and serial_widget.mode.get() != "off":
                messagebox.showwarning("일련화 확인", "데이터 원본을 바꾸려면 현재 일련화를 먼저 사용 안 함으로 변경하세요.", parent=editor)
                return False
            source_drafts[current] = {key: copy.deepcopy(element[key]) for key in source_keys if key in element}
            if kind not in source_drafts:
                code = _barcode_key_from_label(code_var.get())
                source_drafts[kind] = {"type": "barcode", "field": "", "text": "",
                    "barcode_type": "code128" if kind == "general" else
                        "gs1_datamatrix" if code in BARCODE_2D_TYPES else "gs1_128"}
            was_applying = applying
            applying = True
            for key in source_keys:
                element.pop(key, None)
            element.update(copy.deepcopy(source_drafts[kind]))
            source_kind_var.set(kind)
            type_var.set(ELEMENT_TYPES[element.get("type", "barcode")])
            code_var.set(BARCODE_TYPES[element.get("barcode_type", "code128")])
            field_var.set(element.get("field", ""))
            editor_field_option_var.set(editor_key_to_option.get(field_var.get(), "연결 안 함"))
            text_var.set(element.get("text", ""))
            text_editor.configure(state="normal")
            text_editor.delete("1.0", "end")
            text_editor.insert("1.0", text_var.get())
            text_editor.edit_modified(False)
            applying = was_applying
            sync_code_state()
            sync_source_controls()
            return True

        def switch_to_general_source(*, confirmed: bool = False) -> bool:
            if not switch_source("general"):
                return False
            general_mode_var.set("db" if field_var.get() else "fixed")
            sync_source_controls()
            apply_live()
            show_editor_page("data")
            return True

        general_source_button = ttk.Button(purpose_frame, text="일반 데이터 원본으로 전환",
                                           command=switch_to_general_source)
        general_source_button.grid(row=0, column=1, sticky="e", padx=(12, 0))
        general_source_button.grid_remove()

        def change_symbol(kind):
            if kind not in GS1_TYPES and not kind.startswith("hibc"):
                element.pop("gs1_elements", None)
                element.pop("udi_data", None)
            type_var.set(ELEMENT_TYPES["barcode"])
            code_var.set(BARCODE_TYPES[kind])
            active = controllers.get("active")
            if active is not None and hasattr(active, "set_symbol"):
                active.set_symbol(kind)

        def set_gs1_items(items: list[dict[str, str]], hri: str) -> None:
            nonlocal applying
            if source_kind_var.get() != "gs1" or (element.get("gs1_elements") == items and text_var.get() == hri):
                return
            was_applying = applying
            applying = True
            element["gs1_elements"] = copy.deepcopy(items)
            element["barcode_purpose"] = "GS1"
            source_kind_var.set("gs1")
            text_editor.configure(state="normal")
            text_editor.delete("1.0", "end")
            text_editor.insert("1.0", hri)
            text_editor.edit_modified(False)
            text_var.set(hri)
            field_var.set("")
            applying = was_applying
            sync_source_controls()
            apply_live()

        def set_udi_patch(patch):
            nonlocal applying
            if source_kind_var.get() != "udi" or all(element.get(key) == value for key, value in patch.items()):
                return
            was_applying = applying
            applying = True
            if patch.get("barcode_type"):
                change_symbol(str(patch["barcode_type"]))
            element.update(copy.deepcopy(patch))
            element["barcode_purpose"] = "의료기기 UDI"
            source_kind_var.set("udi")
            if "barcode_options" in patch:
                set_advanced_options(dict(patch["barcode_options"]))
            text_editor.configure(state="normal")
            text_editor.delete("1.0", "end")
            text_editor.insert("1.0", str(patch["text"]))
            text_editor.edit_modified(False)
            text_var.set(str(patch["text"]))
            field_var.set("")
            applying = was_applying
            sync_source_controls()
            apply_live()

        def open_advanced_editor(kind: str):
            if not switch_source(kind):
                return None
            current_kind = _barcode_key_from_label(code_var.get())
            if kind not in controllers:
                if kind == "udi":
                    controller = build_udi_editor(builder_host, element, self.preview_row, editor_headers,
                                                  set_udi_patch, change_symbol, show_apply_button=False)
                else:
                    controller = build_gs1_editor(builder_host, element.get("gs1_elements", []), self.preview_row,
                        editor_headers, set_gs1_items, value=text_var.get(), code_type=current_kind,
                        on_symbol_change=change_symbol, show_apply_button=False,
                        example_profile="sscc" if element.get("barcode_purpose") == "물류 SSCC" else None)
                controller.grid(row=0, column=0, sticky="nsew")
                controllers[kind] = controller
            for existing in (controllers.get("gs1"), controllers.get("udi")):
                if isinstance(existing, tk.Widget):
                    existing.grid_remove()
            controllers[kind].grid()
            controllers["active"] = controllers[kind]
            controllers["active_kind"] = kind
            def preview_changed(_event=None):
                editor.after_idle(refresh_editor_preview)
            controllers[kind].bind("<<BarcodeDraftChanged>>", preview_changed)
            bind_escape_tree(controllers[kind])
            for child in option_host.winfo_children():
                child.destroy()
            title = "GS1 데이터 설정" if kind == "gs1" else "의료기기 UDI"
            ttk.Label(option_host, text=f"{title} · 편집 초안", style="HeaderTitle.TLabel").grid(row=0, column=0, sticky="w")
            ttk.Button(option_host, text="데이터 원본으로 돌아가기", command=lambda: show_editor_page("data")).grid(row=0, column=1, sticky="e")
            bind_escape_tree(option_host)
            if navigation.exists("advanced"):
                navigation.item("advanced", text=title)
            else:
                navigation.insert("", "end", iid="advanced", text=title)
            show_editor_page("advanced")
            editor._barcode_controllers = controllers
            return controllers[kind]

        def open_gs1_items() -> None:
            open_advanced_editor("gs1")

        if is_barcode_editor:
            editor._barcode_open_advanced = open_advanced_editor
            editor._barcode_code_var = code_var
            editor._barcode_code_combo = code_combo
            editor._barcode_text_editor = text_editor
            editor._barcode_draft = element
            editor._barcode_option_menu = data_option_menu
            editor._barcode_source_status_var = source_status_var
            editor._barcode_editor_status_var = tk.StringVar(value="편집 초안 · 적용 전")
            preview_status.configure(textvariable=editor._barcode_editor_status_var)
            def change_preview_row(index):
                raw_row = dict(self.db_rows[index])
                editor_row.clear()
                editor_row.update(preview_generated_row(serial_state["draft_rules"], raw_row))
                refresh_editor_preview()
                refresh_actual_size()
                self.redraw()
            preview_panel.on_row_change = change_preview_row
            preview_panel.set_rows(len(self.db_rows))
            navigation.selection_set("data")
            show_editor_page("data")
            sync_source_controls()
        sync_code_state()
        sync_data_field_state()
        sync_stroke_state()
        refresh_actual_size()
        if is_barcode_editor:
            editor.after_idle(refresh_editor_preview)
        self._history_suspended += 1

        def record_editor_close(event: tk.Event) -> None:
            if event.widget is editor:
                self._history_suspended -= 1
                self._record_history()

        editor.bind("<Destroy>", record_editor_close, add="+")

        buttons = ttk.Frame(editor, style="Surface.TFrame", padding=(18, 10, 18, 14))
        buttons.grid(row=2, column=0,
                     columnspan=2 if is_barcode_editor else 1, sticky="ew")
        buttons.columnconfigure(0, weight=1)
        def sync_pending_text() -> None:
            if is_barcode_editor and source_kind_var.get() == "general" and not (getattr(editor, "_serial_editor", None) and editor._serial_editor.mode.get() != "off"):
                value = text_editor.get("1.0", "end-1c")
                if text_var.get() != value:
                    element.pop("gs1_elements", None)
                    element.pop("udi_data", None)
                    element.pop("udi_profile", None)
                    element.pop("barcode_purpose", None)
                    text_var.set(value)

        def validate_pending_values() -> None:
            for label, variable, minimum in (("왼쪽 위치", x_var, None), ("위쪽 위치", y_var, None),
                                             ("전체 가로", w_var, 0.0), ("전체 세로", h_var, 0.0),
                                             ("글자 크기", font_var, 0.0)):
                try:
                    value = float(variable.get().strip())
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"{label} 값을 숫자로 입력하세요.") from exc
                if not math.isfinite(value) or (minimum is not None and value <= minimum):
                    raise ValueError(f"{label} 값이 올바르지 않습니다.")
            if _element_type_from_label(type_var.get(), str(element.get("type", "text"))) in {"barcode", "qr"}:
                _normalize_barcode_options({
                    **editor_advanced_options, "module_width":module_width_var.get(),
                    "wide_ratio":wide_ratio_var.get(), "quiet_zone":quiet_zone_var.get(),
                    "human_readable":human_readable_var.get(),
                    "check_digit":BARCODE_CHECK_DIGIT_VALUES.get(check_digit_var.get(), "auto"),
                    "cell_size":cell_size_var.get(), "qr_ecc":qr_ecc_var.get(),
                    "pdf417_rows":pdf417_rows_var.get(), "pdf417_columns":pdf417_columns_var.get(),
                    "pdf417_security":pdf417_security_var.get(),
                })
                code = "qr" if type_var.get() == ELEMENT_TYPES["qr"] else _barcode_key_from_label(code_var.get())
                if code in BARCODE_2D_TYPES and layout_mode_var.get() != "기존 배치":
                    _normalize_barcode_layout({"version":2, "size_mode":layout_modes[layout_mode_var.get()],
                        "symbol_width_mm":symbol_w_var.get(), "symbol_height_mm":symbol_h_var.get(),
                        "hri_position":"right" if hri_position_var.get() == "오른쪽" else "below",
                        "hri_gap_mm":hri_gap_var.get(),
                        "hri_font_mode":"auto" if hri_font_mode_var.get() == "자동 맞춤" else "fixed"})

        def commit_serial_draft() -> None:
            if not has_serial_editor:
                return
            widget = getattr(editor, "_serial_editor", None)
            if widget is not None and widget.status.get():
                raise ValueError(widget.status.get())
            self.template["value_rules"] = copy.deepcopy(serial_state["draft_rules"])
            if self.template["value_rules"] and not self.template.get("value_profile_id"):
                self.template["value_profile_id"] = uuid4().hex
            value_rules_changed[0] = self.template["value_rules"] != value_rules_before

        def commit_barcode_draft() -> bool:
            if not is_barcode_editor:
                try:
                    commit_serial_draft()
                except ValueError as exc:
                    messagebox.showwarning("일련화 확인", str(exc), parent=editor)
                    return False
                return True
            sync_pending_text()
            try:
                validate_pending_values()
                validate_source_symbol()
                active_kind = source_kind_var.get()
                controller = controllers.get(active_kind)
                if active_kind in {"gs1", "udi"} and controller is not None:
                    controller.set_symbol(_barcode_type(element))
                    if not controller.validate(True):
                        show_editor_page("advanced")
                        editor._barcode_editor_status_var.set("추가 데이터 입력을 확인하세요.")
                        return False
                apply_live()
                if _barcode_first(element):
                    self._reflow_barcode_element(element)
                value = _designer_code_value(element, self.preview_row)
                if not value or "{{" in value:
                    raise ValueError("바코드 값을 입력하거나 DB 열과 미리보기 행을 확인하세요.")
                dpi = self._validation_dpi()
                self._render_element_bitmap(dict(element, _render_dpi=dpi), self.preview_row,
                    mm_to_dots(float(element["width"]), dpi),
                    mm_to_dots(float(element["height"]), dpi), transparent=False)
                commit_serial_draft()
            except (ValueError, KeyError, TypeError, OSError) as exc:
                editor._barcode_editor_status_var.set(f"입력 확인: {exc}")
                return False

            committed = copy.deepcopy(element)
            suspension = self._history_suspended
            if suspension:
                self._history_suspended -= 1
            try:
                target_element.clear()
                target_element.update(committed)
                element.clear()
                element.update(copy.deepcopy(committed))
                self.selected_id = str(target_element["id"])
                self.redraw()
            finally:
                if suspension:
                    self._history_suspended = suspension
            self._barcode_last_applied = copy.deepcopy(target_element)
            editor._barcode_last_applied = copy.deepcopy(target_element)
            self.load_selected_properties()
            editor._barcode_editor_status_var.set("적용됨 · 전체 DB 행 검증은 메인 화면에서 실행하세요.")
            editor.after_idle(refresh_editor_preview)
            return True

        def close_editor() -> None:
            if is_barcode_editor and self.__dict__.get("_editor_preview_element") is element:
                self.__dict__.pop("_editor_preview_element", None)
                self.__dict__.pop("_editor_preview_target_id", None)
            if self.preview_row is editor_row:
                self.preview_row = editor_original_row
                self.redraw()
            if editor.grab_current() is editor:
                editor.grab_release()
            self.load_selected_properties()
            editor.destroy()

        def cancel_editor() -> None:
            if value_rules_changed[0]:
                self.template["value_rules"] = copy.deepcopy(value_rules_before)
                self.template["value_profile_id"] = value_profile_before
                self.refresh_sample_options()
            if not is_barcode_editor:
                target_element.clear()
                target_element.update(copy.deepcopy(editor_before))
                self.redraw()
                self._save_recovery()
            close_editor()

        def confirm_editor() -> None:
            if commit_barcode_draft():
                close_editor()

        def bind_escape_tree(widget: tk.Misc) -> None:
            widget.bind("<Escape>", lambda _event: (cancel_editor(), "break")[1], add="+")
            for child in widget.winfo_children():
                bind_escape_tree(child)

        ttk.Button(buttons, text="확인", command=confirm_editor, style="DialogPrimary.TButton").grid(row=0, column=1, sticky="e", padx=(0, 8))
        ttk.Button(buttons, text="취소", command=cancel_editor, style="Dialog.TButton").grid(row=0, column=2, sticky="e")
        bind_escape_tree(editor)
        editor.protocol("WM_DELETE_WINDOW", cancel_editor)
        editor.grab_set()
        text_editor.focus_set()
        if initial_page == "serial" and has_serial_editor:
            show_editor_page("serial")
        elif initial_page == "size":
            show_editor_page("size")

    def find_element_at(self, x: float, y: float) -> dict[str, object] | None:
        hits: list[dict[str, object]] = []
        for element in reversed(self._drawing_elements()):
            x1, y1, x2, y2 = self.element_bbox(element)
            if x1 <= x <= x2 and y1 <= y <= y2:
                hits.append(element)
        if not hits:
            return None
        for mode_group in ({"normal", "front"}, {"through"}, {"behind"}):
            for element in hits:
                if str(element.get("arrange", "normal")) in mode_group:
                    return element
        return hits[0]

    def selected_element(self) -> dict[str, object] | None:
        if self.selected_id is None:
            return None
        for element in self.elements:
            if str(element.get("id")) == self.selected_id:
                return element
        return None

    def _selected_ids(self) -> set[str]:
        selected_id = self.__dict__.get("selected_id")
        if selected_id is None:
            return set()
        ids = set(self.__dict__.get("selected_ids", set()))
        return ids if selected_id in ids else {str(selected_id)}

    def _selected_elements(self) -> list[dict[str, object]]:
        ids = self._selected_ids()
        return [element for element in self.elements if str(element.get("id")) in ids]

    def _canvas_point(self, event: tk.Event) -> tuple[float, float]:
        canvas = self.__dict__.get("canvas")
        if canvas is not None and callable(getattr(canvas, "canvasx", None)):
            return float(canvas.canvasx(event.x)), float(canvas.canvasy(event.y))
        return float(event.x), float(event.y)

    def _drag_coordinate(self, value: float) -> float:
        snap = any(
            bool(var.get()) for var in (self.__dict__.get("snap_to_grid_var"), self.__dict__.get("snap_to_ruler_var"))
            if var is not None
        )
        return round(max(0.0, value), 0 if snap else 1)

    def load_selected_properties(self) -> None:
        element = self.selected_element()
        if self.__dict__.get("_style_toggles"):
            editable = self._editable_text()
            for key, button in self._style_toggles.items():
                active = sum(bool(item.get(key)) for item in editable)
                button.state(["!disabled" if editable else "disabled",
                              "selected" if active and active == len(editable) else "!selected",
                              "alternate" if 0 < active < len(editable) else "!alternate"])
        for button in self.__dict__.get("_align_buttons", ()):
            usable = element and not element.get("locked") and element.get("type") in TEXT_ELEMENT_TYPES | {"barcode", "qr"}
            button.state(["!disabled"] if usable else ["disabled"])
        hint = self.__dict__.get("selection_hint_var")
        if hint is not None:
            name = (BARCODE_TYPES.get(_barcode_type(element), "바코드") if element and _is_code_element(element)
                    else ELEMENT_TYPES.get(str(element.get("type")), "개체") if element else "개체")
            hint.set(f"{name} 선택 · 더블클릭하여 편집" if element else "개체를 선택하세요 · 더블클릭하여 편집")
        if element is None:
            self.clear_property_panel()
            return
        self.type_var.set(ELEMENT_TYPES.get(str(element.get("type")), "텍스트"))
        self.barcode_type_var.set(BARCODE_TYPES.get(_barcode_type(element), "종류 확인 필요") if _is_code_element(element) else "")
        self.text_var.set(str(element.get("text", "")))
        self.field_var.set(str(element.get("field", "")))
        self.align_var.set(ALIGNMENTS.get(str(element.get("align", "left")), "왼쪽"))
        self.arrange_var.set(ARRANGE_MODES.get(str(element.get("arrange", "normal")), "일반"))
        self.rotation_var.set(ELEMENT_ROTATION_LABELS[_element_rotation(element)])
        self.x_var.set(str(element.get("x", 0)))
        self.y_var.set(str(element.get("y", 0)))
        self.w_var.set(str(element.get("width", 1)))
        self.h_var.set(str(element.get("height", 1)))
        self.font_var.set(str(element.get("font_size", 10)))
        self.font_name_var.set(str(element.get("font_name") or DEFAULT_FONT_NAME))
        self.reverse_var.set(bool(element.get("reverse", False)))
        rows, cols = _table_shape(element)
        self.table_rows_var.set(str(rows))
        self.table_cols_var.set(str(cols))
        if str(element.get("type")) in STROKE_ELEMENT_TYPES:
            self.stroke_width_var.set(f"{_stroke_width_mm(element):g}")
        else:
            self.stroke_width_var.set("")
        self._refresh_field_options()
        self._sync_property_widget_states()

    def clear_property_panel(self) -> None:
        for variable in (
            self.type_var,
            self.barcode_type_var,
            self.text_var,
            self.field_var,
            self.x_var,
            self.y_var,
            self.w_var,
            self.h_var,
            self.arrange_var,
            self.rotation_var,
            self.table_rows_var,
            self.table_cols_var,
            self.stroke_width_var,
        ):
            variable.set("")
        self.font_var.set("12")
        self.font_name_var.set(DEFAULT_FONT_NAME)
        self.align_var.set(ALIGNMENTS["left"])
        self.field_option_var.set("연결 안 함")
        self.reverse_var.set(False)
        self._sync_property_widget_states()

    def _sync_property_widget_states(self) -> None:
        element = self.selected_element()
        element_type = str(element.get("type", "")) if element is not None else ""
        has_selection = element is not None
        state_map = {
            "always": has_selection,
            "barcode": has_selection and element_type in {"barcode", "qr"},
            "text": has_selection and (element_type in TEXT_ELEMENT_TYPES or element_type in {"barcode", "qr"}),
            "table": has_selection and element_type == "table",
            "stroke": has_selection and element_type in STROKE_ELEMENT_TYPES,
        }
        for group, widgets in self.property_widgets.items():
            enabled = state_map.get(group, has_selection)
            for widget in widgets:
                self._set_property_widget_enabled(widget, enabled)
        self._update_field_control_visibility()

    def _set_property_widget_enabled(self, widget: tk.Widget, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        try:
            if isinstance(widget, ttk.Combobox):
                widget.configure(state="readonly" if enabled else "disabled")
            else:
                widget.configure(state=state)
        except tk.TclError:
            pass

    def apply_properties(self) -> None:
        element = self.selected_element()
        if element is None:
            messagebox.showwarning("속성 적용", "선택된 요소가 없습니다.")
            return
        if element.get("locked"):
            messagebox.showwarning("속성 적용", "잠긴 개체입니다. 잠금을 해제한 뒤 편집하세요.")
            return
        if element.get("barcode_type") == "unconfirmed":
            self.open_element_editor(element)
            return
        reverse_align = {label: key for key, label in ALIGNMENTS.items()}
        reverse_arrange = {label: key for key, label in ARRANGE_MODES.items()}
        element_type = _element_type_from_label(self.type_var.get(), str(element.get("type", "text")))
        element["type"] = element_type
        element["text"] = self.text_var.get()
        element["field"] = self.field_option_to_key.get(self.field_option_var.get(), self.field_var.get())
        self.field_var.set(str(element["field"]))
        element["align"] = reverse_align.get(self.align_var.get(), str(element.get("align", "left")))
        element["arrange"] = reverse_arrange.get(self.arrange_var.get(), str(element.get("arrange", "normal")))
        element["rotation"] = ELEMENT_ROTATION_VALUES.get(self.rotation_var.get(), _element_rotation(element))
        if element_type in {"barcode", "qr"}:
            element["barcode_type"] = "qr" if element_type == "qr" else _barcode_key_from_label(self.barcode_type_var.get())
        else:
            element.pop("barcode_type", None)
        element["x"] = _float_value(self.x_var.get(), float(element.get("x", 0)))
        element["y"] = _float_value(self.y_var.get(), float(element.get("y", 0)))
        element["width"] = max(1.0, _float_value(self.w_var.get(), float(element.get("width", 1))))
        element["height"] = max(0.5, _float_value(self.h_var.get(), float(element.get("height", 1))))
        element["font_size"] = _font_points(self.font_var.get(), str(element.get("type")), float(element.get("font_size", 10)))
        element["font_name"] = self.font_name_var.get() or DEFAULT_FONT_NAME
        element["reverse"] = bool(self.reverse_var.get())
        if element_type == "table":
            _apply_table_shape(
                element,
                max(1, min(20, int(_float_value(self.table_rows_var.get(), 3)))),
                max(1, min(20, int(_float_value(self.table_cols_var.get(), 3)))),
            )
        else:
            element.pop("table_rows", None)
            element.pop("table_cols", None)
            element.pop("table_row_positions", None)
            element.pop("table_col_positions", None)
        if element_type in STROKE_ELEMENT_TYPES:
            element["stroke_width"] = _normalize_stroke_width(
                self.stroke_width_var.get(),
                _stroke_width_mm(element),
            )
        else:
            element.pop("stroke_width", None)
        self.redraw()
        self.status_var.set("속성을 적용했습니다.")

    def delete_selected(self) -> None:
        selected = self._selected_ids()
        if not selected:
            return
        unlocked = {str(element["id"]) for element in self._selected_elements() if not element.get("locked")}
        if not unlocked:
            self.status_var.set("잠긴 개체는 삭제할 수 없습니다. 잠금을 먼저 해제하세요.")
            return
        self.elements = [element for element in self.elements if str(element.get("id")) not in unlocked]
        self.selected_id = None
        self.selected_ids = set()
        self.clear_property_panel()
        self.redraw()

    def duplicate_selected(self) -> None:
        selected = self._selected_elements()
        if not selected:
            return
        label = self.template["label"]
        try:
            copies = clone_objects(selected, float(label["width_mm"]), float(label["height_mm"]))
        except ValueError as exc:
            self.status_var.set(str(exc))
            return
        self.elements.extend(copies)
        self.selected_ids = {str(element["id"]) for element in copies}
        self.selected_id = str(copies[-1]["id"])
        self.load_selected_properties()
        self.redraw()
        self.status_var.set(f"개체 {len(copies)}개를 복제했습니다.")

    def group_selected(self) -> None:
        selected = self._selected_elements()
        if len(selected) < 2:
            self.status_var.set("그룹으로 묶을 개체를 Ctrl+클릭으로 2개 이상 선택하세요.")
            return
        group_id = uuid4().hex
        for element in selected:
            element["group_id"] = group_id
        self.redraw()
        self.status_var.set(f"개체 {len(selected)}개를 그룹으로 묶었습니다.")

    def ungroup_selected(self) -> None:
        selected = self._selected_elements()
        for element in selected:
            element.pop("group_id", None)
        if selected:
            self.redraw()
            self.status_var.set("선택한 개체의 그룹을 해제했습니다.")

    @staticmethod
    def _can_toggle_output(element: dict) -> bool:
        return (not element.get("locked") and element.get("template_role") != DESIGN_REFERENCE_ROLE
                and element.get("type") in TEXT_ELEMENT_TYPES | {"barcode", "qr"})

    def toggle_selected_output(self) -> None:
        """Re-enable only an entirely excluded selection, never a background guide."""
        items = [e for e in self._selected_elements() if self._can_toggle_output(e)]
        if not items:
            self.status_var.set("잠기지 않은 문자나 바코드를 선택하세요.")
            return
        enable = all(e.get("printable") is False for e in items)
        self._record_history()
        for element in items:
            if enable:
                element.pop("printable", None)
            else:
                element["printable"] = False
            if element.get("review_source"):
                element["review_confirmed"] = False
        self.redraw()
        self._record_history()
        self.status_var.set(f"문자·바코드 {len(items)}개 " + ("인쇄 대상에 포함" if enable else "인쇄 제외"))

    def toggle_lock_selected(self) -> None:
        selected = self._selected_elements()
        if not selected:
            return
        lock = any(not element.get("locked") for element in selected)
        for element in selected:
            element["locked"] = lock
        self.redraw()
        self.status_var.set(f"개체 {len(selected)}개를 {'잠갔습니다' if lock else '잠금 해제했습니다'}.")

    def _nudge_key(self, dx: float, dy: float) -> str:
        self.nudge_selected(dx, dy)
        return "break"

    def nudge_selected(self, dx: float, dy: float) -> None:
        label = self.template["label"]
        label_width = float(label["width_mm"])  # type: ignore[index]
        label_height = float(label["height_mm"])  # type: ignore[index]
        moved = 0
        for element in self._selected_elements():
            if element.get("locked"):
                continue
            max_x = max(0.0, label_width - float(element.get("width", 1)))
            max_y = max(0.0, label_height - float(element.get("height", 1)))
            element["x"] = round(max(0.0, min(max_x, float(element.get("x", 0)) + dx)), 1)
            element["y"] = round(max(0.0, min(max_y, float(element.get("y", 0)) + dy)), 1)
            moved += 1
        if moved:
            self.load_selected_properties()
            self.redraw()

    def align_selected_left(self) -> None:
        selected = [element for element in self._selected_elements() if not element.get("locked")]
        if len(selected) < 2:
            return
        left = min(float(element.get("x", 0)) for element in selected)
        for element in selected:
            element["x"] = left
        self.load_selected_properties()
        self.redraw()

    def _align_selected_edge(self, axis: str, *, maximum: bool) -> None:
        selected = [element for element in self._selected_elements() if not element.get("locked")]
        if len(selected) < 2:
            self.status_var.set("맞춤은 개체 2개 이상을 선택하세요.")
            return
        dimension = "width" if axis == "x" else "height"
        if maximum:
            edge = max(float(element.get(axis, 0)) + float(element.get(dimension, 1)) for element in selected)
            for element in selected:
                element[axis] = round(edge - float(element.get(dimension, 1)), 1)
        else:
            edge = min(float(element.get(axis, 0)) for element in selected)
            for element in selected:
                element[axis] = round(edge, 1)
        self.load_selected_properties()
        self.redraw()

    def align_selected_right(self) -> None:
        self._align_selected_edge("x", maximum=True)

    def align_selected_top(self) -> None:
        self._align_selected_edge("y", maximum=False)

    def align_selected_bottom(self) -> None:
        self._align_selected_edge("y", maximum=True)

    def match_selected_size(self) -> None:
        selected = [element for element in self._selected_elements() if not element.get("locked")]
        if len(selected) < 2:
            self.status_var.set("같은 크기는 개체 2개 이상을 선택하세요. 잠긴 개체는 바꾸지 않습니다.")
            return
        reference = self.selected_element()
        if reference not in selected:
            reference = selected[0]
        width = float(reference.get("width", 1))
        height = float(reference.get("height", 1))
        for element in selected:
            element["width"] = width
            element["height"] = height
        self.load_selected_properties()
        self.redraw()
        self.status_var.set(f"개체 {len(selected)}개의 크기를 {width:g} × {height:g} mm로 맞췄습니다.")

    def rotate_selected(self, delta: int) -> None:
        selected = [element for element in self._selected_elements() if not element.get("locked")]
        if not selected:
            self.status_var.set("회전할 개체를 선택하세요. 잠긴 개체는 회전하지 않습니다.")
            return
        for element in selected:
            element["rotation"] = (_element_rotation(element) + delta) % 360
        self.load_selected_properties()
        self.redraw()
        self.status_var.set(f"개체 {len(selected)}개를 {abs(delta)}도 회전했습니다.")

    def distribute_selected_horizontally(self) -> None:
        selected = sorted(
            (element for element in self._selected_elements() if not element.get("locked")),
            key=lambda element: float(element.get("x", 0)),
        )
        if len(selected) < 3:
            self.status_var.set("가로 간격 맞춤은 개체 3개 이상을 선택하세요.")
            return
        left_edge = float(selected[0].get("x", 0)) + float(selected[0].get("width", 1))
        right_edge = float(selected[-1].get("x", 0))
        interior_width = sum(float(element.get("width", 1)) for element in selected[1:-1])
        gap = (right_edge - left_edge - interior_width) / (len(selected) - 1)
        if gap < 0:
            self.status_var.set("개체가 겹쳐 간격을 맞출 수 없습니다. 먼저 라벨 안에 개체를 배치하세요.")
            return
        cursor = left_edge + gap
        for element in selected[1:-1]:
            element["x"] = round(cursor, 1)
            cursor += float(element.get("width", 1)) + gap
        self.load_selected_properties()
        self.redraw()

    def reorder_selected(self, direction: int) -> None:
        element = self.selected_element()
        if element is None:
            return
        index = self.elements.index(element)
        new_index = max(0, min(len(self.elements) - 1, index + direction))
        self.elements.pop(index)
        self.elements.insert(new_index, element)
        self.redraw()

    def reorder_selected_to(self, front: bool) -> None:
        element = self.selected_element()
        if element is None:
            return
        self.elements.remove(element)
        if front:
            self.elements.append(element)
        else:
            self.elements.insert(0, element)
        self.redraw()

    def center_selected(self) -> None:
        self._center_selected_axis("x")

    def center_selected_vertically(self) -> None:
        self._center_selected_axis("y")

    def _center_selected_axis(self, axis: str) -> None:
        selected = [element for element in self._selected_elements() if not element.get("locked")]
        if not selected:
            self.status_var.set("정렬할 개체를 선택하세요. 잠긴 개체는 이동하지 않습니다.")
            return
        label = self.template["label"]  # type: ignore[index]
        dimension = "width" if axis == "x" else "height"
        label_size = float(label[dimension + "_mm"])  # type: ignore[index]
        start = min(float(element.get(axis, 0)) for element in selected)
        end = max(float(element.get(axis, 0)) + float(element.get(dimension, 1)) for element in selected)
        if end - start > label_size:
            self.status_var.set("선택한 개체가 라벨보다 큽니다. 크기를 줄인 뒤 정렬하세요.")
            return
        delta = (label_size - (end - start)) / 2 - start
        for element in selected:
            element[axis] = round(float(element.get(axis, 0)) + delta, 1)
        self.load_selected_properties()
        self.redraw()
        self.status_var.set(f"선택한 개체 {len(selected)}개를 {'좌우' if axis == 'x' else '상하'} 가운데로 정렬했습니다.")

    def update_label_size(self) -> None:
        try:
            width = _normalize_label_mm(self.width_var.get(), DEFAULT_LABEL_WIDTH_MM)
            height = _normalize_label_mm(self.height_var.get(), DEFAULT_LABEL_HEIGHT_MM)
            updated = dict(self.template["label"], width_mm=width, height_mm=height)
            _label_columns(updated)
        except ValueError as exc:
            messagebox.showerror("라벨 크기", str(exc))
            return
        self.template["label"] = updated
        self.redraw()
        self.status_var.set(f"라벨 크기를 {width:g}x{height:g}mm로 적용했습니다.")

    def reset_template(self) -> None:
        if not messagebox.askyesno("기본 템플릿", "현재 편집 내용을 기본 템플릿으로 초기화할까요?"):
            return
        self.template = default_template_from_config(self.config_path)
        self.elements = list(self.template["elements"])  # type: ignore[arg-type]
        self.selected_id = None
        self.selected_ids = set()
        self._load_values_to_controls()
        self.redraw()

    _DOCUMENT_TAB_FIELDS = (
        "_btw_suggestions",
        "template_path", "template", "elements", "_saved_payload_signature",
        "_history", "_history_index", "selected_id", "selected_ids",
        "data_source_path", "db_rows", "data_source_headers", "visible_data_indexes",
        "preview_row", "selected_data_indexes", "zoom_factor", "_untitled_recovery_id",
    )

    def _draw_document_tabs(self) -> None:
        bar = self._document_tab_bar
        for widget in bar.winfo_children():
            widget.destroy()
        for index, state in enumerate(self._document_tabs):
            tab = ttk.Frame(bar, style="DocumentTab.TFrame")
            tab.pack(side="left", padx=(0, 4))
            if index == self._active_document_tab:
                ttk.Label(tab, textvariable=self.document_state_var, style="DocumentTab.TLabel").pack(side="left", padx=5)
                ttk.Button(tab, text="×", width=2, command=self.close_document_tab).pack(side="left")
            else:
                ttk.Button(tab, text=state["title"], command=lambda i=index: self._switch_document_tab(i)).pack(side="left")
        ttk.Button(bar, text="+", width=3, command=self.new_label).pack(side="left")

    def _tab_switch_allowed(self) -> bool:
        if ("tk" in self.__dict__ and self.grab_current() not in (None, self)
                or self.__dict__.get("_active_background_job") is not None or self.drag_state):
            self.status_var.set("현재 작업을 마친 뒤 문서 탭을 전환하세요.")
            return False
        return True

    def _stash_document_tab(self) -> dict:
        if self.__dict__.get("data_source_window") is not None:
            self.close_data_source_window(apply=False)
        state = {key: self.__dict__.get(key) for key in self._DOCUMENT_TAB_FIELDS}
        state["title"] = self.document_state_var.get()
        state["search"] = self.data_search_var.get()
        state["zoom_caption"] = self.zoom_display_var.get()
        return state

    def _restore_document_tab(self, index: int) -> None:
        self._active_document_tab = index
        state = self._document_tabs[index]
        for key in self._DOCUMENT_TAB_FIELDS:
            setattr(self, key, state[key])
        self._data_context_version += 1
        self.data_search_var.set(state["search"])
        self.zoom_display_var.set(state["zoom_caption"])
        self.template_path_var.set(str(self.template_path))
        self._load_values_to_controls()
        self.refresh_sample_options()
        self.load_selected_properties()
        self.redraw()
        self._update_document_state()
        self._draw_document_tabs()

    def _switch_document_tab(self, index: int) -> None:
        if self._tab_switch_allowed():
            self._document_tabs[self._active_document_tab] = self._stash_document_tab()
            self._restore_document_tab(index)

    def _start_document_tab(self, source: Path | None = None, *, reference: Path | None = None,
                            reference_only: bool = False, draft: dict | None = None) -> None:
        if not self._tab_switch_allowed():
            return
        if source is not None:
            source = source.resolve()
            if not self._is_default_template_path() and self.template_path.resolve() == source:
                return
            for index, state in enumerate(self._document_tabs):
                if index != self._active_document_tab and state["template_path"].resolve() == source:
                    self._switch_document_tab(index)
                    return
        previous = self._active_document_tab
        self._document_tabs[previous] = self._stash_document_tab()
        self._active_document_tab = len(self._document_tabs)
        self._document_tabs.append({})
        self._untitled_recovery_id = uuid4().hex
        self._reset_document()
        if source is not None or reference is not None or draft is not None:
            try:
                if draft is not None:
                    self.template = normalize_template(draft)
                    self.elements = list(self.template["elements"])
                    self._load_values_to_controls()
                    self.load_selected_properties()
                    self._reset_history()
                    self.redraw()
                    opened = True
                else:
                    opened = (self._add_design_reference(reference) if reference is not None
                              else self.open_template_path(source))
            except Exception:
                self._document_tabs.pop()
                self._restore_document_tab(previous)
                raise
            if opened is False:
                self._document_tabs.pop()
                self._restore_document_tab(previous)
                return
        self._draw_document_tabs()
        if reference is not None:
            if not reference_only:
                self.open_ocr_tools()
        elif source is None and draft is None:
            self.open_paper_settings()

    def close_document_tab(self) -> None:
        if not self._tab_switch_allowed() or not self._confirm_save_changes("문서를 닫기 전에"):
            return
        self._clear_recovery()
        index = self._active_document_tab
        if len(self._document_tabs) == 1:
            self._reset_document()
        else:
            self._document_tabs.pop(index)
            self._restore_document_tab(min(index, len(self._document_tabs) - 1))

    def new_label(self) -> None:
        if "_document_tabs" in self.__dict__:
            self._start_document_tab()
        elif self._confirm_save_changes("새 라벨을 만들기 전에"):
            self._reset_document()

    def _reset_document(self) -> None:
        self._btw_suggestions = []
        if "_document_tabs" in self.__dict__:
            self.data_source_path = None
            self.db_rows = []
            self.data_source_headers = ()
            self.visible_data_indexes = []
            self.preview_row = _empty_row()
            self.zoom_factor = 1.0
            self.zoom_display_var.set("화면 맞춤")
            self.data_search_var.set("")
        self.template_path = self.template_dir / "default_label.json"
        self.template = default_template_from_config(self.config_path)
        self.elements = []
        self.selected_id = None
        self.selected_ids = set()
        self.selected_data_indexes = set()
        self._data_context_version = self.__dict__.get("_data_context_version", 0) + 1
        self._saved_payload_signature = self._current_payload_signature()
        self._reset_history()
        self._load_values_to_controls()
        self.load_selected_properties()
        if "_document_tabs" in self.__dict__:
            self.refresh_sample_options()
        elif "db_rows" in self.__dict__ and "data_tree" in self.__dict__:
            self.refresh_data_panel()
        self.redraw()
        self.title(self._window_title())
        self.template_path_var.set(str(self.template_path))
        self.status_var.set(
            "새 빈 라벨입니다. 출력할 상품을 다시 선택하세요."
            if self.__dict__.get("data_source_path") is not None
            else "새 빈 라벨입니다. 상품 엑셀을 연결하거나 개체를 추가하세요."
        )
        self._update_document_state()

    def start_with_example(self) -> None:
        template_path = self.base_dir / "templates" / "sample_excel_product.cllabel"
        if not template_path.is_file():
            template_path = template_path.with_suffix(".gblabel")
        db_path = self.base_dir / "barcode_db.xlsx"
        try:
            template = load_template_file(template_path)
            rows, headers = load_db_source(db_path)
        except Exception as exc:
            messagebox.showerror("예제 시작 실패", f"예제 라벨이나 상품 엑셀을 읽지 못했습니다.\n{exc}", parent=self)
            return
        if not self._confirm_save_changes("예제를 열기 전에"):
            return
        previous_path = self.template_path
        was_dirty = self._has_unsaved_changes()
        self.template_path = self.template_dir / "default_label.json"
        self.template = template
        self.elements = list(template["elements"])  # type: ignore[arg-type]
        self.selected_id = None
        self.selected_ids = set()
        self._data_context_version = self.__dict__.get("_data_context_version", 0) + 1
        self._reset_history()
        self._load_values_to_controls()
        self.data_source_path = db_path
        self._apply_loaded_db_rows(rows, headers)
        self.title(self._window_title())
        self.template_path_var.set("예제 라벨 · 저장 전")
        if was_dirty:
            self._clear_recovery(previous_path)
        self._save_recovery()
        self.status_var.set("예제 라벨과 상품 엑셀을 연결했습니다. 출력할 상품을 선택한 뒤 인쇄파일로 먼저 확인하세요.")
        self._update_document_state()
        self.open_data_source_window()

    def _offer_start_dialog(self) -> None:
        if self.__dict__.get("_active_background_job") is not None or self.grab_current() is not None:
            return
        if self.elements or self._has_unsaved_changes() or self._initial_template_error:
            return
        dialog = tk.Toplevel(self)
        dialog.title("채움랩 라벨디자이너")
        classic_dialog_window(dialog)
        set_initial_window_size(dialog, preferred_width=520, preferred_height=430, minimum_width=440, minimum_height=380)
        dialog.transient(self)
        dialog.resizable(False, False)
        dialog.columnconfigure(0, weight=1)
        banner = tk.Frame(dialog, bg="#ffffff")
        banner.grid(row=0, column=0, sticky="ew")
        tk.Label(banner, text="환영합니다!", bg="#ffffff", fg=COLORS.text_primary,
                 font=TYPOGRAPHY.body).pack(anchor="w", padx=16, pady=14)
        ttk.Separator(dialog, orient="horizontal").grid(row=1, column=0, sticky="ew")
        frame = ttk.Frame(dialog, style="Dialog.TFrame", padding=(28, 16, 28, 14))
        frame.grid(row=2, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text="무엇을 하시겠습니까?", style="Dialog.TLabel").grid(row=0, column=0, sticky="w")

        def choose(action: Callable[[], None]) -> None:
            dialog.destroy()
            action()

        choices = (
            ("새 채움랩 문서 시작(N)...", self.new_label),
            ("도안 열기 · BTW / LAFX(E)...", self.open_template),
            ("이미지에서 글자·바코드 인식 (OCR)...", self.open_ocr_tools),
        )
        dialog.bind("<Control-o>", lambda _event: choose(self.open_template) or "break")
        for index, (text, action) in enumerate(choices):
            link = tk.Button(
                frame, text=text, command=lambda action=action: choose(action),
                bg=DIALOG_BG, fg="#1a5fb4", activebackground=DIALOG_BG,
                activeforeground="#1a5fb4", font=TYPOGRAPHY.body,
                relief="flat", bd=0, highlightthickness=0, anchor="w", cursor="hand2", padx=12, pady=5,
            )
            link.grid(row=1 + index, column=0, sticky="ew", pady=6)
        ttk.Separator(frame, orient="horizontal").grid(row=len(choices) + 1, column=0, sticky="ew", pady=(10, 8))
        ttk.Button(frame, text="취소(C)", command=dialog.destroy, style="Dialog.TButton").grid(row=len(choices) + 2, column=0, sticky="e")
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()

    def open_recent_template(self) -> None:
        recent = self._recent_template_paths()
        if not recent:
            messagebox.showinfo("최근 라벨", "최근 작업한 라벨이 없습니다. 파일을 선택하세요.", parent=self)
            self.open_template()
            return
        dialog = tk.Toplevel(self)
        dialog.title("최근 라벨")
        classic_dialog_window(dialog)
        dialog.transient(self)
        set_initial_window_size(dialog, preferred_width=600, preferred_height=360, minimum_width=440, minimum_height=280)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(1, weight=1)
        ttk.Label(dialog, text="최근 라벨", style="Title.TLabel").grid(row=0, column=0, sticky="w", padx=18, pady=(16, 8))
        listbox = tk.Listbox(dialog, font=TYPOGRAPHY.body, activestyle="dotbox")
        listbox.grid(row=1, column=0, sticky="nsew", padx=18)
        for path in recent:
            listbox.insert("end", f"{path.name}  ·  {path.parent}")
        listbox.selection_set(0)

        def open_selected(_event: tk.Event | None = None) -> None:
            selection = listbox.curselection()
            if not selection:
                return
            try:
                self._start_document_tab(recent[selection[0]])
            except Exception as exc:
                if isinstance(exc, ValueError) and self._offer_btw_preview(recent[selection[0]]):
                    dialog.destroy()
                    return
                messagebox.showerror("최근 라벨 열기 실패", str(exc), parent=dialog)
                return
            dialog.destroy()

        actions = ttk.Frame(dialog, padding=(18, 10, 18, 16))
        actions.grid(row=2, column=0, sticky="ew")
        actions.columnconfigure(0, weight=1)
        ttk.Button(actions, text="다른 파일 열기", command=lambda: (dialog.destroy(), self.open_template()), style="Dialog.TButton").grid(row=0, column=0, sticky="w")
        ttk.Button(actions, text="열기", command=open_selected, style="DialogPrimary.TButton").grid(row=0, column=1, sticky="e")
        listbox.bind("<Double-Button-1>", open_selected)
        listbox.bind("<Return>", open_selected)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())

    def open_scan_auto_print(self) -> None:
        """Scan auto print (report R08): one exact DB match prints."""
        dialog = tk.Toplevel(self)
        dialog.title("스캔자동인쇄")
        classic_dialog_window(dialog)
        set_initial_window_size(dialog, preferred_width=620, preferred_height=520, minimum_width=520, minimum_height=400)
        dialog.transient(self)
        dialog.resizable(False, False)
        body = ttk.Frame(dialog, style="Dialog.TFrame", padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        headers = _db_headers_from_rows(self.db_rows) if self.db_rows else tuple(DB_HEADERS)
        field_labels = {FIELD_LABELS.get(h, h): h for h in headers}
        default_field = "barcode" if "barcode" in headers else headers[0]
        field_var = tk.StringVar(value=FIELD_LABELS.get(default_field, default_field))
        copies_var = tk.StringVar(value="1")
        scan_var = tk.StringVar()
        status_var = tk.StringVar(value="스캔 대기 중" if self.db_rows else "DB를 먼저 연결하세요.")
        armed = {"busy": False}

        db_group = ttk.Labelframe(body, text="데이터베이스", style="Dialog.TLabelframe", padding=12)
        db_group.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        db_group.columnconfigure(1, weight=1)
        use_var = tk.BooleanVar(value=bool(self.db_rows))
        ttk.Checkbutton(db_group, text="DB 필드 사용", variable=use_var, state="disabled").grid(row=0, column=0, sticky="w")
        ttk.Button(db_group, text="DB 연결...", command=self.connect_data_source_async, style="Dialog.TButton").grid(row=0, column=2, sticky="e")
        db_name = self.data_source_path.name if self.data_source_path else "-"
        ttk.Label(db_group, text=f"연결된 DB: {db_name}", style="Dialog.TLabel").grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 4))
        ttk.Label(db_group, text="테이블", style="Dialog.TLabel").grid(row=2, column=0, sticky="w")
        table_box = ttk.Combobox(db_group, values=("상품",), state="disabled", width=20)
        table_box.current(0); table_box.grid(row=2, column=1, sticky="w", padx=(8, 16))
        ttk.Label(db_group, text="필드", style="Dialog.TLabel").grid(row=2, column=2, sticky="w", padx=(0, 8))
        ttk.Combobox(db_group, textvariable=field_var, values=tuple(field_labels), state="readonly", width=18).grid(row=2, column=3, sticky="w")

        scan_group = ttk.Labelframe(body, text="스캔 데이터", style="Dialog.TLabelframe", padding=12)
        scan_group.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        scan_group.columnconfigure(1, weight=1)
        ttk.Label(scan_group, text="바코드 스캔", style="Dialog.TLabel").grid(row=0, column=0, sticky="w", pady=4)
        scan_entry = ttk.Entry(scan_group, textvariable=scan_var, width=28)
        scan_entry.grid(row=0, column=1, sticky="w", padx=16, pady=4)
        ttk.Label(scan_group, text="인쇄 매수", style="Dialog.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Spinbox(scan_group, textvariable=copies_var, from_=1, to=999, width=10).grid(row=1, column=1, sticky="w", padx=16, pady=4)

        ttk.Label(body, text="스캔 후 Enter 또는 Tab → 일치하는 레코드 자동 인쇄", style="Dialog.TLabel").grid(row=2, column=0, sticky="w")
        printer_row = ttk.Frame(body, style="Dialog.TFrame")
        printer_row.grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Label(printer_row, text="프린터:", style="Dialog.TLabel").pack(side="left")
        ttk.Label(printer_row, textvariable=self.printer_status_var, style="Dialog.TLabel").pack(side="left", padx=8)
        ttk.Label(body, textvariable=status_var, style="Dialog.TLabel").grid(row=4, column=0, sticky="w", pady=(6, 0))
        ttk.Button(body, text="닫기", command=dialog.destroy, style="Dialog.TButton").grid(row=5, column=0, sticky="e", pady=(14, 0))

        def submit(_event=None) -> str:
            value = scan_var.get().strip()
            if armed["busy"]:
                status_var.set("전송 중입니다. 완료 후 다시 스캔하세요.")
                return "break"
            if not self.db_rows:
                status_var.set("DB를 먼저 연결하세요.")
                return "break"
            if not value:
                return "break"
            field = field_labels.get(field_var.get(), field_var.get())
            matches = [i for i, row in enumerate(self.db_rows) if str(row.get(field, "")).strip() == value]
            if not matches:
                status_var.set(f"미등록 값입니다: {value} · 전송하지 않았습니다.")
                return "break"
            if len(matches) > 1:
                status_var.set(f"중복 {len(matches)}건입니다: {value} · 전송하지 않았습니다.")
                return "break"
            try:
                copies = parse_print_quantity(copies_var.get())
            except ValueError:
                status_var.set("인쇄 매수는 1 이상의 정수로 입력하세요.")
                return "break"
            index = matches[0]
            self.selected_data_indexes = {index}
            self.preview_row = self.db_rows[index]
            armed["busy"] = True
            try:
                self.run_output_test(send_to_printer=True, selected_only=True, print_quantity=copies)
            finally:
                armed["busy"] = False
            if "전송 완료" in self.status_var.get() or "추가 전송하지 않았습니다" in self.status_var.get():
                scan_var.set("")
                status_var.set("스캔 대기 중")
            else:
                status_var.set(f"전송이 완료되지 않았습니다. 입력값을 유지합니다: {value}")
            if dialog.winfo_exists():
                scan_entry.focus_set()
            return "break"

        scan_entry.bind("<Return>", submit)
        scan_entry.bind("<KP_Enter>", submit)
        scan_entry.bind("<Tab>", submit)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()
        scan_entry.focus_set()

    def open_output_workspace(self) -> None:
        if not self.elements:
            messagebox.showwarning("반복 출력 화면", "출력할 도안을 먼저 만드세요.", parent=self)
            return
        if self._is_default_template_path() or self.template_path.suffix.lower() in DIRECT_FORMATS or self._has_unsaved_changes():
            if not messagebox.askyesno("반복 출력 도안 저장", "현재 도안을 저장한 뒤 반복 출력 화면에 연결합니다. 저장하고 계속할까요?", parent=self):
                return
            if not self.save_template():
                return
        manager_exe = self.install_dir / "라벨출력관리.exe"
        if manager_exe.is_file():
            command = [str(manager_exe), "--base-dir", str(self.base_dir)]
        elif not getattr(sys, "frozen", False):
            command = [sys.executable, "-m", "barcode_label_automation.label_manager_app", "--base-dir", str(self.base_dir)]
        else:
            messagebox.showerror("반복 출력 화면", "라벨출력관리.exe를 찾을 수 없습니다. 고객 배포 폴더 전체를 확인하세요.", parent=self)
            return
        command.extend(["--template", str(self.template_path.resolve())])
        try:
            subprocess.Popen(command, cwd=str(self.base_dir))
        except OSError as exc:
            messagebox.showerror("반복 출력 화면", f"출력 화면을 열지 못했습니다.\n{exc}", parent=self)
            return
        self.status_var.set("반복 출력 화면을 열었습니다. 상품을 선택해 매수를 확인한 뒤 출력하세요.")

    def _recent_template_paths(self) -> list[Path]:
        path = self.base_dir / "out" / "designer_recent_files.json"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(payload, dict) or not isinstance(payload.get("paths"), list):
            return []
        return [candidate for raw in payload["paths"] if isinstance(raw, str)
                and (candidate := Path(raw)).is_file() and (is_label_file(candidate, include_json=True) or candidate.suffix.lower() in DIRECT_FORMATS)][:8]

    def _remember_template(self) -> None:
        if "base_dir" not in self.__dict__ or "template_path" not in self.__dict__:
            return
        if self._is_default_template_path() or self.template_path.name.startswith("sample_"):
            return
        path = self.template_path.resolve()
        recent = [other for other in self._recent_template_paths() if other.resolve() != path]
        try:
            _atomic_write_json(self.base_dir / "out" / "designer_recent_files.json", {
                "paths": [str(item) for item in [path, *recent][:8]],
            })
        except OSError:
            self.status_var.set("라벨은 저장했지만 최근 파일 목록을 갱신하지 못했습니다.")

    def _update_document_state(self) -> None:
        state_var = self.__dict__.get("document_state_var")
        if state_var is None:
            return
        name = "새 라벨" if self._is_default_template_path() else self.template_path.name
        state = "미저장 변경 있음" if self._has_unsaved_changes() else "저장됨"
        if self.template_path.suffix.lower() in DIRECT_FORMATS and not self._has_unsaved_changes():
            state = "편집용 사본"
        state_var.set(f"{name} · {state}")
        self.title(self._window_title())
        if self.__dict__.get("paper_status_var") is not None:
            self._refresh_designer_status()

    def open_template_window(self) -> None:
        if self.template_window is not None and self.template_window.winfo_exists():
            self.template_path_var.set(str(self.template_path))
            self.template_window.deiconify()
            self.template_window.lift()
            self.template_window.focus_force()
            return
        dialog = tk.Toplevel(self)
        self.template_window = dialog
        dialog.title("파일")
        set_initial_window_size(
            dialog,
            preferred_width=600,
            preferred_height=560,
            minimum_width=460,
            minimum_height=420,
        )
        classic_dialog_window(dialog)
        dialog.transient(self)
        apply_window_icon(dialog, base_dir=self.base_dir, install_dir=self.install_dir)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(0, weight=1)
        frame = ttk.Frame(dialog, style="Dialog.TFrame", padding=(16, 12, 16, 12))
        frame.grid(row=0, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="파일", style="SidePanelTitle.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        tk.Label(
            frame,
            textvariable=self.template_path_var,
            bg=DIALOG_BG,
            fg=COLORS.text_secondary,
            font=TYPOGRAPHY.caption,
            justify="left",
            anchor="w",
            wraplength=480,
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 16))

        def run_action(action: Callable[[], object]) -> None:
            action()
            self.template_path_var.set(str(self.template_path))

        actions = (
            ("저장", self.save_template, "Primary.TButton"),
            ("다른 이름으로 저장", self.save_template_as, "Secondary.TButton"),
            ("기존 파일 불러오기", self.open_template, "Secondary.TButton"),
            ("최근 라벨", self.open_recent_template, "Secondary.TButton"),
        )
        for index, (text, action, style) in enumerate(actions):
            ttk.Button(frame, text=text, command=lambda action=action: run_action(action), style=style).grid(
                row=2 + (index // 2),
                column=index % 2,
                sticky="ew",
                padx=(0 if index % 2 == 0 else 5, 0),
                pady=5,
            )
        ttk.Button(frame, text="닫기", command=self.close_template_window, style="Tool.TButton").grid(
            row=4,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(16, 0),
        )

        def close_window() -> None:
            self.template_window = None
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", close_window)
        dialog.bind("<Escape>", lambda _event: close_window())

    def close_template_window(self) -> None:
        dialog = self.template_window
        if dialog is None or not dialog.winfo_exists():
            self.template_window = None
            return
        self.template_window = None
        dialog.destroy()

    def template_payload(self) -> dict[str, object]:
        if "width_var" in self.__dict__ and "height_var" in self.__dict__:
            self.update_label_size()
        payload = {"version": 1, "label": self.template["label"], "elements": self.elements}
        for key in ("data_source", "value_rules", "value_profile_id"):
            if self.template.get(key):
                payload[key] = copy.deepcopy(self.template[key])
        return payload

    def export_project(self) -> None:
        target = filedialog.asksaveasfilename(
            parent=self,
            initialdir=self.template_dir,
            defaultextension=PROJECT_EXTENSION,
            filetypes=list(PROJECT_SAVE_FILE_TYPES),
        )
        if not target:
            return
        try:
            export_portable_project(
                self.template_payload(),
                self.base_dir,
                Path(target),
                data_source_path=self.data_source_path,
                data_source_headers=self.data_source_headers,
            )
        except (OSError, ValueError) as exc:
            messagebox.showerror("프로젝트 내보내기 실패", str(exc), parent=self)
            return
        self.status_var.set(f"이동용 프로젝트 저장 완료: {Path(target).name}")
        messagebox.showinfo(
            "PC 이동 준비 완료",
            "라벨과 이미지를 한 파일로 저장했습니다. 상품 엑셀 원본과 프린터 설정은 포함하지 않습니다. "
            "새 PC에서 엑셀·프린터를 다시 연결하고 첫 장을 확인하세요.",
            parent=self,
        )

    def import_project(self) -> None:
        source = filedialog.askopenfilename(
            parent=self,
            initialdir=self.template_dir,
            filetypes=list(PROJECT_OPEN_FILE_TYPES),
        )
        if not source or not self._tab_switch_allowed():
            return
        try:
            label_path, profile = import_portable_project(Path(source), self.base_dir)
            self._start_document_tab(label_path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("프로젝트 가져오기 실패", str(exc), parent=self)
            return
        source_name = str(profile.get("file_name", "")).strip()
        fonts = ", ".join(str(name) for name in profile.get("fonts", []))
        notice = "라벨과 이미지를 가져왔습니다. 상품 엑셀과 프린터를 다시 연결한 뒤 첫 장을 확인하세요."
        if source_name:
            notice += f"\n\n이전에 연결한 엑셀: {source_name}"
        if fonts:
            notice += f"\n사용한 글꼴: {fonts}"
        self.status_var.set("프로젝트 가져오기 완료 · 상품 엑셀 재연결 필요")
        messagebox.showinfo("프로젝트 가져오기", notice, parent=self)

    def open_artist_editor(self) -> None:
        from .label_artist_ui import ArtistEditor
        self._open_migration_editor(ArtistEditor)

    def open_bartender_editor(self) -> None:
        from .bartender_document_ui import BartenderEditor
        self._open_migration_editor(BartenderEditor)

    def _open_migration_editor(self, editor) -> None:
        if not self._tab_switch_allowed():
            return

        def open_converted(path: Path) -> None:
            try:
                self._start_document_tab(path)
            except (OSError, ValueError) as exc:
                messagebox.showerror("변환 도안 열기 실패", str(exc), parent=self)

        dialog = tk.Toplevel(self)
        dialog.transient(self)
        editor(dialog, on_import=open_converted)
        dialog.grab_set()
        self.wait_window(dialog)

    def show_bartender_migration_help(self) -> None:
        messagebox.showinfo(
            "다른 프로그램 도안 가져오기",
            "파일 → 열기(Ctrl+O)에서 .btw 또는 .lafx를 선택합니다. 지원하는 도안은 새 탭에 열립니다. "
            "개체를 두 번 클릭해 수정하고 Ctrl+S로 채움랩 사본(.cllabel)을 저장하세요.\n\n"
            "BarTender는 일부 2016 R1 문자·선·사각형과 2022 R1 이름 지정 데이터의 문자·바코드를 읽습니다. "
            "일부 9.4·10.1·11.0·2016 도안은 인쇄되지 않는 참고 그림으로 열립니다. OCR 결과와 원본을 대조하세요.\n\n"
            "Label Artist-II 2.x는 개체 구조를 검사합니다. 확인한 예시는 2.3·2.4·2.7이며, 구조가 다른 도안은 열리지 않을 수 있습니다. 연결된 BMP 로고는 같은 폴더에 두세요. "
            "종류 미확인 바코드는 두 번 클릭해 원래 규격을 지정하세요.\n\n"
            "원본 DB·수식은 자동으로 연결되지 않습니다. 용지 크기·방향과 데이터 연결을 확인한 뒤 "
            "Ctrl+P에서 값을 검토하고 한 장만 인쇄해 스캔값과 대조하세요.\n\n"
            "파일 → 가져오기 → 위치 조정용 사본은 위치만 바꾸는 시험 기능입니다. "
            "BTW의 미리보기에는 원래 위치가 남습니다. 원본 프로그램에서 사본을 확인하세요. 자세한 내용은 F1 매뉴얼 22~25쪽을 참조하세요.",
            parent=self,
        )

    def _is_default_template_path(self) -> bool:
        return self.template_path.resolve() == (self.template_dir / "default_label.json").resolve()

    def save_template(self) -> bool:
        if self._is_default_template_path() or self.template_path.suffix.lower() in DIRECT_FORMATS:
            return self.save_template_as()
        try:
            payload = self.template_payload()
            self.template_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(self.template_path, payload)
        except Exception as exc:
            messagebox.showerror("템플릿 저장 실패", str(exc))
            return False
        self._saved_payload_signature = _template_signature(payload.get("label", {}), payload.get("elements", []), payload)
        self._clear_recovery()
        self._remember_template()
        self._update_document_state()
        self.status_var.set(f"템플릿 저장 완료: {self.template_path}")
        if hasattr(self, "template_path_var"):
            self.template_path_var.set(str(self.template_path))
        return True

    def save_template_as(self) -> bool:
        self.template_dir.mkdir(parents=True, exist_ok=True)
        target = filedialog.asksaveasfilename(
            parent=self,
            initialdir=self.template_dir,
            defaultextension=LABEL_FILE_EXTENSION,
            filetypes=list(LABEL_SAVE_FILE_TYPES),
            **({"initialfile": self.template_path.stem + LABEL_FILE_EXTENSION}
               if self.template_path.suffix.lower() in DIRECT_FORMATS else {}),
        )
        if not target:
            return False
        target_path = Path(target)
        if not target_path.suffix:
            target_path = target_path.with_suffix(LABEL_FILE_EXTENSION)
        if not is_label_file(target_path, include_json=True):
            messagebox.showerror("저장 형식 확인", "도안은 .cllabel, .gblabel 또는 .json 형식으로 저장하세요.", parent=self)
            return False
        default_path = (self.template_dir / "default_label.json").resolve()
        if target_path.resolve() == default_path:
            messagebox.showerror(
                "기본 템플릿 저장 불가",
                "기본 템플릿은 빈 라벨로 유지됩니다. 다른 파일 이름으로 저장하세요.",
                parent=self,
            )
            return False

        if any(index != self._active_document_tab and tab["template_path"].resolve() == target_path.resolve()
               for index, tab in enumerate(self.__dict__.get("_document_tabs", ()))):
            messagebox.showerror("다른 이름으로 저장", "이미 다른 탭에서 연 파일입니다.", parent=self)
            return False

        previous_path = self.template_path
        self.template_path = target_path
        self.title(self._window_title())
        if hasattr(self, "template_path_var"):
            self.template_path_var.set(str(self.template_path))
        if self.save_template():
            self._clear_recovery(previous_path)
            return True

        self.template_path = previous_path
        self.title(self._window_title())
        if hasattr(self, "template_path_var"):
            self.template_path_var.set(str(self.template_path))
        return False

    def import_btw_objects(self) -> None:
        from .btw_edit_ui import import_original
        import_original(self)

    def inspect_page_barcodes(self) -> None:
        """Read preview pixels only. Do not modify approval or print state."""
        title = "바코드 자동 판독 검사"
        try:
            from .label_scan import scan_page
            image = self.render_preview_image()
            results = scan_page(image)
        except (ValueError, OSError, RuntimeError, ImportError) as exc:
            messagebox.showwarning(title, str(exc), parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title(title)
        classic_dialog_window(dialog)
        dialog.transient(self)
        set_initial_window_size(dialog, preferred_width=760, preferred_height=460, minimum_width=380, minimum_height=280)
        ttk.Label(dialog, text=f"현재 미리보기에서 {len(results)}개 판독  ·  {image.width} × {image.height} px",
                  padding=12).pack(anchor="w")
        footer = ttk.Frame(dialog, padding=12)
        footer.pack(side="bottom", fill="x")
        ttk.Button(footer, text="닫기", command=dialog.destroy).pack(side="right")
        ttk.Label(footer, text="누락 여부는 원본과 대조하세요. 실물 스캔과 인쇄 승인은 별도입니다.",
                  wraplength=440).pack(side="left", expand=True, fill="x")
        bar = ttk.Scrollbar(dialog)
        bar.pack(side="right", fill="y")
        view = tk.Text(dialog, wrap="char", padx=12, pady=8, yscrollcommand=bar.set)
        view.pack(fill="both", expand=True)
        bar.config(command=view.yview)
        if not results:
            view.insert("end", "판독된 바코드가 없습니다. 인쇄 크기와 바코드 주위 여백을 확인하세요.")
        for i, (hit, (x, y, _, _)) in enumerate(results, 1):
            view.insert("end", f"{i}. {hit.format}  {hit.symbology_identifier}  (x={x}, y={y})\n"
                               f"데이터  {bytes(hit.bytes)!r}\n\n")
        view.configure(state="disabled")
        dialog.bind("<Escape>", lambda event: dialog.destroy())

    def review_missing_barcode(self) -> None:
        missing = [el for el in self.elements if el.get("barcode_type") == "unconfirmed"]
        if not missing:
            messagebox.showinfo("바코드 확인", "종류가 미확인인 바코드가 없습니다. 인식한 값도 원본과 대조하세요.", parent=self)
            return
        current = next((i for i, el in enumerate(missing) if el["id"] == self.selected_id), -1)
        item = missing[(current + 1) % len(missing)]
        self.selected_id = item["id"]
        self.selected_ids = {self.selected_id}
        self.load_selected_properties()
        self.redraw()
        self.status_var.set(f"미확인 바코드 {len(missing)}개 · 원본과 종류 및 값을 대조하세요.")
        self.open_element_editor(item)

    def add_btw_region(self) -> None:
        from .btw_edit_ui import add_region
        add_region(self)

    def _offer_btw_preview(self, source: Path, *, initial: bool = False) -> bool:
        from .bartender_preview import has_alternate_preview
        from .btw_snapshot import reference_available, failure_details
        if source.suffix.lower() != ".btw":
            return False
        from .btw_edit import preview
        image = preview(source)
        if image is not None:
            from .btw_edit_ui import offer
            offer(self, source, image)
            return True
        if reference_available(source):
            if messagebox.askyesno(
                    "RC2.7 · 참고 그림만 열기",
                    "저장된 미리보기를 참고 그림으로 열까요?\n"
                    "그림은 인쇄되지 않습니다. 원본의 문자·바코드·DB 연결은 복원되지 않습니다.\n"
                    "저장 당시 그림과 현재 값이 다를 수 있습니다.\n\n" + failure_details(source),
                    parent=self, default="no"):
                if initial and not self.elements and not self._has_unsaved_changes():
                    self._add_design_reference(source)
                else:
                    self._start_document_tab(reference=source, reference_only=True)
            else:
                self.status_var.set("참고 그림 열기를 취소했습니다. 원본은 변경되지 않았습니다.")
            return True
        if not has_alternate_preview(source):
            return False
        accept = messagebox.askyesno(
            "RC2.7 · BarTender 미리보기로 계속",
            failure_details(source) + "\n\n 파일에 저장된 미리보기를 새 탭에서 OCR로 읽을까요?\n\n"
            "미리보기는 이전 내용일 수 있습니다. 참고 그림 자체는 인쇄하지 않습니다. "
            "용지 크기와 인식 결과를 원본과 대조하고 바코드·엑셀 연결을 확인하세요.",
            parent=self, default="no",
        )
        if accept:
            if initial and not self.elements and not self._has_unsaved_changes():
                if self._add_design_reference(source):
                    self.open_ocr_tools()
            else:
                self._start_document_tab(reference=source)
        else:
            self.status_var.set("미리보기 열기를 취소했습니다. 원본은 변경되지 않았습니다.")
        return True

    def open_template(self) -> None:
        self.template_dir.mkdir(parents=True, exist_ok=True)
        source = filedialog.askopenfilename(parent=self, initialdir=self.template_dir, filetypes=DESIGNER_OPEN_TYPES)
        if not source:
            return
        try:
            from .btw_edit_ui import auxiliary
            if auxiliary(self, Path(source)):
                return
            self._start_document_tab(Path(source))
        except Exception as exc:
            if isinstance(exc, ValueError) and self._offer_btw_preview(Path(source)):
                return
            messagebox.showerror("템플릿 불러오기 실패", str(exc))
            return

    def open_template_path(self, source: Path) -> bool:
        source_path = source.resolve()
        default_path = (self.template_dir / "default_label.json").resolve()
        if source_path == default_path:
            template, recovery_path = ensure_blank_default_template(source_path, self.config_path)
        else:
            template = _load_editor_document(source_path, config_path=self.__dict__.get("config_path"))
            recovery_path = None
        original_template = copy.deepcopy(template)
        template = self._resolve_document_media(template)
        if template is None:
            self.status_var.set("도안 열기를 취소했습니다.")
            return False
        elements = list(template["elements"])  # type: ignore[arg-type]
        previous_path = self.__dict__.get("template_path")
        was_dirty = self._has_unsaved_changes()
        self.template_path = source_path
        self.template = template
        self.elements = elements
        self._saved_payload_signature = _template_signature(original_template["label"], original_template["elements"], original_template)
        self.selected_id = None
        self.selected_ids = set()
        self.selected_data_indexes = set()
        self._data_context_version = self.__dict__.get("_data_context_version", 0) + 1
        if (source_path.parent / "project_profile.json").is_file():
            self.disconnect_data_source()
        self._reset_history()
        if original_template["label"] != template["label"]:
            original_snapshot = self._history_snapshot()
            original_snapshot["label"] = copy.deepcopy(original_template["label"])
            self._history.insert(0, original_snapshot)
            self._history_index = 1
        self._remember_template()
        self.title(self._window_title())
        if hasattr(self, "template_path_var"):
            self.template_path_var.set(str(self.template_path))
        self._load_values_to_controls()
        self.load_selected_properties()
        if "db_rows" in self.__dict__ and "data_tree" in self.__dict__:
            self.refresh_data_panel()
        self.redraw()
        if was_dirty:
            self._clear_recovery(previous_path)
        self._offer_recovery()
        status = {".btw": BTW_EDIT_NOTICE, ".lafx": ARTIST_EDIT_NOTICE}.get(
            source_path.suffix.lower(), f"라벨 파일을 불러왔습니다: {self.template_path}")
        if self.__dict__.get("data_source_path") is not None:
            status += " · 출력할 상품을 다시 선택하세요."
        self.status_var.set(status)
        self._update_document_state()
        if self.template.get("data_source"):
            self._restore_saved_data_source()
        font_names = {str(element.get("font_name") or "") for element in elements}
        if any(_is_legacy_rounded_font(name) and _font_key(name) == DEFAULT_FONT_NAME for name in font_names):
            self.status_var.set(f"{self.status_var.get()} · 기존 글꼴을 {DEFAULT_FONT_NAME}로 표시합니다. 첫 장의 줄바꿈을 확인하세요.")
        if recovery_path is not None:
            messagebox.showinfo(
                "기본 템플릿 복구",
                f"기존 기본 템플릿 디자인을 복구 파일로 보존했습니다.\n\n{recovery_path}",
                parent=self,
            )
        return True

    def show_label_preview(self, *, image: Image.Image | None = None, caption: str = "", parent: tk.Toplevel | None = None) -> None:
        try:
            if image is None:
                image = self.render_preview_image()
        except (ValueError, OSError) as exc:
            messagebox.showwarning("미리보기", str(exc), parent=self)
            return
        dialog = tk.Toplevel(parent or self)
        dialog.title("라벨 미리보기")
        classic_dialog_window(dialog)
        dialog.transient(parent or self)
        set_initial_window_size(dialog, preferred_width=720, preferred_height=600, minimum_width=360, minimum_height=280)
        footer = ttk.Frame(dialog, padding=12)
        footer.pack(side="bottom", fill="x")
        ttk.Button(footer, text="닫기", command=dialog.destroy, style="Dialog.TButton").pack(side="right")
        if caption:
            ttk.Label(footer, text=caption).pack(side="left")
        view = ttk.Label(dialog, anchor="center")
        view.pack(fill="both", expand=True, padx=12, pady=12)
        def refresh(event=None):
            width, height = max(1, view.winfo_width()-8), max(1, view.winfo_height()-8)
            scaled = image.copy()
            scaled.thumbnail((width, height), Image.Resampling.LANCZOS)
            view._photo = ImageTk.PhotoImage(scaled, master=dialog)
            view.configure(image=view._photo)
        view.bind("<Configure>", refresh)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        if parent is not None:
            dialog.grab_set()
            self.wait_window(dialog)
            if parent.winfo_exists():
                parent.grab_set()

    def export_preview_png(self) -> None:
        out_dir = self.base_dir / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        target = filedialog.asksaveasfilename(
            parent=self,
            title="이미지 파일로 내보내기",
            initialdir=out_dir,
            initialfile="designer_preview.png",
            defaultextension=".png",
            filetypes=[("PNG 이미지", "*.png")],
        )
        if not target:
            return
        path = Path(target)
        image = self.render_preview_image()
        image.save(path)
        self.status_var.set(f"이미지 저장 완료: {path}")

    def run_selected_output(self, send_to_printer: bool, *, print_quantity: int | None = None) -> None:
        if self.data_source_path is None:
            messagebox.showwarning("선택 인쇄", "DB를 연결한 뒤 데이터 소스에서 출력할 행을 선택하세요.")
            return
        if not self.selected_data_rows(only_selected=True):
            messagebox.showwarning("선택 인쇄", "데이터 소스 왼쪽의 선택 칸에서 출력할 행을 하나 이상 선택하세요.")
            return
        self.run_output_test(send_to_printer=send_to_printer, selected_only=True, print_quantity=print_quantity)

    def run_primary_print(self, *, print_quantity: int | None = None) -> None:
        if self.data_source_path is None:
            self.run_output_test(send_to_printer=True, print_quantity=print_quantity)
            return
        self.run_selected_output(send_to_printer=True, print_quantity=print_quantity)

    def _generated_output_rows(self, rows: list[dict], quantities: list[int], *, reserve: bool, copies_per_serial: int | None = None):
        rules = self.template.get("value_rules", [])
        if not rules:
            return [dict(row, print_qty=str(quantity)) for row, quantity in zip(rows, quantities)], None
        from .value_rules import compile_generated_labels
        from .value_jobs import ValueJobStore, effective_job_rules
        effective_rules = effective_job_rules(rules, copies_per_serial)
        store = ValueJobStore(self.base_dir)
        key = str(self.template.get("value_profile_id") or self.template_path.resolve())
        request = {"template": self.template_payload(), "rows": rows, "quantities": quantities,
                   "printer": _designer_print_job_context(load_config(self.config_path))}
        if copies_per_serial is not None:
            request["copies_per_serial"] = copies_per_serial
        request_key = hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        job = None
        latest = store.latest_job(key)
        progress_path = self.base_dir / "out" / DESIGNER_PROGRESS_FILE_NAME
        if latest and latest.request_key == request_key:
            if not progress_path.exists():
                job = latest
            else:
                progress = PrintProgress.load(progress_path)
                if (progress.pending_indexes or progress.unknown_indexes) and progress.context.get("snapshot_id") == latest.snapshot_id:
                    job = latest
        if reserve:
            if job is None:
                if progress_path.exists():
                    progress = PrintProgress.load(progress_path)
                    if progress.pending_indexes or progress.unknown_indexes:
                        raise ValueError("이전 출력에 미전송 또는 전송 여부 미확인 항목이 있습니다. 이전 작업 상태를 먼저 확인하세요.")
                from .template_output import template_digest
                job = store.prepare_job(rows, quantities, rules, template_key=key, context={"request_key": request_key,
                                      "template_digest": template_digest(self.template_payload())}, copies_per_serial=copies_per_serial)
            labels = job.labels
        else:
            labels = job.labels if job else compile_generated_labels(rows, quantities, effective_rules, start_overrides=store.peek_start_overrides(key, rules))
        return [dict(label.row, print_qty=str(label.copies)) for label in labels], job

    def _show_output_issues(self, issues, count):
        if self.__dict__.get("tk") is None:
            messagebox.showwarning("인쇄할 내용 확인", "\n".join(issue.message for issue in issues))
            return
        from .profile_dialogs import show_data_issues
        show_data_issues(self, issues, count, navigate=self._navigate_output_issue)

    def _validation_dpi(self):
        config_path = self.__dict__.get("config_path")
        return (load_config(config_path).label.dpi if config_path is not None and config_path.is_file()
                else int(self.template.get("label", {}).get("dpi", 203)))

    def _validate_output_row(self, row: dict[str, str], *, row_number: int, element_number: int | None = None) -> None:
        printable_elements = [element for element in self._drawing_elements() if bool(element.get("printable", True))]
        if not printable_elements:
            raise ValueError("출력 가능한 개체가 없습니다. 텍스트, 바코드, 도형 또는 그림을 먼저 추가하세요.")

        label = self.template["label"]
        label_width = float(label["width_mm"])  # type: ignore[index]
        label_height = float(label["height_mm"])  # type: ignore[index]
        if element_number is None and label.get("btw_proof"):
            from .btw_edit import check_review
            check_review(label, self.elements)
        ocr_layout.validate_print(printable_elements)
        ocr_layout.validate_identifiers(
            printable_elements, rendered=lambda e: _designer_code_value(e, row)
            if _is_code_element(e) else render_element_text(e, row),
        )
        ml.verify_fonts(printable_elements, _font_registry, _font_key)
        has_renderable_content = False
        for element_index, element in enumerate(printable_elements, start=1):
            if element_number is not None:
                element_index = element_number
            element_type = str(element.get("type", "text"))
            if element.get("barcode_type") == "unconfirmed":
                raise ValueError(f"{element_index}번 바코드 종류 미확인 · 두 번 클릭해 종류와 값을 확인하세요.")
            if element.get("review_source") and element.get("review_confirmed") is not True:
                raise ValueError(f"{element_index}번 도안 인식 값이 미확인입니다. '인식 값 전체 확인'에서 원본과 비교해 확인하세요.")
            problem = element_boundary_problem(element, label_width, label_height)
            if problem:
                raise ValueError(
                    f"{element_index}번 개체가 라벨 {label_width:g}×{label_height:g}mm 경계를 벗어납니다. "
                    f"{problem} 위치와 크기를 조정한 뒤 출력하세요."
                )
            if element_type in TEXT_ELEMENT_TYPES:
                field = str(element.get("field", "")).strip()
                referenced_fields = {match.group(1).strip() for match in TEMPLATE_FIELD_RE.finditer(str(element.get("text", "")))}
                if field:
                    referenced_fields.add(field)
                required_fields = referenced_fields if bool(element.get("required", False)) else referenced_fields & {"item_name"}
                for required_field in sorted(required_fields):
                    if not str(row.get(required_field, "")).strip():
                        display_name = FIELD_LABELS.get(required_field, required_field)
                        raise ValueError(
                            f"{row_number}번째 출력 대상의 필수 값 '{display_name}'이 비어 있습니다. "
                            f"{element_index}번 개체의 DB 연결과 원본 행을 확인하세요."
                        )
                text = render_element_text(element, row)
                if text.strip():
                    _load_font(10, str(element.get("font_name") or DEFAULT_FONT_NAME))
                    has_renderable_content = True
                continue
            if element_type in {"barcode", "qr"}:
                value = _designer_code_value(element, row)
                code_type = _barcode_type(element)
                dpi = self._validation_dpi()
                source_w, source_h = _rotation_source_size(
                    mm_to_dots(float(element.get("width", 1)), dpi),
                    mm_to_dots(float(element.get("height", 1)), dpi), _element_rotation(element))
                try:
                    if code_type in BARCODE_2D_TYPES:
                        _render_2d_barcode_image(code_type,value,source_w,source_h,dict(element, _render_dpi=dpi))
                    else:
                        _render_1d_barcode_image(code_type,value,source_w,source_h,element)
                except ValueError as exc:
                    raise ValueError(f"{row_number}행 · {element_index}번 바코드: {exc}") from exc
                if (element_type == "barcode" and _barcode_type(element) in BARCODE_1D_BITMAP_TYPES
                        and _barcode_option_bool(element, "human_readable", True)):
                    _load_font(10, str(element.get("font_name") or DEFAULT_FONT_NAME))
                has_renderable_content = True
                continue
            if element_type in STROKE_ELEMENT_TYPES:
                has_renderable_content = True
                continue
            if element_type == "image":
                if self._load_element_image(element, 8, 8) is None:
                    raise ValueError(f"{row_number}번째 출력 대상의 그림 파일을 찾거나 읽을 수 없습니다.")
                has_renderable_content = True

        if not has_renderable_content:
            raise ValueError(f"{row_number}번째 출력 대상에 실제로 인쇄할 내용이 없습니다.")

    def _output_preflight_warnings(self, rows: list[dict[str, str]], dpi: int) -> list[str]:
        warnings: list[str] = []
        for row_number, row in enumerate(rows, start=1):
            for element_index, element in enumerate(self._drawing_elements(), start=1):
                if not bool(element.get("printable", True)):
                    continue
                element_type = str(element.get("type", "text"))
                width = max(1, mm_to_dots(float(element.get("width", 1)), dpi))
                height = max(1, mm_to_dots(float(element.get("height", 1)), dpi))
                source_width, source_height = _rotation_source_size(width, height, _element_rotation(element))
                if element_type in TEXT_ELEMENT_TYPES:
                    text = render_element_text(element, row)
                    if not text.strip():
                        continue
                    requested = _text_requested_font_size(element, source_height)
                    font = _fit_font_to_box(
                        text, _logical_text_width(element, source_width, source_height) - 4, source_height - 4, requested,
                        str(element.get("font_name") or DEFAULT_FONT_NAME),
                    )
                    if getattr(font, "size", requested) < max(8, int(requested * 0.7)):
                        warnings.append(f"{row_number}행 · {element_index}번 텍스트: 글자가 크게 축소됩니다.")
                elif element_type == "qr" or (element_type == "barcode" and _barcode_type(element) == "qr"):
                    value = sanitize_barcode(_designer_code_value(element, row))
                    options = _barcode_options(element)
                    qr = qrcode.QRCode(
                        version=None,
                        error_correction=QR_ERROR_CORRECTION.get(str(options.get("qr_ecc", "M")).upper(), ERROR_CORRECT_M),
                        box_size=1,
                        border=4,
                    )
                    qr.add_data(value)
                    qr.make(fit=True)
                    module_count = len(qr.get_matrix())
                    if min(source_width, source_height) // module_count < 2:
                        warnings.append(f"{row_number}행 · {element_index}번 QR: 한 칸이 2도트 미만입니다. 크기를 늘리고 실물 스캔을 확인하세요.")
        return warnings

    def run_output_test(
        self,
        send_to_printer: bool,
        *,
        selected_only: bool = False,
        print_quantity: int | None = None,
        output_rows: list[dict[str, str]] | None = None,
        use_row_quantities: bool = False,
    ) -> None:
        active_job = self.__dict__.get("_active_background_job")
        if active_job is not None:
            title = str(active_job.get("title", "백그라운드 작업"))
            messagebox.showwarning("작업 진행 중", f"{title} 완료 후 출력 대상을 다시 확인하세요.", parent=self)
            return
        if not self._ensure_media_before_output():
            return
        try:
            _column_print_elements(self.template["label"],
                                   [item for item in self.elements if item.get("printable", True)])
        except ValueError as exc:
            messagebox.showwarning("다열 용지 확인", str(exc), parent=self)
            return
        problem = profile_problem(self.template.get("data_source", {}))
        if problem:
            messagebox.showwarning("상품 엑셀 확인", problem, parent=self)
            return
        source_rows = output_rows if output_rows is not None else self.selected_data_rows(only_selected=selected_only)
        if selected_only and not source_rows:
            messagebox.showwarning("선택 인쇄", "데이터 소스에서 선택한 출력 대상이 없습니다.")
            return
        try:
            validation_rows, _job = self._generated_output_rows(source_rows, [1] * len(source_rows), reserve=False)
            from .template_output import validate_rows
            from .profile_dialogs import show_data_issues
            issues = validate_rows(self.template_payload(), validation_rows, self.base_dir,
                                   dpi=self._validation_dpi(), disconnected=not self.data_source_path)
            if issues:
                self._show_output_issues(issues, len(source_rows))
                self.status_var.set(f"출력 전 검증: 수정할 항목 {len(issues)}건 · 전송하지 않았습니다.")
                return
        except ValueError as exc:
            messagebox.showwarning("인쇄할 내용 확인", str(exc))
            return
        copies_per_serial = None
        if send_to_printer and print_quantity is None and not use_row_quantities:
            self._quantity_target_count = len(source_rows)
            from .print_quantity import ask_serial_print_quantity, serial_rule_copies
            try:
                interval = serial_rule_copies(self.template.get("value_rules", []))
            except ValueError as exc:
                messagebox.showwarning("일련화 확인", str(exc), parent=self)
                return
            if interval is None:
                print_quantity = self.ask_print_quantity()
            else:
                choice = ask_serial_print_quantity(self, target_count=len(source_rows), default_copies=interval)
                if choice is not None:
                    print_quantity = choice.total_per_target
                    copies_per_serial = choice.copies_per_serial
            if print_quantity is None:
                self.status_var.set("인쇄 매수 선택을 취소했습니다.")
                return
        try:
            out_dir = self.base_dir / "out"
            out_dir.mkdir(parents=True, exist_ok=True)
            config_path = out_dir / "designer_test_config.ini"
            barcode_type = self._selected_output_barcode_type()
            if barcode_type is not None and barcode_type not in DESIGNER_PRINT_SUPPORTED_BARCODE_TYPES:
                messagebox.showwarning(
                    "인쇄",
                    f"{BARCODE_TYPES.get(barcode_type, barcode_type)} 타입은 현재 프린터 명령 출력에서 아직 지원하지 않습니다.\n"
                    "실제 인쇄는 Code 128, GS1-128, Code 39, EAN, UPC-A, ITF, Codabar, Pharmacode, QR 계열로 진행해 주세요.",
                )
                return
            self._write_output_test_config(config_path, out_dir, barcode_type)
            config = load_config(config_path)
            dpi = int(getattr(getattr(config, "label", None), "dpi", 203))
            quantities = [parse_print_quantity(print_quantity if print_quantity is not None else source_row.get("print_qty", "1") or "1") for source_row in source_rows]
            generated_rows, value_job = self._generated_output_rows(source_rows, quantities, reserve=False, copies_per_serial=copies_per_serial)
            issues = validate_rows(self.template_payload(), generated_rows, self.base_dir, dpi=dpi)
            if issues:
                self._show_output_issues(issues, len(generated_rows))
                return
            warnings = self._output_preflight_warnings(generated_rows, dpi)
            if warnings:
                displayed = warnings[:8]
                remaining = len(warnings) - len(displayed)
                warning_text = "\n".join(f"• {warning}" for warning in displayed)
                if remaining:
                    warning_text += f"\n• 그 외 {remaining}건"
                if not messagebox.askyesno(
                    "출력 전 확인",
                    f"다음 항목을 확인하세요.\n\n{warning_text}\n\n계속하시겠습니까?",
                    parent=self,
                ):
                    self.status_var.set("출력 전 경고를 확인하고 작업을 취소했습니다. 프린터로 전송하지 않았습니다.")
                    return
            if send_to_printer and self.template.get("value_rules"):
                generated_rows, value_job = self._generated_output_rows(source_rows, quantities, reserve=True, copies_per_serial=copies_per_serial)
            prepared_jobs: list[bytes] = []
            prepared_label_counts: list[int] = []
            for source_row in generated_rows:
                row_print_qty = parse_print_quantity(source_row.get("print_qty", "1") or "1")
                row = self._output_test_row(row_print_qty, source_row=source_row)
                prepared_jobs.append(self.render_designer_print_command(config, row, row_print_qty))
                prepared_label_counts.append(row_print_qty)
            output_files: list[Path] = []
            for index, command_payload in enumerate(prepared_jobs, start=1):
                output_file = self._write_designer_command_file(config, out_dir, command_payload, index=index)
                output_files.append(output_file)

            progress: PrintProgress | None = None
            if send_to_printer:
                progress_path = out_dir / DESIGNER_PROGRESS_FILE_NAME
                command_encoding = str(getattr(getattr(config, "printer", None), "command_encoding", "utf-8"))
                job_context = _designer_print_job_context(config)
                if value_job is not None:
                    job_context["snapshot_id"] = value_job.snapshot_id
                try:
                    progress = PrintProgress.open_for_job(
                        progress_path,
                        prepared_jobs,
                        command_encoding,
                        job_context,
                    )
                except NewPrintJobRequired:
                    old_progress = PrintProgress.load(progress_path)
                    if old_progress.pending_indexes or old_progress.unknown_indexes:
                        raise ValueError("이전 출력에 미전송 또는 전송 여부 미확인 항목이 있습니다. 이전 작업 상태를 먼저 확인하세요.")
                    progress = PrintProgress.open_for_job(
                        progress_path,
                        prepared_jobs,
                        command_encoding,
                        job_context,
                        reset=True,
                    )

                had_unknown_items = bool(progress.unknown_indexes)
                if had_unknown_items and not _resolve_unknown_items_for_explicit_print(progress, self):
                    self.status_var.set("미확인 출력 상태 확인을 취소했습니다. 프린터로 전송하지 않았습니다.")
                    return

                # A completed job must not suppress a later, explicit print request.
                if not had_unknown_items and progress.sent_indexes and not progress.pending_indexes:
                    progress = PrintProgress.open_for_job(
                        progress_path,
                        prepared_jobs,
                        command_encoding,
                        job_context,
                        reset=True,
                    )

            sent_count = 0
            sent_label_count = 0
            send_error: Exception | None = None
            was_cancelled = False
            if send_to_printer:
                assert progress is not None
                result = self._dispatch_prepared_print(config, prepared_jobs, prepared_label_counts, progress)
                sent_count, sent_label_count, send_error = result.sent_jobs, result.sent_labels, result.error
                was_cancelled = result.cancelled
            returncode = 130 if was_cancelled else 0
            stdout = "designer command written to " + ", ".join(str(path) for path in output_files)
            if send_to_printer:
                stdout += f"\nprint jobs sent: {sent_count}"
            stderr = ""
        except Exception as exc:
            messagebox.showerror("인쇄 오류", str(exc))
            return

        if send_error is not None:
            assert progress is not None
            remaining_count = len(progress.pending_indexes) + len(progress.unknown_indexes)
            stderr = f"printer transport failed after {sent_count} completed job(s): {send_error}"
            log_path = self._write_print_result_log(
                command="designer-direct-print",
                returncode=1,
                stdout=stdout,
                stderr=stderr,
                config_path=config_path,
                out_dir=out_dir,
                send_to_printer=True,
            )
            self.status_var.set(f"프린터 전송 실패 · 전송 {sent_count}건 / 미전송 대기 {len(progress.pending_indexes)}건 / 수신 불명확 {len(progress.unknown_indexes)}건 · 실제 출력 확인 필요")
            messagebox.showerror(
                "인쇄 오류",
                (
                    f"전송 {sent_count}건 / 재시도 가능 {remaining_count}건입니다. 실제 라벨 출력 여부를 확인하세요.\n"
                    "오류가 난 명령도 일부 수신됐을 수 있습니다. 실물 출력량을 확인한 뒤 인쇄 버튼을 다시 누르세요.\n\n"
                    f"오류: {send_error}\n로그: {log_path}"
                ),
            )
            return

        log_path = self._write_print_result_log(
            command="designer-direct-print",
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
            config_path=config_path,
            out_dir=out_dir,
            send_to_printer=send_to_printer,
        )
        config_summary = self._print_config_summary(config_path)
        if was_cancelled:
            self.status_var.set(f"미전송 작업 중단 · 전송 {sent_count}건 / {sent_label_count}장 · 이미 전송한 명령은 취소되지 않습니다.")
            messagebox.showinfo("미전송 작업 중단", f"{sent_label_count}장의 명령은 이미 전송됐습니다.\n프린터에서 받은 명령의 출력은 장비에서 중단해야 합니다.", parent=self)
            return
        if returncode != 0:
            messagebox.showerror(
                "인쇄 오류",
                f"{(stderr or stdout or '알 수 없는 오류').strip()}\n\n"
                f"현재 설정: {config_summary}\n"
                f"로그: {log_path}",
            )
            return
        mode_text = "프린터 전송 완료 · 실제 출력 확인 필요" if send_to_printer else "인쇄 파일 생성 완료"
        completed_count = sent_count if send_to_printer else len(output_files)
        if send_to_printer and completed_count == 0:
            mode_text = "이미 전송한 작업 · 이번에는 추가 전송하지 않았습니다"
        self.status_var.set(f"{mode_text} {completed_count}건 / 출력 폴더: {out_dir}")
        if send_to_printer:
            messagebox.showinfo(
                "프린터 전송 완료 · 출력 확인 필요",
                f"{sent_label_count}장의 인쇄 명령을 프린터로 전송했습니다.\n실제 라벨 출력 여부는 프린터에서 확인하세요.",
            )
        else:
            messagebox.showinfo("인쇄 파일 생성", f"인쇄 파일 생성 완료: {len(output_files)}건")

    def ask_print_quantity(self) -> int | None:
        initial = str(self.preview_row.get("print_qty", "1") or "1")
        result: dict[str, int | None] = {"value": None}
        dialog = tk.Toplevel(self)
        dialog.title("인쇄 매수 선택")
        set_initial_window_size(
            dialog,
            preferred_width=520,
            preferred_height=460,
            minimum_width=440,
            minimum_height=420,
        )
        dialog.resizable(True, True)
        classic_dialog_window(dialog)
        dialog.transient(self)
        dialog.grab_set()
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(0, weight=1)

        frame = ttk.Frame(dialog, style="Dialog.TFrame", padding=(16, 12, 16, 12))
        frame.grid(row=0, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text="몇 장씩 인쇄할까요?", style="PanelTitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            frame,
            text="선택한 각 항목에 같은 수량이 적용됩니다. 1 이상의 정수를 입력하세요. 매수 상한은 없습니다.",
            style="Hint.TLabel",
            wraplength=470,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(6, 16))

        quantity_card = ttk.Labelframe(frame, text="사본 수", style="Dialog.TLabelframe", padding=(16, 10, 16, 6))
        quantity_card.grid(row=2, column=0, sticky="ew")
        quantity_card.columnconfigure(1, weight=1)
        ttk.Label(quantity_card, text="인쇄 매수", style="Dialog.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 4))

        qty_var = tk.StringVar(value=str(initial))
        qty_entry = ttk.Entry(
            quantity_card,
            textvariable=qty_var,
            justify="center",
            font=(TYPOGRAPHY.body[0], 24, "bold"),
            width=7,
        )
        qty_entry.grid(row=1, column=1, sticky="ew", ipady=6, pady=(0, 14))

        def adjust(delta: int) -> None:
            try:
                value = parse_print_quantity(qty_var.get())
            except ValueError:
                return
            qty_var.set(str(max(1, value + delta)))

        ttk.Button(
            quantity_card,
            text="−",
            command=lambda: adjust(-1),
            style="Secondary.TButton",
            width=3,
        ).grid(row=1, column=0, sticky="e", padx=(16, 10), pady=(0, 14))
        ttk.Button(
            quantity_card,
            text="+",
            command=lambda: adjust(1),
            style="Secondary.TButton",
            width=3,
        ).grid(row=1, column=2, sticky="w", padx=(10, 16), pady=(0, 14))

        presets = ttk.Frame(frame, style="Dialog.TFrame")
        presets.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        ttk.Label(presets, text="빠른 선택", style="Hint.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 8))
        for column, value in enumerate((1, 3, 5, 10), start=1):
            ttk.Button(
                presets,
                text=f"{value}장",
                command=lambda selected=value: qty_var.set(str(selected)),
                style="Secondary.TButton",
                width=5,
            ).grid(row=0, column=column, padx=(0, 6), sticky="ew")

        summary_var = tk.StringVar()

        def refresh_summary(*_args: object) -> None:
            try:
                value = parse_print_quantity(qty_var.get())
            except ValueError as exc:
                summary_var.set(str(exc))
                return
            count = int(self.__dict__.get("_quantity_target_count", 1))
            summary_var.set(f"대상 {count}건 × 각 {value}장 = 총 {count * value}장\n취소하면 명령을 전송하지 않습니다.")

        qty_var.trace_add("write", refresh_summary)
        refresh_summary()
        ttk.Label(frame, textvariable=summary_var, style="Hint.TLabel").grid(row=4, column=0, sticky="w", pady=(12, 0))

        buttons = ttk.Frame(frame, style="Dialog.TFrame")
        buttons.grid(row=5, column=0, sticky="ew", pady=(18, 0))
        buttons.columnconfigure(0, weight=1)

        def confirm() -> None:
            try:
                value = parse_print_quantity(qty_var.get())
            except ValueError as exc:
                messagebox.showwarning("인쇄 매수", str(exc), parent=dialog)
                return
            result["value"] = value
            dialog.destroy()

        def cancel() -> None:
            result["value"] = None
            dialog.destroy()

        ttk.Button(buttons, text="인쇄 시작", command=confirm, style="DialogPrimary.TButton").grid(row=0, column=1, padx=(0, 8))
        ttk.Button(buttons, text="취소", command=cancel, style="Dialog.TButton").grid(row=0, column=2)
        dialog.bind("<Return>", lambda _event: confirm())
        dialog.bind("<Escape>", lambda _event: cancel())
        qty_entry.focus_set()
        qty_entry.select_range(0, "end")
        dialog.update_idletasks()
        set_initial_window_size(
            dialog,
            preferred_width=max(520, frame.winfo_reqwidth() + 4),
            preferred_height=max(460, frame.winfo_reqheight() + 4),
            minimum_width=440,
            minimum_height=420,
        )
        self.wait_window(dialog)
        return result["value"]

    def _output_test_row(self, print_qty: int = 1, *, source_row: dict[str, str] | None = None) -> dict[str, str]:
        source = self.preview_row if source_row is None else source_row
        row = {header: str(source.get(header, "")) for header in LABEL_HEADERS}
        for header, value in source.items():
            row.setdefault(header, str(value))
        row["print_qty"] = str(print_qty)
        return row

    def _selected_output_barcode_type(self) -> str | None:
        selected = self.selected_element()
        if selected is not None and _is_code_element(selected):
            return _barcode_type(selected)
        for element in self.elements:
            if _is_code_element(element):
                return _barcode_type(element)
        return None

    def _write_output_test_config(self, config_path: Path, out_dir: Path, barcode_type: str | None) -> None:
        parser = ConfigParser(interpolation=None)
        parser.read_dict(DEFAULTS)
        if self.config_path.exists():
            parser.read(self.config_path, encoding="utf-8-sig")
        for section in ("data", "label", "barcode"):
            if not parser.has_section(section):
                parser.add_section(section)
        label = self.template["label"]  # type: ignore[index]
        parser.set("data", "excel_file", str(out_dir / "designer_direct_queue.xlsx"))
        parser.set("data", "output_dir", str(out_dir))
        orientation = str(label.get("print_orientation", "normal"))
        physical_width, physical_height = logical_size(label["width_mm"], label["height_mm"], orientation)
        parser.set("label", "width_mm", str(physical_width))
        parser.set("label", "height_mm", str(physical_height))
        parser.set("printer", "print_orientation", orientation)
        if barcode_type is not None and barcode_type in PRINT_SUPPORTED_BARCODE_TYPES:
            parser.set("barcode", "type", barcode_type)
        with config_path.open("w", encoding="utf-8") as config_file:
            parser.write(config_file)

    def render_designer_print_command(self, config: object, row: dict[str, str], print_qty: int) -> bytes:
        from .label_scan import verify_repeated

        elements = self._drawing_elements()
        ocr_layout.validate_print(elements)
        ocr_layout.validate_identifiers(
            elements, rendered=lambda e: _designer_code_value(e, row)
            if _is_code_element(e) else render_element_text(e, row),
        )
        ml.verify_fonts(elements, _font_registry, _font_key)
        verify_repeated(elements, lambda e: _designer_code_value(e, row),
                        lambda: self._render_logical_print_image(config, row))
        from .printer_offsets import validate_offsets
        language = str(config.printer.language)  # type: ignore[attr-defined]
        label_settings = getattr(config, "label", None)
        template_label = getattr(self, "template", {}).get("label", {})
        label_height_mm = getattr(label_settings, "height_mm", template_label.get("height_mm", 40))
        dpi = getattr(label_settings, "dpi", 203)
        validate_offsets(
            language,
            getattr(label_settings, "media_type", "gap"),
            label_height_mm,
            dpi,
            getattr(label_settings, "gap_offset_mm", None),
            getattr(label_settings, "feed_offset_mm", None),
            brand=getattr(config.printer, "brand", None),
            model=getattr(config.printer, "model", ""),
            extended_stop=getattr(label_settings, "bixolon_extended_stop", False),
        )
        from .media_geometry import needs_host_transform, transform_image
        if needs_host_transform(config) or int(template_label.get("columns", 1)) > 1 or template_label.get("print_background"):
            from .templates import render_media_bitmap
            elements = [item for item in self._drawing_elements() if item.get("printable", True)]
            groups = _column_element_groups(template_label, elements)
            sheets, remainder = divmod(parse_print_quantity(print_qty), len(groups))
            chunks = []
            for slots, repeats in ((len(groups), sheets), (remainder, int(bool(remainder)))):
                if repeats:
                    page = self._render_logical_print_image(config, row, groups=groups, copies_on_sheet=slots)
                    chunks.append(render_media_bitmap(transform_image(page, config), config, repeats))
            return b"".join(chunks)
        if language == "tspl":
            return self._render_tspl_designer_command(config, row, print_qty)
        if language == "slcs":
            return self._render_slcs_designer_command(config, row, print_qty)
        if language == "zpl":
            return self._render_zpl_designer_command(config, row, print_qty)
        raise ValueError("printer.language must be slcs, tspl, or zpl.")

    def _render_logical_print_image(self, config, row, *, groups=None, copies_on_sheet=None):
        dpi = config.label.dpi
        label = self.template["label"]
        size = (mm_to_dots(float(label["width_mm"]), dpi),
                mm_to_dots(float(label["height_mm"]), dpi))
        expected = logical_size(mm_to_dots(config.label.width_mm, dpi),
                                mm_to_dots(config.label.height_mm, dpi),
                                config.printer.print_orientation)
        if size != expected:
            raise ValueError("도안과 용지 규격·방향이 다릅니다. 용지 설정을 다시 확인하세요.")
        outside = outside_elements(list(self._drawing_elements()), float(label["width_mm"]), float(label["height_mm"]))
        if outside:
            raise ValueError("개체가 라벨 영역을 벗어납니다. 위치와 크기를 조정하세요.")
        page = _paper_background_image(label, size, dpi / 25.4)
        if groups is None:
            groups = _column_element_groups(label, [item for item in self._drawing_elements() if item.get("printable", True)])
        if copies_on_sheet is not None and copies_on_sheet < len(groups):
            left = _label_margins(label)[0]
            _, gap, usable = _label_columns(label)
            end_mm = left + copies_on_sheet * (usable + gap) - gap
            page.paste("white", (mm_to_dots(end_mm, dpi), 0, size[0], size[1]))
            groups = groups[:copies_on_sheet]
        page.info["protected_bounds"] = []
        for element in (item for group in groups for item in group):
            x, y, w, h = self._element_dot_box(element, dpi, *size)
            if element.get("type") in {"barcode", "qr"}:
                page.info["protected_bounds"].append((x, y, w, h))
            if element.get("type") == "line" and _line_is_vertical(element):
                draw = ImageDraw.Draw(page)
                thickness = _stroke_width_dots(element, dpi)
                lx = _line_dot_x(x, w, thickness)
                draw.line((lx, y, lx, y+h-1), fill="black", width=thickness)
                continue
            # Native text/code/image bitmaps replace their complete rectangle,
            # including white quiet zones. Only native stroke objects overlay.
            bitmap = self._render_element_bitmap(dict(element, _render_dpi=dpi), row, w, h,
                                                 transparent=element.get("type") in STROKE_ELEMENT_TYPES)
            rgba = bitmap.convert("RGBA")
            page.paste(rgba.convert("RGB"), (x, y), rgba.getchannel("A"))
        return page

    def _render_slcs_designer_command(self, config: object, row: dict[str, str], print_qty: int) -> bytes:
        from .printer_offsets import slcs_media_commands
        label = self.template["label"]  # type: ignore[index]
        width_mm = float(label["width_mm"])  # type: ignore[index]
        height_mm = float(label["height_mm"])  # type: ignore[index]
        dpi = int(config.label.dpi)  # type: ignore[attr-defined]
        width_dot = mm_to_dots(width_mm, dpi)
        height_dot = mm_to_dots(height_mm, dpi)
        gap_dot = mm_to_dots(float(config.label.gap_mm), dpi)  # type: ignore[attr-defined]
        parts: list[bytes] = [
            b"CB\r\n",
            f"SS{config.printer.print_speed}\r\n".encode("ascii"),  # type: ignore[attr-defined]
            f"SD{config.printer.print_density}\r\n".encode("ascii"),  # type: ignore[attr-defined]
            b"CS13,0\r\n",
            self._slcs_print_method_command(config.printer.print_method).replace("\n", "\r\n").encode("ascii"),  # type: ignore[attr-defined]
            self._slcs_media_handling_command(str(getattr(config.printer, "media_handling", "tear_off"))).replace("\n", "\r\n").encode("ascii"),  # type: ignore[attr-defined]
            f"SW{width_dot}\r\n".encode("ascii"),
            slcs_media_commands(
                height_dot,
                gap_dot,
                str(getattr(config.label, "media_type", "gap")),  # type: ignore[attr-defined]
                dpi, getattr(config.label, "gap_offset_mm", None),
                getattr(config.label, "feed_offset_mm", None),
                preserve_settings=config.printer.media_handling == "printer_default",
                extended_stop=getattr(config.label, "bixolon_extended_stop", False),
            ).replace("\n", "\r\n").encode("ascii"),
            print_orientation_command(
                "slcs",
                str(getattr(config.printer, "print_orientation", "normal")),  # type: ignore[attr-defined]
            ).replace("\n", "\r\n").encode("ascii"),
        ]
        for element in self._drawing_elements():
            parts.append(self._render_slcs_element(element, row, dpi, width_dot, height_dot, config))
        parts.append(f"P{print_qty}\r\n".encode("ascii"))
        return b"".join(parts)

    def _render_zpl_designer_command(self, config: object, row: dict[str, str], print_qty: int) -> bytes:
        from .printer_offsets import zebra_feed_command
        label = self.template["label"]  # type: ignore[index]
        width_mm = float(label["width_mm"])  # type: ignore[index]
        height_mm = float(label["height_mm"])  # type: ignore[index]
        dpi = int(config.label.dpi)  # type: ignore[attr-defined]
        width_dot = mm_to_dots(width_mm, dpi)
        height_dot = mm_to_dots(height_mm, dpi)
        parts = [
            zebra_feed_command(dpi, getattr(config.label, "feed_offset_mm", None),
                               brand=getattr(config.printer, "brand", None),
                               model=getattr(config.printer, "model", "")),
            "^XA\n",
            "^CI28\n",
            print_orientation_command(
                "zpl",
                str(getattr(config.printer, "print_orientation", "normal")),  # type: ignore[attr-defined]
            ),
            self._zpl_print_method_command(config.printer.print_method),  # type: ignore[attr-defined]
            self._zpl_media_handling_command(str(getattr(config.printer, "media_handling", "tear_off"))),  # type: ignore[attr-defined]
            self._zpl_media_type_command(str(getattr(config.label, "media_type", "gap"))),  # type: ignore[attr-defined]
            f"^PR{config.printer.print_speed}\n",  # type: ignore[attr-defined]
            f"^MD{config.printer.print_density}\n",  # type: ignore[attr-defined]
            f"^PW{width_dot}\n",
            f"^LL{height_dot}\n",
        ]
        for element in self._drawing_elements():
            parts.append(self._render_zpl_element(element, row, dpi, width_dot, height_dot, config))
        parts.append(f"^PQ{print_qty}\n^XZ\n")
        return "".join(parts).encode(str(config.printer.command_encoding), errors="replace")  # type: ignore[attr-defined]

    def _render_tspl_designer_command(self, config: object, row: dict[str, str], print_qty: int) -> bytes:
        label = self.template["label"]  # type: ignore[index]
        width_mm = float(label["width_mm"])  # type: ignore[index]
        height_mm = float(label["height_mm"])  # type: ignore[index]
        dpi = int(config.label.dpi)  # type: ignore[attr-defined]
        width_dot = mm_to_dots(width_mm, dpi)
        height_dot = mm_to_dots(height_mm, dpi)
        header = (
            f"SIZE {width_mm:g} mm,{height_mm:g} mm\n"
            f"{self._configured_tspl_media_command(config)}"
            f"{self._tspl_codepage_command(config.printer.command_encoding)}"  # type: ignore[attr-defined]
            f"DENSITY {config.printer.print_density}\n"  # type: ignore[attr-defined]
            f"SPEED {config.printer.print_speed}\n"  # type: ignore[attr-defined]
            f"{self._tspl_print_method_command(config.printer.print_method)}"  # type: ignore[attr-defined]
            f"{print_orientation_command('tspl', str(getattr(config.printer, 'print_orientation', 'normal')))}"  # type: ignore[attr-defined]
            "REFERENCE 0,0\n"
            "CLS\n"
        ).encode("ascii")
        commands: list[bytes] = [header]
        for element in self._drawing_elements():
            commands.append(self._render_tspl_element(element, row, dpi, width_dot, height_dot, config))
        commands.append(self._tspl_media_handling_command(str(getattr(config.printer, "media_handling", "tear_off"))).encode("ascii"))  # type: ignore[attr-defined]
        commands.append(f"PRINT 1,{print_qty}\n".encode("ascii"))
        return b"".join(command for command in commands if command)

    @staticmethod
    def _configured_tspl_media_command(config):
        from .templates import tspl_media_commands
        return tspl_media_commands(config.label.gap_mm, config.label.media_type,
                                            getattr(config.label, "gap_offset_mm", 0.0),
                                            getattr(config.label, "feed_offset_mm", None))

    def _render_tspl_element(self, element: dict[str, object], row: dict[str, str], dpi: int, width_dot: int, height_dot: int, config: object) -> bytes:
        element = dict(element, _render_dpi=dpi)
        if not bool(element.get("printable", True)):
            return b""
        x, y, w, h = self._element_dot_box(element, dpi, width_dot, height_dot)
        element_type = str(element.get("type", "text"))
        if element_type == "line":
            thickness = _stroke_width_dots(element, dpi)
            if _line_is_vertical(element):
                line_x = _line_dot_x(x, w, thickness)
                return f"BAR {line_x},{y},{thickness},{max(1, h)}\n".encode("ascii")
            line_y = _line_dot_y(y, h, thickness)
            return f"BAR {x},{line_y},{max(1, w)},{thickness}\n".encode("ascii")
        if _element_rotation(element):
            return self._tspl_bitmap_command(x, y, self._render_element_bitmap(element, row, w, h, transparent=False))
        if element_type in TEXT_ELEMENT_TYPES:
            text = render_element_text(element, row)
            return self._tspl_text_bitmap_command(x, y, w, h, text, element)
        if element_type in {"barcode", "qr"}:
            value = _designer_code_value(element, row)
            code_type = _barcode_type(element)
            return self._tspl_barcode_command(x, y, w, h, value, code_type, config, element)
        if element_type == "box":
            return f"BOX {x},{y},{x + w},{y + h},{_stroke_width_dots(element, dpi)}\n".encode("ascii")
        if element_type == "table":
            return self._tspl_table_command(x, y, w, h, element, dpi)
        if element_type == "image":
            image = self._load_element_image(element, w, h)
            return self._tspl_bitmap_command(x, y, image) if image is not None else b""
        return b""

    def _render_slcs_element(self, element: dict[str, object], row: dict[str, str], dpi: int, width_dot: int, height_dot: int, config: object) -> bytes:
        element = dict(element, _render_dpi=dpi)
        if not bool(element.get("printable", True)):
            return b""
        x, y, w, h = self._element_dot_box(element, dpi, width_dot, height_dot)
        element_type = str(element.get("type", "text"))
        if element_type == "line":
            thickness = _stroke_width_dots(element, dpi)
            if _line_is_vertical(element):
                return self._slcs_line_command(_line_dot_x(x, w, thickness), y, w, h, thickness, vertical=True)
            return self._slcs_line_command(x, _line_dot_y(y, h, thickness), w, h, thickness)
        if _element_rotation(element):
            return self._slcs_bitmap_command(x, y, self._render_element_bitmap(element, row, w, h, transparent=False))
        if element_type in TEXT_ELEMENT_TYPES:
            text = render_element_text(element, row)
            if not text:
                return b""
            return self._slcs_text_bitmap_command(x, y, w, h, text, element)
        if element_type in {"barcode", "qr"}:
            value = _designer_code_value(element, row)
            code_type = _barcode_type(element)
            return self._slcs_barcode_command(x, y, w, h, value, code_type, config, element)
        if element_type == "box":
            return self._slcs_box_command(x, y, w, h, _stroke_width_dots(element, dpi))
        if element_type == "table":
            return self._slcs_table_command(x, y, w, h, element, dpi)
        if element_type == "image":
            image = self._load_element_image(element, w, h)
            return self._slcs_bitmap_command(x, y, image) if image is not None else b""
        return b""

    def _render_zpl_element(self, element: dict[str, object], row: dict[str, str], dpi: int, width_dot: int, height_dot: int, config: object) -> str:
        element = dict(element, _render_dpi=dpi)
        if not bool(element.get("printable", True)):
            return ""
        x, y, w, h = self._element_dot_box(element, dpi, width_dot, height_dot)
        element_type = str(element.get("type", "text"))
        if element_type == "line":
            thickness = _stroke_width_dots(element, dpi)
            if _line_is_vertical(element):
                return f"^FO{_line_dot_x(x, w, thickness)},{y}^GB{thickness},{max(1, h)},{thickness}^FS\n"
            return f"^FO{x},{_line_dot_y(y, h, thickness)}^GB{max(1, w)},{thickness},{thickness}^FS\n"
        if _element_rotation(element):
            return self._zpl_bitmap_command(x, y, self._render_element_bitmap(element, row, w, h, transparent=False))
        if element_type in TEXT_ELEMENT_TYPES:
            raw_text = render_element_text(element, row)
            if not raw_text:
                return ""
            image = _render_text_box_image(raw_text, max(1, w), max(1, h), element, transparent=False)
            return self._zpl_bitmap_command(x, y, image)
        if element_type in {"barcode", "qr"}:
            value = _designer_code_value(element, row)
            code_type = _barcode_type(element)
            return self._zpl_barcode_command(x, y, w, h, value, code_type, config, element)
        if element_type == "box":
            return f"^FO{x},{y}^GB{w},{h},{_stroke_width_dots(element, dpi)}^FS\n"
        if element_type == "table":
            return self._zpl_table_command(x, y, w, h, element, dpi)
        if element_type == "image":
            image = self._load_element_image(element, w, h)
            return self._zpl_bitmap_command(x, y, image) if image is not None else ""
        return ""

    def _element_dot_box(self, element: dict[str, object], dpi: int, width_dot: int, height_dot: int) -> tuple[int, int, int, int]:
        left, top = float(element.get("x", 0)), float(element.get("y", 0))
        width, height = float(element.get("width", 1)), float(element.get("height", 1))
        if left < 0 or top < 0 or width <= 0 or height <= 0:
            raise ValueError("개체 위치와 크기를 확인하세요.")
        x, y = mm_to_dots(left, dpi), mm_to_dots(top, dpi)
        if element.get("type") == "line":
            # The page and both ends of a rule share a single dot grid.
            w = max(1, mm_to_dots(left + width, dpi) - x)
            h = max(1, mm_to_dots(top + height, dpi) - y)
        else:
            # Keep the original dimensions of encoded symbols, including quiet zones.
            w = max(1, mm_to_dots(width, dpi))
            h = max(1, mm_to_dots(height, dpi))
        if x + w > width_dot or y + h > height_dot:
            raise ValueError("도트 변환 후 개체가 라벨 영역을 벗어납니다. 여백을 조정하세요.")
        return x, y, w, h

    def _tspl_text_bitmap_command(self, x: int, y: int, width: int, height: int, text: str, element: dict[str, object]) -> bytes:
        if not text:
            return b""
        image = _render_text_box_image(text, max(1, width), max(1, height), element, transparent=False)
        return self._tspl_bitmap_command(x, y, image)

    def _tspl_barcode_command(self, x: int, y: int, width: int, height: int, value: str, code_type: str, config: object, element: dict[str, object] | None = None) -> bytes:
        if element is not None:
            element = dict(element, _render_dpi=config.label.dpi)
        if element is not None and code_type in BARCODE_1D_BITMAP_TYPES:
            image = _render_1d_barcode_image(code_type, value, width, height, element)
            return self._tspl_bitmap_command(x, y, image)
        if element is not None and code_type in BARCODE_2D_BITMAP_TYPES:
            image = _render_2d_barcode_image(code_type, value, width, height, element)
            return self._tspl_bitmap_command(x, y, image)
        clean_value = sanitize_barcode(value)
        rotation = 0
        if code_type in {"code128", "code39", "ean13", "ean8", "upca", "itf"}:
            symbology = {
                "code128": "128",
                "code39": "39",
                "ean13": "EAN13",
                "ean8": "EAN8",
                "upca": "UPCA",
                "itf": "ITF",
            }[code_type]
            hri = 1 if height >= 36 else 0
            bar_height = max(12, height - (18 if hri else 2))
            modules = self._barcode_module_count(code_type, clean_value)
            narrow = max(1, min(4, width // max(1, modules)))
            wide = max(narrow + 1, narrow * 2)
            return f'BARCODE {x},{y},"{symbology}",{bar_height},{hri},{rotation},{narrow},{wide},"{clean_value}"\n'.encode("ascii")
        if code_type == "qr":
            cell = _barcode_option_int(element, "cell_size", int(config.barcode.qr_cell_size), 1, 20)  # type: ignore[attr-defined]
            cell = min(cell, max(1, min(width, height) // 21))
            size = cell * 29
            qx = x + max(0, (width - size) // 2)
            ecc = str((_barcode_options(element or {}).get("qr_ecc") if element is not None else config.barcode.qr_ecc) or config.barcode.qr_ecc).upper()  # type: ignore[attr-defined]
            if ecc not in {"L", "M", "Q", "H"}:
                ecc = str(config.barcode.qr_ecc)  # type: ignore[attr-defined]
            return f'QRCODE {qx},{y},{ecc},{cell},A,{rotation},M{config.barcode.qr_model},S7,"{clean_value}"\n'.encode("ascii")  # type: ignore[attr-defined]
        if code_type == "datamatrix":
            cell = _barcode_option_int(element, "cell_size", int(config.barcode.datamatrix_cell_size), 1, 20)  # type: ignore[attr-defined]
            cell = min(cell, max(1, min(width, height) // 16))
            size = max(24, cell * 24)
            qx = x + max(0, (width - size) // 2)
            return f'DMATRIX {qx},{y},{size},{size},{cell},{cell},"{clean_value}"\n'.encode("ascii")
        if code_type == "pdf417":
            columns = _barcode_option_int(element, "pdf417_columns", int(config.barcode.pdf417_columns), 2, 30)  # type: ignore[attr-defined]
            rows = _barcode_option_int(element, "pdf417_rows", int(config.barcode.pdf417_rows), 3, 90)  # type: ignore[attr-defined]
            security = _barcode_option_int(element, "pdf417_security", int(config.barcode.pdf417_security_level), 0, 8)  # type: ignore[attr-defined]
            module_width = max(1, min(6, width // max(1, columns * 17)))
            module_height = max(2, min(20, height // max(1, rows)))
            return (
                f"PDF417 {x},{y},{module_width},{module_height},{columns},{rows},"
                f'{security},{rotation},"{clean_value}"\n'
            ).encode("ascii")
        raise ValueError(f"{BARCODE_TYPES.get(code_type, code_type)} 타입은 현재 인쇄 명령에서 지원하지 않습니다.")

    def _slcs_barcode_command(self, x: int, y: int, width: int, height: int, value: str, code_type: str, config: object, element: dict[str, object] | None = None) -> bytes:
        if element is not None:
            element = dict(element, _render_dpi=config.label.dpi)
        if element is not None and code_type in BARCODE_1D_BITMAP_TYPES:
            image = _render_1d_barcode_image(code_type, value, width, height, element)
            return self._slcs_bitmap_command(x, y, image)
        if element is not None and code_type in BARCODE_2D_BITMAP_TYPES:
            image = _render_2d_barcode_image(code_type, value, width, height, element)
            return self._slcs_bitmap_command(x, y, image)
        clean_value = sanitize_barcode(value)
        if code_type in {"code128", "code39", "ean13", "ean8", "upca", "itf"}:
            symbology = {
                "code39": 0,
                "code128": 1,
                "itf": 2,
                "ean13": 3,
                "ean8": 4,
                "upca": 5,
            }[code_type]
            hri = 1 if height >= 36 else 0
            bar_height = max(12, height - (18 if hri else 2))
            modules = self._barcode_module_count(code_type, clean_value)
            narrow = max(1, min(6, round(width / max(1, modules))))
            while modules * narrow > width and narrow > 1:
                narrow -= 1
            wide = max(narrow + 1, narrow * 2)
            estimated_width = modules * narrow
            bx = x + max(0, (width - estimated_width) // 2)
            return f"B1{bx},{y},{symbology},{narrow},{wide},{bar_height},0,{hri},'{clean_value}'\r\n".encode("ascii")
        if code_type == "qr":
            cell = _barcode_option_int(element, "cell_size", int(config.barcode.qr_cell_size), 1, 20)  # type: ignore[attr-defined]
            cell = min(cell, max(1, min(width, height) // 21))
            size = cell * 29
            qx = x + max(0, (width - size) // 2)
            ecc = str((_barcode_options(element or {}).get("qr_ecc") if element is not None else config.barcode.qr_ecc) or config.barcode.qr_ecc).upper()  # type: ignore[attr-defined]
            if ecc not in {"L", "M", "Q", "H"}:
                ecc = str(config.barcode.qr_ecc)  # type: ignore[attr-defined]
            return f"B2{qx},{y},Q,{config.barcode.qr_model},{ecc},{cell},0,'{clean_value}'\r\n".encode("ascii")  # type: ignore[attr-defined]
        if code_type == "datamatrix":
            cell = _barcode_option_int(element, "cell_size", int(config.barcode.datamatrix_cell_size), 1, 20)  # type: ignore[attr-defined]
            cell = min(cell, max(1, min(width, height) // 16))
            size = max(24, cell * 24)
            qx = x + max(0, (width - size) // 2)
            return f"B2{qx},{y},D,{cell},N,0,'{clean_value}'\r\n".encode("ascii")
        if code_type == "pdf417":
            columns = _barcode_option_int(element, "pdf417_columns", int(config.barcode.pdf417_columns), 2, 30)  # type: ignore[attr-defined]
            rows = _barcode_option_int(element, "pdf417_rows", int(config.barcode.pdf417_rows), 3, 90)  # type: ignore[attr-defined]
            security = _barcode_option_int(element, "pdf417_security", int(config.barcode.pdf417_security_level), 0, 8)  # type: ignore[attr-defined]
            module_width = max(1, min(6, width // max(1, columns * 17)))
            module_height = max(2, min(20, height // max(1, rows)))
            hri = 1 if height >= 36 else 0
            return (
                f"B2{x},{y},P,{rows},{columns},{security},"
                f"0,{hri},1,{module_width},{module_height},0,'{clean_value}'\r\n"
            ).encode("ascii")
        raise ValueError(f"{BARCODE_TYPES.get(code_type, code_type)} 타입은 현재 인쇄 명령에서 지원하지 않습니다.")

    def _zpl_barcode_command(self, x: int, y: int, width: int, height: int, value: str, code_type: str, config: object, element: dict[str, object] | None = None) -> str:
        if element is not None:
            element = dict(element, _render_dpi=config.label.dpi)
        if element is not None and code_type in BARCODE_1D_BITMAP_TYPES:
            image = _render_1d_barcode_image(code_type, value, width, height, element)
            return self._zpl_bitmap_command(x, y, image)
        if element is not None and code_type in BARCODE_2D_BITMAP_TYPES:
            image = _render_2d_barcode_image(code_type, value, width, height, element)
            return self._zpl_bitmap_command(x, y, image)
        clean_value = self._zpl_escape(sanitize_barcode(value))
        if code_type == "code128":
            return f"^FO{x},{y}^BY{self._zpl_narrow(width, clean_value)},2,{height}^BCN,{height},Y,N,N^FD{clean_value}^FS\n"
        if code_type == "code39":
            return f"^FO{x},{y}^BY{self._zpl_narrow(width, clean_value)},2,{height}^B3N,N,{height},Y,N^FD{clean_value}^FS\n"
        if code_type == "ean13":
            return f"^FO{x},{y}^BEN,{height},Y,N^FD{clean_value}^FS\n"
        if code_type == "ean8":
            return f"^FO{x},{y}^B8N,{height},Y,N^FD{clean_value}^FS\n"
        if code_type == "upca":
            return f"^FO{x},{y}^BUN,{height},Y,N^FD{clean_value}^FS\n"
        if code_type == "itf":
            return f"^FO{x},{y}^BY{self._zpl_narrow(width, clean_value)},2,{height}^B2N,{height},Y,N,N^FD{clean_value}^FS\n"
        if code_type == "qr":
            cell = _barcode_option_int(element, "cell_size", int(config.barcode.qr_cell_size), 1, 20)  # type: ignore[attr-defined]
            cell = min(cell, max(1, min(width, height) // 21))
            return f"^FO{x},{y}^BQN,2,{cell}^FDLA,{clean_value}^FS\n"
        if code_type == "datamatrix":
            cell = _barcode_option_int(element, "cell_size", int(config.barcode.datamatrix_cell_size), 1, 20)  # type: ignore[attr-defined]
            cell = min(cell, max(1, min(width, height) // 16))
            return f"^FO{x},{y}^BXN,{cell},200^FD{clean_value}^FS\n"
        if code_type == "pdf417":
            columns = _barcode_option_int(element, "pdf417_columns", int(config.barcode.pdf417_columns), 2, 30)  # type: ignore[attr-defined]
            rows = _barcode_option_int(element, "pdf417_rows", int(config.barcode.pdf417_rows), 3, 90)  # type: ignore[attr-defined]
            security = _barcode_option_int(element, "pdf417_security", int(config.barcode.pdf417_security_level), 0, 8)  # type: ignore[attr-defined]
            module_height = max(2, min(20, height // max(1, rows)))
            return (
                f"^FO{x},{y}^B7N,{module_height},{security},"
                f"{columns},{rows},N^FD{clean_value}^FS\n"
            )
        raise ValueError(f"{BARCODE_TYPES.get(code_type, code_type)} 타입은 현재 인쇄 명령에서 지원하지 않습니다.")

    def _barcode_module_count(self, barcode_type: str, barcode: str) -> int:
        length = max(1, len(barcode))
        if barcode_type == "code128":
            return max(68, ((length + 3) * 11) + 13)
        if barcode_type == "code39":
            return max(70, (length * 13) + 35)
        if barcode_type in {"ean13", "upca"}:
            return 113
        if barcode_type == "ean8":
            return 81
        if barcode_type == "itf":
            return max(70, (length * 9) + 45)
        return max(70, length * 11)

    def _tspl_bitmap_command(self, x: int, y: int, image: Image.Image) -> bytes:
        image = image.convert("1")
        width, height = image.size
        width_bytes = (width + 7) // 8
        pixels = image.load()
        payload = bytearray()
        for row in range(height):
            for byte_index in range(width_bytes):
                value = 0
                for bit in range(8):
                    col = (byte_index * 8) + bit
                    if col >= width or pixels[col, row] != 0:
                        value |= 0x80 >> bit
                payload.append(value)
        return f"BITMAP {x},{y},{width_bytes},{height},0,".encode("ascii") + bytes(payload) + b"\n"

    def _slcs_text_bitmap_command(self, x: int, y: int, width: int, height: int, text: str, element: dict[str, object]) -> bytes:
        if not text:
            return b""
        image = _render_text_box_image(text, max(1, width), max(1, height), element, transparent=False)
        return self._slcs_bitmap_command(x, y, image)

    def _slcs_code128_bitmap_command(self, x: int, y: int, width: int, height: int, barcode: str, element: dict[str, object]) -> bytes:
        if not barcode:
            return b""
        image = Image.new("1", (max(1, width), max(1, height)), 1)
        draw = ImageDraw.Draw(image)
        padding = max(2, min(8, round(min(width, height) * 0.04)))
        hri_height = 0
        if height >= 36 and _barcode_option_bool(element, "human_readable", True):
            hri_font = _load_font(max(8, min(22, round(height * 0.16))), str(element.get("font_name") or "Consolas"))
            bbox = draw.textbbox((0, 0), barcode, font=hri_font)
            hri_height = min(max(14, bbox[3] - bbox[1] + 6), max(14, height // 3))
        bar_width = max(1, width - (padding * 2))
        bar_height = max(8, height - (padding * 2) - hri_height)
        barcode_image = _render_code128_image(barcode, bar_width, bar_height)
        image.paste(barcode_image, (padding, padding))
        if hri_height:
            bbox = draw.textbbox((0, 0), barcode, font=hri_font)
            text_w = bbox[2] - bbox[0]
            text_x = max(0, (width - text_w) // 2)
            text_y = max(padding + bar_height + 2, height - hri_height + 1)
            draw.text((text_x - bbox[0], text_y - bbox[1]), barcode, fill=0, font=hri_font)
        return self._slcs_bitmap_command(x, y, image)

    def _slcs_bitmap_command(self, x: int, y: int, image: Image.Image) -> bytes:
        output = io.BytesIO()
        image.convert("1").save(output, format="BMP")
        return f"BMP{x},{y}\r\n".encode("ascii") + output.getvalue() + b"\r\n"

    def _zpl_bitmap_command(self, x: int, y: int, image: Image.Image) -> str:
        mono = image.convert("1")
        width, height = mono.size
        width_bytes = (width + 7) // 8
        pixels = mono.load()
        payload = bytearray()
        for row in range(height):
            for byte_index in range(width_bytes):
                value = 0
                for bit in range(8):
                    col = (byte_index * 8) + bit
                    if col < width and pixels[col, row] == 0:
                        value |= 0x80 >> bit
                payload.append(value)
        total = len(payload)
        return f"^FO{x},{y}^GFA,{total},{total},{width_bytes},{payload.hex().upper()}^FS\n"

    def _tspl_codepage_command(self, command_encoding: str) -> str:
        normalized = command_encoding.strip().replace("_", "-").lower()
        if normalized in {"cp949", "ms949", "949", "ks-c-5601", "ks-c-5601-1987", "euc-kr"}:
            return "CODEPAGE 949\n"
        return "CODEPAGE UTF-8\n"

    def _tspl_print_method_command(self, print_method: str) -> str:
        if print_method == "thermal_transfer":
            return "SET RIBBON ON\n"
        return "SET RIBBON OFF\n"

    def _tspl_media_handling_command(self, media_handling: str) -> str:
        _ensure_media_handling_supported("tspl", media_handling)
        if media_handling == "cutter":
            return "SET PEEL OFF\nSET CUTTER 1\n"
        if media_handling == "peeler":
            return "SET CUTTER OFF\nSET PEEL ON\n"
        return "SET CUTTER OFF\nSET PEEL OFF\nSET TEAR ON\n"

    def _tspl_media_type_command(self, gap_mm: float, media_type: str) -> str:
        if media_type == "gap":
            return f"GAP {gap_mm:g} mm,0 mm\n"
        if media_type == "black_mark":
            return f"BLINE {gap_mm:g} mm,0 mm\n"
        if media_type == "continuous":
            return "GAP 0,0\n"
        raise ValueError("media_type must be 'gap', 'black_mark', or 'continuous'.")

    def _slcs_print_method_command(self, print_method: str) -> str:
        if print_method == "thermal_transfer":
            return "STt\n"
        return "STd\n"

    def _slcs_media_handling_command(self, media_handling: str) -> str:
        _ensure_media_handling_supported("slcs", media_handling)
        if media_handling == "printer_default":
            return ""
        if media_handling == "cutter":
            return "CUTy\n"
        return "CUTn\n"

    def _slcs_media_type_command(self, height_dot: int, gap_dot: int, media_type: str) -> str:
        if media_type == "gap":
            return f"SL{height_dot},{gap_dot},G\n"
        if media_type == "black_mark":
            return f"SL{height_dot},{gap_dot},B\n"
        if media_type == "continuous":
            return f"SL{height_dot},0,C\n"
        raise ValueError("media_type must be 'gap', 'black_mark', or 'continuous'.")

    def _zpl_print_method_command(self, print_method: str) -> str:
        if print_method == "thermal_transfer":
            return "^MTT\n"
        return "^MTD\n"

    def _zpl_media_handling_command(self, media_handling: str) -> str:
        _ensure_media_handling_supported("zpl", media_handling)
        if media_handling == "cutter":
            return "^MMC\n"
        if media_handling == "peeler":
            return "^MMP\n"
        return "^MMT\n"

    def _zpl_media_type_command(self, media_type: str) -> str:
        if media_type == "gap":
            return "^MNY\n"
        if media_type == "black_mark":
            return "^MNM,0\n"
        if media_type == "continuous":
            return "^MNN\n"
        raise ValueError("media_type must be 'gap', 'black_mark', or 'continuous'.")

    def _slcs_font_for_height(self, height: int) -> str:
        if height >= 64:
            return "6"
        if height >= 50:
            return "5"
        if height >= 38:
            return "4"
        if height >= 30:
            return "3"
        if height >= 25:
            return "2"
        if height >= 20:
            return "1"
        return "0"

    def _slcs_box_command(self, x: int, y: int, width: int, height: int, thickness: int = 2) -> bytes:
        thickness = max(1, int(thickness))
        return f"BD{x},{y},{x + width},{y + height},B,{thickness}\r\n".encode("ascii")

    def _slcs_line_command(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        thickness: int = 2,
        *,
        vertical: bool = False,
    ) -> bytes:
        thickness = max(1, int(thickness))
        if vertical:
            return f"BD{x},{y},{x + thickness - 1},{y + max(1, height) - 1},O\r\n".encode("ascii")
        return f"BD{x},{y},{x + max(1, width) - 1},{y + thickness - 1},O\r\n".encode("ascii")

    def _tspl_table_command(self, x: int, y: int, width: int, height: int, element: dict[str, object], dpi: int) -> bytes:
        thickness = _stroke_width_dots(element, dpi)
        parts = [f"BOX {x},{y},{x + width},{y + height},{thickness}\n"]
        for ratio in _table_axis_positions(element, "col"):
            line_x = x + round(width * ratio)
            parts.append(f"BAR {line_x},{y},{thickness},{height}\n")
        for ratio in _table_axis_positions(element, "row"):
            line_y = y + round(height * ratio)
            parts.append(f"BAR {x},{line_y},{width},{thickness}\n")
        return "".join(parts).encode("ascii")

    def _slcs_table_command(self, x: int, y: int, width: int, height: int, element: dict[str, object], dpi: int) -> bytes:
        thickness = _stroke_width_dots(element, dpi)
        parts = [self._slcs_box_command(x, y, width, height, thickness)]
        for ratio in _table_axis_positions(element, "col"):
            line_x = x + round(width * ratio)
            parts.append(self._slcs_line_command(line_x, y, thickness, height, thickness, vertical=True))
        for ratio in _table_axis_positions(element, "row"):
            line_y = y + round(height * ratio)
            parts.append(self._slcs_line_command(x, line_y, width, thickness, thickness))
        return b"".join(parts)

    def _zpl_table_command(self, x: int, y: int, width: int, height: int, element: dict[str, object], dpi: int) -> str:
        thickness = _stroke_width_dots(element, dpi)
        parts = [f"^FO{x},{y}^GB{width},{height},{thickness}^FS\n"]
        for ratio in _table_axis_positions(element, "col"):
            line_x = x + round(width * ratio)
            parts.append(f"^FO{line_x},{y}^GB{thickness},{height},{thickness}^FS\n")
        for ratio in _table_axis_positions(element, "row"):
            line_y = y + round(height * ratio)
            parts.append(f"^FO{x},{line_y}^GB{width},{thickness},{thickness}^FS\n")
        return "".join(parts)

    def _zpl_narrow(self, width: int, barcode: str) -> int:
        modules = max(68, ((max(1, len(barcode)) + 3) * 11) + 13)
        return max(1, min(4, width // modules))

    def _zpl_escape(self, text: str) -> str:
        return text.replace("^", " ").replace("~", " ")

    def _write_designer_command_file(self, config: object, out_dir: Path, command_payload: bytes, *, index: int = 1) -> Path:
        extension = str(config.printer.language)  # type: ignore[attr-defined]
        output_file = out_dir / f"designer_label_{index:03d}.{extension}"
        output_file.write_bytes(command_payload)
        return output_file

    def _dispatch_prepared_print(self, config: object, jobs: list[bytes], counts: list[int], progress: PrintProgress) -> PrintSendResult:
        cancel = threading.Event()
        send = self._send_designer_print
        sender = lambda payload: send(config, payload)
        if "tk" not in self.__dict__:
            return send_prepared_jobs(jobs, counts, progress, sender, cancel)
        responses: Queue[tuple[str, object]] = Queue()
        dialog = tk.Toplevel(self)
        dialog.title("프린터 전송")
        classic_dialog_window(dialog)
        dialog.transient(self)
        dialog.grab_set()
        state = tk.StringVar(value=f"대상 {len(jobs)}건 · 총 {sum(counts):,}장 명령을 전송합니다.")
        ttk.Label(dialog, textvariable=state, padding=18, wraplength=440).pack()
        ttk.Label(dialog, text="이미 프린터가 받은 명령은 이 창에서 취소할 수 없습니다.", padding=(18, 0, 18, 12)).pack()
        self._active_background_job = {"title": "프린터 전송", "print_cancel": cancel}
        def stop() -> None:
            cancel.set()
            state.set("미전송 작업 중단 요청 · 진행 중인 전송이 끝나면 중단합니다.")
            button.configure(state="disabled")
        button = ttk.Button(dialog, text="미전송 작업 중지", command=stop, style="Secondary.TButton")
        button.pack(pady=(0, 18))
        dialog.protocol("WM_DELETE_WINDOW", stop)
        def worker() -> None:
            try:
                result = send_prepared_jobs(jobs, counts, progress, sender, cancel,
                    lambda sent, labels: responses.put(("progress", (sent, labels))))
                responses.put(("result", result))
            except Exception as exc:
                responses.put(("error", exc))
        result: list[object] = []
        def poll() -> None:
            while True:
                try:
                    kind, item = responses.get_nowait()
                except Empty:
                    dialog.after(75, poll)
                    return
                if kind == "progress":
                    sent, labels = item
                    state.set(f"전송 {sent}/{len(jobs)}건 · {labels:,}장" + (" · 중단 요청 중" if cancel.is_set() else ""))
                else:
                    result.append(item)
                    dialog.destroy()
                    return
        threading.Thread(target=worker, name="designer-print-send", daemon=True).start()
        dialog.after(75, poll)
        try:
            self.wait_window(dialog)
        finally:
            self._active_background_job = None
        if not result:
            raise RuntimeError("전송 결과를 확인할 수 없습니다. 프린터의 실제 출력량을 확인하세요.")
        if isinstance(result[0], Exception):
            raise result[0]
        return result[0]

    @staticmethod
    def _send_designer_print(config: object, command_payload: bytes) -> None:
        if config.printer.mode == "network":  # type: ignore[attr-defined]
            send_network_raw(config.printer.ip, config.printer.port, command_payload, config.printer.command_encoding)  # type: ignore[attr-defined]
            return
        if config.printer.mode == "windows_raw":  # type: ignore[attr-defined]
            send_windows_raw(config.printer.windows_printer_name, command_payload, config.printer.command_encoding)  # type: ignore[attr-defined]
            return
        raise ValueError("printer.mode must be 'network' or 'windows_raw'")

    def _print_config_summary(self, config_path: Path) -> str:
        try:
            config = load_config(config_path)
        except Exception as exc:
            return f"설정 읽기 실패: {exc}"
        if config.printer.mode == "network":
            target = f"{config.printer.ip}:{config.printer.port}"
        else:
            target = config.printer.windows_printer_name
        return f"{config.printer.brand.upper()} / {config.printer.language.upper()} / {config.printer.mode} / {target}"

    def _write_print_result_log(
        self,
        command: str,
        returncode: int,
        stdout: str,
        stderr: str,
        config_path: Path,
        out_dir: Path,
        send_to_printer: bool,
    ) -> Path:
        log_path = out_dir / "designer_print_last.log"
        lines = [
            f"mode={'print' if send_to_printer else 'dry-run'}",
            f"config={config_path}",
            f"command={command}",
            f"returncode={returncode}",
            "stdout:",
            stdout.strip(),
            "stderr:",
            stderr.strip(),
        ]
        log_path.write_text("\n".join(lines), encoding="utf-8")
        return log_path

    def render_preview_image(self) -> Image.Image:
        original_row = self.preview_row
        self.preview_row = self._preview_generated_row()
        try:
            return self._render_preview_image_current_row()
        finally:
            self.preview_row = original_row

    def _preview_generated_row(self) -> dict:
        original_row = self.preview_row
        if self.template.get("value_rules") and not all(rule["name"] in original_row for rule in self.template["value_rules"]):
            from .value_rules import compile_generated_labels
            from .value_jobs import ValueJobStore
            key = str(self.template.get("value_profile_id") or self.__dict__.get("template_path", "preview"))
            generated = compile_generated_labels([original_row], [1], self.template["value_rules"],
                                                start_overrides=ValueJobStore(self.base_dir).peek_start_overrides(key, self.template["value_rules"]))
            return generated[0].row
        return original_row

    def _render_preview_image_current_row(self, *, copies_on_sheet=None) -> Image.Image:
        config = self.__dict__.get("_preview_print_config")
        config_path = self.__dict__.get("config_path")
        if config is None and config_path is not None and config_path.is_file():
            config = load_config(config_path)
        if config is not None:
            from dataclasses import replace
            label = self.template["label"]
            orientation = str(label.get("print_orientation", config.printer.print_orientation))
            physical = logical_size(label["width_mm"], label["height_mm"], orientation)
            preview_config = replace(config,
                label=replace(config.label, width_mm=physical[0], height_mm=physical[1]),
                printer=replace(config.printer, print_orientation=orientation))
            return transform_image(self._render_logical_print_image(preview_config, self.preview_row, copies_on_sheet=copies_on_sheet), preview_config)
        label = self.template["label"]  # type: ignore[index]
        width = int(float(label["width_mm"]) * 8)  # type: ignore[index]
        height = int(float(label["height_mm"]) * 8)  # type: ignore[index]
        image = _paper_background_image(label, (width, height), 8)
        draw = ImageDraw.Draw(image)
        groups = _column_element_groups(label, [item for item in self._drawing_elements() if item.get("printable", True)])
        if copies_on_sheet is not None and copies_on_sheet < len(groups):
            left = _label_margins(label)[0]
            _, gap, usable = _label_columns(label)
            image.paste("white", (round((left + copies_on_sheet * (usable + gap) - gap) * 8), 0, width, height))
            groups = groups[:copies_on_sheet]
        for group in groups:
            for element in group:
                self._draw_element_to_image(image, draw, element, 8)
        return image

    def _draw_element_to_image(self, image: Image.Image, draw: ImageDraw.ImageDraw, element: dict[str, object], scale: float) -> None:
        if not bool(element.get("printable", True)):
            return
        if _barcode_first(element):
            x, y = round(float(element.get("x", 0)) * scale), round(float(element.get("y", 0)) * scale)
            try:
                bitmap = self._render_2d_preview_bitmap(element, self.preview_row,
                    max(1, round(float(element["width"]) * scale)),
                    max(1, round(float(element["height"]) * scale)), transparent=True)
            except ValueError as exc:
                draw.text((x + 4, y + 4), str(exc), fill="#b42318", font=_load_font(10))
            else:
                image.paste(bitmap.convert("RGB"), (x, y), bitmap.getchannel("A"))
            return
        x1 = float(element.get("x", 0)) * scale
        y1 = float(element.get("y", 0)) * scale
        x2 = x1 + float(element.get("width", 1)) * scale
        y2 = y1 + float(element.get("height", 1)) * scale
        element_type = str(element.get("type", "text"))
        if element_type == "line":
            stroke_width = _stroke_width_px(element, scale)
            if _line_is_vertical(element):
                line_x = _line_center_x(x1, x2)
                draw.line((line_x, y1, line_x, y2), fill="#111820", width=stroke_width)
            else:
                line_y = _line_center_y(y1, y2)
                draw.line((x1, line_y, x2, line_y), fill="#111820", width=stroke_width)
        elif _element_rotation(element):
            try:
                rotated_image = self._render_element_bitmap(
                    element,
                    self.preview_row,
                    max(1, round(x2 - x1)),
                    max(1, round(y2 - y1)),
                    transparent=False,
                )
            except ValueError as exc:
                draw.text((x1 + 4, y1 + 4), str(exc), fill="#b42318", font=_load_font(10))
                return
            image.paste(rotated_image.convert("RGB"), (round(x1), round(y1)))
            return
        if element_type in TEXT_ELEMENT_TYPES:
            text = render_element_text(element, self.preview_row)
            text_image = _render_text_box_image(text, max(1, round(x2 - x1)), max(1, round(y2 - y1)), element, transparent=False).convert("L")
            text_mask = ImageChops.invert(text_image).convert("1")
            draw.bitmap((x1, y1), text_mask, fill="#111820")
        elif element_type in {"barcode", "qr"}:
            code_type = _barcode_type(element)
            try:
                value = _designer_code_value(element, self.preview_row)
            except ValueError as exc:
                draw.text((x1 + 4, y1 + 4), str(exc), fill="#b42318", font=_load_font(10))
                return
            if code_type in BARCODE_2D_TYPES:
                if code_type in BARCODE_2D_BITMAP_TYPES:
                    try:
                        barcode_image = _render_2d_barcode_image(code_type, value, max(1, round(x2 - x1)), max(1, round(y2 - y1)), element)
                        barcode_rgba = _barcode_image_to_transparent_rgba(barcode_image)
                        image.paste(barcode_rgba.convert("RGB"), (round(x1), round(y1)), barcode_rgba.getchannel("A"))
                    except ValueError as exc:
                        draw.text((x1 + 4, y1 + 4), str(exc), fill="#b42318", font=_load_font(10))
                else:
                    draw.text((x1 + 4, y1 + 4), f"{BARCODE_TYPES.get(code_type, code_type)} 준비 중", fill="#8a4b00", font=_load_font(10))
            elif code_type in BARCODE_1D_BITMAP_TYPES:
                try:
                    barcode_image = _render_1d_barcode_image(code_type, value, max(1, round(x2 - x1)), max(1, round(y2 - y1)), element)
                    barcode_rgba = _barcode_image_to_transparent_rgba(barcode_image)
                    image.paste(barcode_rgba.convert("RGB"), (round(x1), round(y1)), barcode_rgba.getchannel("A"))
                except ValueError as exc:
                    draw.text((x1 + 4, y1 + 4), str(exc), fill="#b42318", font=_load_font(10))
            else:
                draw.text((x1 + 4, y1 + 4), f"{BARCODE_TYPES.get(code_type, code_type)} 준비 중", fill="#8a4b00", font=_load_font(10))
        elif element_type == "box":
            draw.rectangle((x1, y1, x2, y2), outline="#111820", width=_stroke_width_px(element, scale))
        elif element_type == "table":
            stroke_width = _stroke_width_px(element, scale)
            draw.rectangle((x1, y1, x2, y2), outline="#111820", width=stroke_width)
            for ratio in _table_axis_positions(element, "col"):
                x = x1 + ((x2 - x1) * ratio)
                draw.line((x, y1, x, y2), fill="#111820", width=stroke_width)
            for ratio in _table_axis_positions(element, "row"):
                y = y1 + ((y2 - y1) * ratio)
                draw.line((x1, y, x2, y), fill="#111820", width=stroke_width)
        elif element_type == "image":
            loaded = self._load_element_image(element, max(1, round(x2 - x1)), max(1, round(y2 - y1)))
            if loaded is not None:
                image.paste(loaded.convert("RGB"), (round(x1), round(y1)), loaded.getchannel("A"))
            else:
                draw.rectangle((x1, y1, x2, y2), outline="#8a94a6", width=1)
                draw.text((x1 + 4, y1 + 4), "그림 없음", fill="#657085", font=_load_font(10))

    def _draw_2d_code_to_image(self, draw: ImageDraw.ImageDraw, x1: float, y1: float, x2: float, y2: float, value: str, code_type: str) -> None:
        if x2 <= x1 or y2 <= y1:
            return
        if code_type in {"pdf417", "micropdf417"}:
            seed = sum(ord(char) for char in value) or 1
            rows = 5
            row_height = max(2, (y2 - y1) / rows)
            for row in range(rows):
                cursor = x1
                index = 0
                while cursor < x2:
                    bar_width = 1 + ((seed + row + index) % 5)
                    gap = 1 + ((seed // (index + 1) + row) % 2)
                    if (index + row) % 2 == 0:
                        draw.rectangle((cursor, y1 + row * row_height, min(cursor + bar_width, x2), y1 + (row + 0.75) * row_height), fill="#111820")
                    cursor += bar_width + gap
                    index += 1
            return
        size = min(x2 - x1, y2 - y1)
        x1 += ((x2 - x1) - size) / 2
        y1 += ((y2 - y1) - size) / 2
        cells = 10 if code_type == "datamatrix" else 9
        cell = size / cells
        seed = sum(ord(char) for char in value + code_type) or 1
        for row in range(cells):
            for column in range(cells):
                finder = code_type == "qr" and ((row < 3 and column < 3) or (row < 3 and column > cells - 4) or (row > cells - 4 and column < 3))
                data_cell = ((row * 7 + column * 5 + row * column + seed) % 3) == 0
                border_cell = code_type == "datamatrix" and (row == 0 or column == 0 or row == cells - 1 or column == cells - 1)
                if finder or data_cell or border_cell:
                    draw.rectangle((x1 + column * cell, y1 + row * cell, x1 + (column + 1) * cell, y1 + (row + 1) * cell), fill="#111820")

    def _draw_code128_to_image(self, draw: ImageDraw.ImageDraw, x1: float, y1: float, x2: float, y2: float, value: str) -> None:
        if x2 <= x1 or y2 <= y1:
            return
        try:
            modules = _code128_module_widths(sanitize_barcode(value))
        except ValueError:
            return
        total_modules = sum(modules) + 20
        scale = max(0.1, (x2 - x1) / max(1, total_modules))
        cursor = x1 + (10 * scale)
        black = True
        for module_width in modules:
            bar_width = module_width * scale
            if black:
                draw.rectangle((cursor, y1, cursor + bar_width, y2), fill="#111820")
            cursor += bar_width
            black = not black

    def open_path(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["explorer.exe", str(path)])

    def open_customer_manual(self) -> None:
        manuals = (Path("docs/Next_고객_사용설명서.pdf"),
                   Path("docs/고객용_매뉴얼/채움랩_라벨디자이너_고객용_매뉴얼.pdf"))
        for candidate in (root / manual for manual in manuals for root in (self.install_dir, self.base_dir)):
            if candidate.is_file():
                try:
                    os.startfile(candidate)
                except OSError as exc:
                    messagebox.showerror("매뉴얼을 열 수 없음", f"PDF를 열 프로그램을 확인해 주세요.\n{exc}", parent=self)
                return
        messagebox.showerror("매뉴얼을 찾을 수 없음", "배포 폴더 전체를 복사한 뒤 다시 열어 주세요.", parent=self)

    def open_printer_settings(self, *, parent: tk.Misc | None = None, start_tab: str = "connection") -> None:
        from .integrated_printer_settings import PrinterSettingsDialog
        PrinterSettingsDialog(
            parent if parent is not None else self, self.config_path, start_tab=start_tab,
            document=self.template["label"], prepare_document=self._prepare_printer_settings_document,
            on_apply=self._apply_printer_settings_document,
        )


def _empty_row() -> dict[str, str]:
    return {field: "" for field in DB_HEADERS}


def _table_shape(element: dict[str, object]) -> tuple[int, int]:
    rows = max(1, min(20, int(_float_value(element.get("table_rows"), 3))))
    cols = max(1, min(20, int(_float_value(element.get("table_cols"), 3))))
    return rows, cols


def _even_table_positions(segments: int) -> list[float]:
    segments = max(1, int(segments))
    return [round(index / segments, 4) for index in range(1, segments)]


def _normalize_table_axis_positions(value: object, segments: int) -> list[float]:
    expected = max(0, int(segments) - 1)
    if expected <= 0:
        return []
    if not isinstance(value, (list, tuple)):
        return _even_table_positions(segments)
    positions: list[float] = []
    for item in value:
        try:
            position = float(item)
        except (TypeError, ValueError):
            continue
        if 0.0 < position < 1.0:
            positions.append(position)
    positions = sorted(positions)
    if len(positions) != expected:
        return _even_table_positions(segments)
    minimum_gap = min(0.45, max(0.01, 1.0 / max(segments * 20, 1)))
    normalized: list[float] = []
    for index, position in enumerate(positions):
        lower = minimum_gap if index == 0 else normalized[index - 1] + minimum_gap
        upper = 1.0 - minimum_gap * (expected - index)
        if lower > upper:
            return _even_table_positions(segments)
        normalized.append(round(max(lower, min(upper, position)), 4))
    return normalized


def _table_axis_positions(element: dict[str, object], axis: str) -> list[float]:
    rows, cols = _table_shape(element)
    if axis == "row":
        return _normalize_table_axis_positions(element.get("table_row_positions"), rows)
    return _normalize_table_axis_positions(element.get("table_col_positions"), cols)


def _apply_table_shape(element: dict[str, object], rows: int, cols: int) -> None:
    old_rows, old_cols = _table_shape(element)
    rows = max(1, min(20, int(rows)))
    cols = max(1, min(20, int(cols)))
    element["table_rows"] = rows
    element["table_cols"] = cols
    if old_rows != rows or len(_table_axis_positions(element, "row")) != max(0, rows - 1):
        element["table_row_positions"] = _even_table_positions(rows)
    else:
        element["table_row_positions"] = _table_axis_positions(element, "row")
    if old_cols != cols or len(_table_axis_positions(element, "col")) != max(0, cols - 1):
        element["table_col_positions"] = _even_table_positions(cols)
    else:
        element["table_col_positions"] = _table_axis_positions(element, "col")


def _set_table_axis_position(element: dict[str, object], axis: str, index: int, ratio: float) -> None:
    rows, cols = _table_shape(element)
    segments = rows if axis == "row" else cols
    positions = _table_axis_positions(element, axis)
    if index < 0 or index >= len(positions):
        return
    size_mm = float(element.get("height" if axis == "row" else "width", 1))
    minimum_gap = min(0.45, max(0.02, TABLE_MIN_CELL_MM / max(size_mm, 1.0)))
    lower = minimum_gap if index == 0 else positions[index - 1] + minimum_gap
    upper = 1.0 - minimum_gap if index == len(positions) - 1 else positions[index + 1] - minimum_gap
    if lower > upper:
        return
    positions[index] = round(max(lower, min(upper, ratio)), 4)
    key = "table_row_positions" if axis == "row" else "table_col_positions"
    element[key] = positions


def _normalize_stroke_width(value: object, fallback: float = DEFAULT_STROKE_WIDTH_MM) -> float:
    width = _float_value(value, fallback)
    return round(max(MIN_STROKE_WIDTH_MM, min(MAX_STROKE_WIDTH_MM, width)), 2)


def _stroke_width_mm(element: dict[str, object]) -> float:
    return _normalize_stroke_width(element.get("stroke_width"))


def _stroke_width_px(element: dict[str, object], scale: float) -> int:
    return max(1, round(_stroke_width_mm(element) * scale))


LINE_STYLE_DASHES = {"dash": (6, 4), "dot": (2, 3), "dashdot": (8, 3, 2, 3)}


def _canvas_dash(element: dict[str, object]) -> tuple[int, ...]:
    return LINE_STYLE_DASHES.get(str(element.get("line_style", "solid")), ())


def _stroke_width_dots(element: dict[str, object], dpi: int) -> int:
    return max(1, mm_to_dots(_stroke_width_mm(element), dpi))


def _line_center_y(top: float, bottom: float) -> float:
    """Return the visual center of a line object's thickness bounds."""
    return top + max(0.0, bottom - top) / 2


def _line_center_x(left: float, right: float) -> float:
    """Return the visual center of a vertical line object's thickness bounds."""
    return left + max(0.0, right - left) / 2


def _line_bitmap_y(height: int, stroke_width: int) -> int:
    """Keep a horizontal raster line centered and fully inside its object box."""
    return max(0, min(max(1, height) - 1, (max(1, height) - max(1, stroke_width)) // 2))


def _line_dot_y(top: int, height: int, stroke_width: int) -> int:
    """Match printer line commands to the designer's centered line geometry."""
    return top + max(0, (max(1, height) - max(1, stroke_width)) // 2)


def _line_dot_x(left: int, width: int, stroke_width: int) -> int:
    """Match vertical printer line commands to the designer's centered geometry."""
    return left + max(0, (max(1, width) - max(1, stroke_width)) // 2)


def _line_is_vertical(element: dict[str, object]) -> bool:
    """A plain line has two useful orientations; 180-degree reversal is identical."""
    return _element_rotation(element) in {90, 270}


def _ensure_media_handling_supported(language: str, media_handling: str) -> None:
    supported = SUPPORTED_MEDIA_HANDLING_BY_LANGUAGE.get(language, {"tear_off"})
    if media_handling in supported:
        return
    if language == "slcs" and media_handling == "peeler":
        raise ValueError("BIXOLON/SLCS peeler command is not supported yet. Use tear_off or cutter.")
    raise ValueError(f"media_handling '{media_handling}' is not supported for {language}.")


def _split_text_lines(text: str) -> list[str]:
    normalized = str(text).replace("\r\n", "\n").replace("\r", "\n")
    return normalized.split("\n") if normalized else [""]


def _text_line_spacing(font: ImageFont.ImageFont) -> int:
    return max(1, round(float(getattr(font, "size", 10)) * 0.22))


def _multiline_text_metrics(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    font: ImageFont.ImageFont,
) -> tuple[list[tuple[str, tuple[int, int, int, int], int, int]], int, int, int]:
    metrics: list[tuple[str, tuple[int, int, int, int], int, int]] = []
    max_width = 0
    total_height = 0
    spacing = _text_line_spacing(font)
    for line in lines:
        probe = line if line else " "
        bbox = draw.textbbox((0, 0), probe, font=font)
        line_width = max(0, bbox[2] - bbox[0])
        line_height = max(1, bbox[3] - bbox[1])
        metrics.append((line, bbox, line_width, line_height))
        max_width = max(max_width, line_width)
        total_height += line_height
    if len(lines) > 1:
        total_height += spacing * (len(lines) - 1)
    return metrics, max_width, total_height, spacing


def _logical_text_width(element: dict[str, object], width: int, height: int) -> int:
    """Width before horizontal type scaling. Share it with output preflight."""
    scale = _float_value(element.get("text_scale_x"), 1)
    if not 0.01 <= scale <= 5 or scale == 1:
        return width
    # A tiny scale in an imported file must not cause an unbounded allocation.
    ceiling = max(width, min(32768, 16_000_000 // max(1, height)))
    return min(ceiling, max(1, round(width / scale)))


def _render_text_box_image(text: str, width: int, height: int, element: dict[str, object], *, transparent: bool) -> Image.Image:
    output_width = width
    width = _logical_text_width(element, width, height)
    image: Image.Image
    reverse = bool(element.get("reverse", False))
    if transparent:
        background = (17, 24, 32, 255) if reverse else (255, 255, 255, 0)
        image = Image.new("RGBA", (max(1, width), max(1, height)), background)
        fill = (255, 255, 255, 255) if reverse else (17, 24, 32, 255)
        text_color = str(element.get("text_color") or "")
        if text_color and not reverse:
            try:
                rgb = tuple(int(text_color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
                fill = (*rgb, 255)  # type: ignore[assignment]
            except (ValueError, IndexError):
                pass
    else:
        image = Image.new("1", (max(1, width), max(1, height)), 0 if reverse else 1)
        fill = 1 if reverse else 0
    draw = ImageDraw.Draw(image)
    requested = _text_requested_font_size(element, height)
    font = _fit_font_to_box(text, width - 4, height - 4, requested, str(element.get("font_name") or DEFAULT_FONT_NAME))
    lines = _split_text_lines(text)
    metrics, _max_text_w, total_text_h, spacing = _multiline_text_metrics(draw, lines, font)
    align = str(element.get("align", "left"))
    cursor_y = max(0, (height - total_text_h) // 2)
    for line, bbox, text_w, text_h in metrics:
        if align == "center":
            text_x = max(2, (width - text_w) // 2)
        elif align == "right":
            text_x = max(2, width - text_w - 2)
        else:
            text_x = 2
        if line:
            stroke = 1 if element.get("bold") else 0
            draw.text((text_x - bbox[0], cursor_y - bbox[1]), line, fill=fill, font=font,
                      stroke_width=stroke, stroke_fill=fill)
            line_y = cursor_y + text_h
            if element.get("underline"):
                draw.line((text_x, line_y, text_x + text_w, line_y), fill=fill, width=max(1, stroke))
            if element.get("strikethrough"):
                mid_y = cursor_y + text_h // 2
                draw.line((text_x, mid_y, text_x + text_w, mid_y), fill=fill, width=max(1, stroke))
        cursor_y += text_h + spacing
    if element.get("italic") and width > 8:
        shear = 0.18
        image = image.transform(
            (width, height), Image.Transform.AFFINE,
            (1, shear, -shear * height, 0, 1, 0), resample=Image.Resampling.BILINEAR,
        )
    if element.get("fit_source_ink") and text.strip():
        if transparent and not reverse:
            mask = image.getchannel("A")
        else:
            foreground = image.convert("L")
            mask = foreground if reverse else ImageOps.invert(foreground)
            mask = mask.point(lambda v: 255 if v >= 120 else 0)
        bounds = mask.getbbox()
        if bounds:
            image = image.crop(bounds)
    if image.size != (output_width, height):
        size = (max(1, output_width), max(1, height))
        if transparent:
            return image.resize(size, Image.Resampling.LANCZOS)
        # Resample coverage before thresholding to preserve narrow strokes.
        gray = image.convert("L").resize(size, Image.Resampling.LANCZOS)
        return gray.point(lambda p: 255 if p >= 160 else 0, mode="1")
    return image


def _text_requested_font_size(element: dict[str, object], box_height_px: int) -> int:
    base_size = max(8, int(float(element.get("font_size", 10)) * 1.5))
    if bool(element.get("fit_text_to_box", True)):
        proportion = 0.88 if element.get("review_source") == "btw" and "text_scale_x" in element else 0.72
        return max(base_size, int(box_height_px * proportion))
    return base_size


def _fit_font_to_box(text: str, max_width: int, max_height: int, requested_size: int, font_name: str = DEFAULT_FONT_NAME) -> ImageFont.ImageFont:
    size = max(8, requested_size)
    lines = _split_text_lines(text)
    while size >= 8:
        font = _load_font(size, font_name)
        probe = Image.new("L", (1, 1), 255)
        draw = ImageDraw.Draw(probe)
        _metrics, text_width, text_height, _spacing = _multiline_text_metrics(draw, lines, font)
        if text_width <= max(1, max_width) and text_height <= max(1, max_height):
            return font
        size -= 2
    return _load_font(8, font_name)


def _load_font(size: int, font_name: str = DEFAULT_FONT_NAME) -> ImageFont.ImageFont:
    registry = _font_registry()
    resolved_name = _font_key(font_name)
    face = registry.get(resolved_name)
    if face is None:
        raise ValueError(f"설치된 Windows 글꼴에서 '{font_name}'을(를) 찾을 수 없습니다.")
    try:
        font = ImageFont.truetype(str(face.path), size=size, index=face.index)
        if face.variation is not None:
            font.set_variation_by_name(face.variation)
        return font
    except (OSError, ValueError) as exc:
        raise ValueError(f"Windows 글꼴 '{resolved_name}'을(를) 불러올 수 없습니다.") from exc


def _available_font_names(root: tk.Misc | None = None) -> list[str]:
    del root
    registry = _font_registry()
    names = {name for name in registry if name}
    sorted_names = sorted(names, key=lambda name: (name.casefold(), name))
    preferred = [name for name in (DEFAULT_FONT_NAME, "Segoe UI", "Arial", "Consolas") if name in names]
    others = [name for name in sorted_names if name not in preferred]
    return preferred + others


def _font_registry() -> dict[str, FontFace]:
    global _FONT_REGISTRY_CACHE
    if _FONT_REGISTRY_CACHE is not None:
        return _FONT_REGISTRY_CACHE

    font_directories = _windows_font_directories()
    font_paths: set[Path] = set()
    packaged_font = bundled_font_path()
    if packaged_font is not None:
        font_paths.add(packaged_font)
    # OCR's regional faces can live beside the installed EXE while its main
    # font is inside the PyInstaller extraction directory.
    for candidate in font_asset_candidates():
        collection = candidate.with_name("NotoSansCJK-Regular.ttc")
        font_paths.update((candidate.parent / "multilingual").glob("*.ttf"))
        if collection.is_file():
            font_paths.add(collection)
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            key = winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
        except OSError:
            continue
        with key:
            index = 0
            while True:
                try:
                    _value_name, file_name, _value_type = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                search_directories = font_directories if hive == winreg.HKEY_CURRENT_USER else tuple(reversed(font_directories))
                font_path = _resolve_windows_font_path(file_name, search_directories)
                if font_path is not None:
                    font_paths.add(font_path)

    for directory in font_directories:
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        for path in entries:
            if path.is_file() and path.suffix.lower() in {".ttf", ".otf", ".ttc"}:
                font_paths.add(path)

    registry: dict[str, FontFace] = {}
    for font_path in sorted(font_paths, key=lambda path: (path != packaged_font, str(path).casefold())):
        for display_name, face in _loadable_font_faces(font_path):
            unique_name = display_name
            if unique_name in registry and registry[unique_name] != face:
                unique_name = f"{display_name} [{font_path.stem} #{face.index + 1}]"
                suffix = 2
                while unique_name in registry and registry[unique_name] != face:
                    unique_name = f"{display_name} [{font_path.stem} #{face.index + 1}-{suffix}]"
                    suffix += 1
            registry.setdefault(unique_name, face)
    _FONT_REGISTRY_CACHE = registry
    return registry


def _windows_font_directories() -> tuple[Path, ...]:
    directories: list[Path] = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        directories.append(Path(local_app_data) / "Microsoft" / "Windows" / "Fonts")
    directories.append(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts")
    unique: list[Path] = []
    for directory in directories:
        if directory not in unique:
            unique.append(directory)
    return tuple(unique)


def _resolve_windows_font_path(file_name: object, directories: tuple[Path, ...]) -> Path | None:
    raw_name = os.path.expandvars(str(file_name).strip().strip('"'))
    if not raw_name:
        return None
    path = Path(raw_name)
    candidates = (path,) if path.is_absolute() else tuple(directory / path for directory in directories)
    for candidate in candidates:
        if candidate.is_file() and candidate.suffix.lower() in {".ttf", ".otf", ".ttc"}:
            return candidate
    return None


def _loadable_font_faces(font_path: Path) -> list[tuple[str, FontFace]]:
    faces: list[tuple[str, FontFace]] = []
    for face_index in range(64):
        try:
            font = ImageFont.truetype(str(font_path), size=16, index=face_index)
        except (OSError, ValueError):
            break
        try:
            family, style = (str(part).strip() for part in font.getname())
        except (OSError, ValueError):
            continue
        display_name = _font_display_name(family, style)
        if display_name:
            faces.append((display_name, FontFace(path=font_path, index=face_index)))
        try:
            variation_names = font.get_variation_names()
        except (AttributeError, OSError, ValueError):
            variation_names = []
        for variation in variation_names:
            variation_label = variation.decode("utf-8", errors="replace").strip()
            variation_display = _font_display_name(family, variation_label)
            if variation_display and variation_display != display_name:
                try:
                    variation_font = ImageFont.truetype(str(font_path), size=16, index=face_index)
                    variation_font.set_variation_by_name(variation)
                except (OSError, ValueError):
                    continue
                faces.append(
                    (
                        variation_display,
                        FontFace(path=font_path, index=face_index, variation=variation),
                    )
                )
        if font_path.suffix.lower() != ".ttc":
            break
    return faces


def _font_display_name(family: str, style: str) -> str:
    family = family.strip()
    style = style.strip()
    if not family or family.startswith("@"):
        return ""
    if not style or style.casefold() in {"regular", "normal", "roman", "보통"}:
        return family
    return f"{family} {style}"


def _is_legacy_rounded_font(name: str) -> bool:
    return name.casefold().replace(" ", "").replace("-", "") in _LEGACY_ROUNDED_NAMES


def _font_key(font_name: str) -> str:
    registry = _font_registry()
    if font_name in registry:
        return font_name
    normalized = font_name.strip().casefold().replace(" ", "")
    for name in registry:
        if name.strip().casefold().replace(" ", "") == normalized:
            return name
    if _is_legacy_rounded_font(font_name):
        # Preserve a separately installed original; only an absent old bundled
        # font falls back. Keep the chosen name in the document for other PCs.
        return next((name for name in registry if _is_legacy_rounded_font(name)), DEFAULT_FONT_NAME)
    return font_name


_CODE39_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%"
_CODE39_PATTERNS = {
    "0": "nnnwwnwnn", "1": "wnnwnnnnw", "2": "nnwwnnnnw", "3": "wnwwnnnnn", "4": "nnnwwnnnw",
    "5": "wnnwwnnnn", "6": "nnwwwnnnn", "7": "nnnwnnwnw", "8": "wnnwnnwnn", "9": "nnwwnnwnn",
    "A": "wnnnnwnnw", "B": "nnwnnwnnw", "C": "wnwnnwnnn", "D": "nnnnwwnnw", "E": "wnnnwwnnn",
    "F": "nnwnwwnnn", "G": "nnnnnwwnw", "H": "wnnnnwwnn", "I": "nnwnnwwnn", "J": "nnnnwwwnn",
    "K": "wnnnnnnww", "L": "nnwnnnnww", "M": "wnwnnnnwn", "N": "nnnnwnnww", "O": "wnnnwnnwn",
    "P": "nnwnwnnwn", "Q": "nnnnnnwww", "R": "wnnnnnwwn", "S": "nnwnnnwwn", "T": "nnnnwnwwn",
    "U": "wwnnnnnnw", "V": "nwwnnnnnw", "W": "wwwnnnnnn", "X": "nwnnwnnnw", "Y": "wwnnwnnnn",
    "Z": "nwwnwnnnn", "-": "nwnnnnwnw", ".": "wwnnnnwnn", " ": "nwwnnnwnn", "$": "nwnwnwnnn",
    "/": "nwnwnnnwn", "+": "nwnnnwnwn", "%": "nnnwnwnwn", "*": "nwnnwnwnn",
}
_ITF_PATTERNS = {
    "0": "nnwwn", "1": "wnnnw", "2": "nwnnw", "3": "wwnnn", "4": "nnwnw",
    "5": "wnwnn", "6": "nwwnn", "7": "nnnww", "8": "wnnwn", "9": "nwnwn",
}
_CODABAR_PATTERNS = {
    "0": "nnnnnww", "1": "nnnnwwn", "2": "nnnwnnw", "3": "wwnnnnn", "4": "nnwnnwn",
    "5": "wnnnnwn", "6": "nwnnnnw", "7": "nwnnwnn", "8": "nwwnnnn", "9": "wnnwnnn",
    "-": "nnnwwnn", "$": "nnwwnnn", ":": "wnnnwnw", "/": "wnwnnnw", ".": "wnwnwnn",
    "+": "nnwnwnw", "A": "nnwwnwn", "B": "nwnwnnw", "C": "nnnwnww", "D": "nnnwwwn",
}
_EAN_L = {
    "0": "0001101", "1": "0011001", "2": "0010011", "3": "0111101", "4": "0100011",
    "5": "0110001", "6": "0101111", "7": "0111011", "8": "0110111", "9": "0001011",
}
_EAN_G = {
    "0": "0100111", "1": "0110011", "2": "0011011", "3": "0100001", "4": "0011101",
    "5": "0111001", "6": "0000101", "7": "0010001", "8": "0001001", "9": "0010111",
}
_EAN_R = {
    "0": "1110010", "1": "1100110", "2": "1101100", "3": "1000010", "4": "1011100",
    "5": "1001110", "6": "1010000", "7": "1000100", "8": "1001000", "9": "1110100",
}
_EAN13_PARITY = {
    "0": "LLLLLL", "1": "LLGLGG", "2": "LLGGLG", "3": "LLGGGL", "4": "LGLLGG",
    "5": "LGGLLG", "6": "LGGGLL", "7": "LGLGLG", "8": "LGLGGL", "9": "LGGLGL",
}


def _barcode_options(element: dict[str, object]) -> dict[str, object]:
    options = _normalize_barcode_options(element.get("barcode_options"))
    element["barcode_options"] = options
    return options


def _barcode_option_int(element: dict[str, object] | None, key: str, fallback: int, minimum: int, maximum: int) -> int:
    if element is None:
        return fallback
    options = _barcode_options(element)
    return max(minimum, min(maximum, int(_float_value(options.get(key), fallback))))


def _barcode_option_float(element: dict[str, object], key: str, fallback: float, minimum: float, maximum: float) -> float:
    options = _barcode_options(element)
    return max(minimum, min(maximum, _float_value(options.get(key), fallback)))


def _barcode_option_bool(element: dict[str, object], key: str, fallback: bool) -> bool:
    options = _barcode_options(element)
    return bool(options.get(key, fallback))


def _barcode_check_mode(element: dict[str, object]) -> str:
    options = _barcode_options(element)
    value = str(options.get("check_digit", "auto")).lower()
    return value if value in BARCODE_CHECK_DIGIT_LABELS else "auto"


def _render_engine_barcode_box(code_type: str, value: str, width: int, height: int,
                               element: dict[str, object]) -> Image.Image:
    meta = element.get("barcode_recognition")
    if isinstance(meta, dict) and meta.get("method") == "tlc39" and code_type == "micropdf417":
        from .btw_matrix import linked_render
        return linked_render(meta, value, width, height)
    if isinstance(meta, dict) and meta.get("method") == "tlc39_marker" and code_type == "code39":
        from .btw_recovery import marker_render
        return marker_render(value, width, height)
    if code_type in BARCODE_2D_TYPES and _barcode_first(dict(element, barcode_type=code_type)):
        source_options = dict(_barcode_options(element), cell_size=1)
        source = encode_barcode_image(code_type, sanitize_barcode(value), source_options)
        display = source.info.get("hri_value", value)
        if code_type in GS1_TYPES:
            display = [f"({item.ai}){item.value}" for item in build_gs1(parse_gs1(value)).elements]
        return render_barcode_first(source, element, display, width, height,
                                    int(element.get("_render_dpi", 203)), _load_font,
                                    preview_only=bool(element.get("_preview_only", False)))
    if code_type == "gs1_datamatrix" and _barcode_option_bool(element, "human_readable", True):
        return _render_gs1_datamatrix_image(value, width, height, element)
    options = dict(_barcode_options(element))
    specs = option_definitions(code_type)
    is_linear = code_type in BARCODE_1D_TYPES
    # HRI is rendered independently; its data is never fed back into the encoder.
    hri_enabled = bool(options.get("human_readable", True))
    display_value = (build_gs1(parse_gs1(value)).hri if code_type in GS1_TYPES else
                     hibc_hri(resolve_hibc(value, str(options.get("hibc_input_mode", "auto"))), linear=is_linear) if code_type.startswith("hibc") else value)
    hri_height = 0
    if hri_enabled:
        font_size = max(8, min(22, round(height * 0.16)))
        hri_font = _fit_font_to_box(display_value, width - 4, max(12, height // 3), font_size,
                                    str(element.get("font_name") or "Consolas"))
        probe = ImageDraw.Draw(Image.new("1", (1, 1), 1))
        bbox = probe.textbbox((0, 0), display_value, font=hri_font)
        hri_height = min(max(12, bbox[3] - bbox[1] + 5), max(12, height // 3))
    available_height = max(1,height-hri_height)
    size_key = "module_width" if is_linear else "cell_size"
    configured = int(options.get(size_key,0))
    # Do not carry historical check-digit aliases into a different checksum mode.
    if options.get("check_digit") in {"on","off"}:
        options["check_digit"] = ("none" if options["check_digit"]=="off" else
                                 "mod43" if code_type in {"code39","code39extended"} else "mod10")
    linear_height_types = {"code128","gs1_128","code39","code39extended","code93","code11",
                           "codabar","itf","industrial2of5","standard2of5","iata2of5","datalogic2of5",
                           "msi","plessey","telepen","telepennumeric","hibc128","hibc39","bc412"}
    automatic_height = code_type in linear_height_types and not options.get("bar_height")
    if automatic_height:
        options["bar_height"] = available_height/max(1,configured)
    source = encode_barcode_image(code_type,sanitize_barcode(value),options)
    if configured:
        scale = 1
    else:
        scale = width//source.width
        if not automatic_height:
            scale = min(scale,available_height//source.height)
        if scale >= 1 and automatic_height:
            options["bar_height"] = max(1,available_height//scale)
            source = encode_barcode_image(code_type,sanitize_barcode(value),options)
    if scale < 1 or source.width*scale > width or source.height*scale > available_height:
        raise ValueError(f"바코드에 필요한 최소 크기는 {source.width}×{source.height+hri_height}도트입니다. "
                         "개체를 키우거나 모듈·행·열 설정을 조정하세요. 자동 축소하지 않습니다.")
    symbol = source.resize((source.width*scale,source.height*scale),Image.Resampling.NEAREST).convert("1")
    image = Image.new("1",(max(1,width),max(1,height)),1)
    image.paste(symbol,((width-symbol.width)//2,(available_height-symbol.height)//2))
    if hri_height:
        if bbox[2]-bbox[0] > width-2:
            raise ValueError("표시문자가 개체 폭을 넘습니다. 개체를 키우거나 표시문자를 끄세요.")
        ImageDraw.Draw(image).text(((width-(bbox[2]-bbox[0]))//2-bbox[0],height-hri_height-bbox[1]+2),
                                  display_value,font=hri_font,fill=0)
    image.info.update(source.info)
    image.info["module_dots"] = int(source.info.get("module_dots",1))*scale
    image.info["hri_value"] = display_value
    sx, sy = (width-symbol.width)//2, (available_height-symbol.height)//2
    image.info["symbol_bounds"] = (sx, sy, sx+symbol.width, sy+symbol.height)
    dpi = int(element.get("_render_dpi", 203))
    image.info["actual_symbol_mm"] = (symbol.width*25.4/dpi, symbol.height*25.4/dpi)
    return image


def _render_qr_code_image(value: str, width: int, height: int, element: dict[str, object]) -> Image.Image:
    return _render_engine_barcode_box("qr",value,width,height,element)


def _gs1_hri_lines(value: str) -> list[str]:
    payload = build_gs1(parse_gs1(value))
    return [f"({item.ai}){item.value}" for item in payload.elements]


def _gs1_hri_packed_lines(groups: list[str], max_width: int, measure) -> list[str]:
    lines: list[str] = []
    current = ""
    for group in groups:
        candidate = current + group
        if current and measure(candidate) > max_width:
            lines.append(current)
            current = group
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _render_gs1_datamatrix_image(value: str, width: int, height: int, element: dict[str, object]) -> Image.Image:
    """Place intact AI groups beside an integer-scaled symbol with quiet zones."""
    groups = _gs1_hri_lines(value)
    options = dict(_barcode_options(element))
    source = encode_barcode_image("gs1_datamatrix", value, options)
    probe = ImageDraw.Draw(Image.new("1", (1, 1), 1))
    font_name = str(element.get("font_name") or "Consolas")
    gap = 8
    for size in range(max(8, min(32, round(height / 3.4))), 7, -1):
        font = _load_font(size, font_name)
        def measure(text):
            box = probe.textbbox((0, 0), text, font=font)
            return box[2] - box[0]
        lines = _gs1_hri_packed_lines(groups, max(1, round(width * 0.62)), measure)
        boxes = [probe.textbbox((0, 0), line, font=font) for line in lines]
        text_width = max(box[2] - box[0] for box in boxes)
        line_height = max(box[3] - box[1] for box in boxes) + 4
        symbol_width = width - text_width - gap
        scale = 1 if options.get("cell_size") else min(symbol_width // source.width, height // source.height)
        minimum_scale = 1 if options.get("cell_size") else 2
        if scale >= minimum_scale and source.width * scale <= symbol_width and source.height * scale <= height and line_height * len(lines) <= height:
            break
    else:
        raise ValueError("GS1 데이터 표시와 바코드를 함께 넣을 공간이 부족합니다. 개체를 키우거나 데이터 표시를 끄세요. 값은 자동으로 잘라내지 않습니다.")
    symbol = source.resize((source.width * scale, source.height * scale), Image.Resampling.NEAREST).convert("1")
    image = Image.new("1", (width, height), 1)
    symbol_x, symbol_y = (symbol_width - symbol.width) // 2, (height - symbol.height) // 2
    image.paste(symbol, (symbol_x, symbol_y))
    draw = ImageDraw.Draw(image)
    top = (height - line_height * len(lines)) // 2
    for index, (line, box) in enumerate(zip(lines, boxes)):
        draw.text((symbol_width + gap - box[0], top + index * line_height - box[1]), line, font=font, fill=0)
    image.info.update(module_dots=int(source.info.get("module_dots", 1)) * scale,
                      hri_lines=lines, hri_layout="right", symbol_bounds=(symbol_x, symbol_y, symbol_x + symbol.width, symbol_y + symbol.height))
    return image


def _render_2d_barcode_image(code_type: str, value: str, width: int, height: int, element: dict[str, object]) -> Image.Image:
    return _render_engine_barcode_box(code_type,value,width,height,element)


def _render_zxing_2d_barcode_image(code_type: str, value: str, width: int, height: int) -> Image.Image:
    return _render_engine_barcode_box(code_type,value,width,height,{"barcode_options":{"human_readable":False}})


def _zxing_image_to_pil(source: zxingcpp.Image) -> Image.Image:
    shape = source.shape
    data = bytes(memoryview(source))
    if len(shape) == 2:
        height, width = shape
        image = Image.frombuffer("L", (width, height), data, "raw", "L", 0, 1)
    elif len(shape) == 3 and shape[2] == 3:
        height, width, _channels = shape
        image = Image.frombuffer("RGB", (width, height), data, "raw", "RGB", 0, 1).convert("L")
    else:
        raise ValueError("Unsupported zxing image format.")
    return image.point(lambda pixel: 0 if pixel < 128 else 255).convert("1")


def _fit_barcode_source_to_box(source: Image.Image, width: int, height: int) -> Image.Image:
    image_width = max(1, width)
    image_height = max(1, height)
    image = Image.new("1", (image_width, image_height), 1)
    source_width, source_height = source.size
    scale = min(image_width / max(1, source_width), image_height / max(1, source_height))
    target_width = max(1, min(image_width, round(source_width * scale)))
    target_height = max(1, min(image_height, round(source_height * scale)))
    resized = source.resize((target_width, target_height), Image.Resampling.NEAREST)
    paste_x = max(0, (image_width - target_width) // 2)
    paste_y = max(0, (image_height - target_height) // 2)
    image.paste(resized, (paste_x, paste_y))
    return image


def _barcode_image_to_transparent_rgba(image: Image.Image) -> Image.Image:
    gray = image.convert("L")
    alpha = gray.point(lambda pixel: 0 if pixel >= 250 else 255)
    rgba = Image.new("RGBA", image.size, (17, 24, 32, 255))
    rgba.putalpha(alpha)
    return rgba


def _render_1d_barcode_image(code_type: str, value: str, width: int, height: int, element: dict[str, object]) -> Image.Image:
    if code_type in {"ean13","ean8","upca"}:
        options = _barcode_options(element)
        encode_barcode_image(code_type, value, options)
        specs = option_definitions(code_type)
        custom_keys = {"module_width", "quiet_zone", "human_readable", "check_digit"}
        if any(key not in custom_keys and options.get(key, spec["default"]) != spec["default"] for key, spec in specs.items()):
            return _render_engine_barcode_box(code_type, value, width, height, element)
        # Preserve the established outside digit/guard bar typography. Horizontal
        # modules in this renderer are integer dots; required checks cannot be disabled.
        return _render_ean_upc_image(code_type,value,width,height,element)
    return _render_engine_barcode_box(code_type,value,width,height,element)


def _render_ean_upc_image(code_type: str, value: str, width: int, height: int, element: dict[str, object]) -> Image.Image:
    if code_type == "ean13":
        display_value = _normalize_numeric_with_checksum(value, 12, 13, "EAN-13")
        bits = _ean13_bits(display_value)
        guard_ranges = ((0, 3), (45, 50), (92, 95))
    elif code_type == "ean8":
        display_value = _normalize_numeric_with_checksum(value, 7, 8, "EAN-8")
        bits = _ean8_bits(display_value)
        guard_ranges = ((0, 3), (31, 36), (64, 67))
    else:
        display_value = _normalize_numeric_with_checksum(value, 11, 12, "UPC-A")
        bits = _upca_bits(display_value)
        guard_ranges = ((0, 3), (45, 50), (92, 95))

    image = Image.new("1", (max(1, width), max(1, height)), 1)
    draw = ImageDraw.Draw(image)
    padding = max(1, min(6, round(min(width, height) * 0.035)))
    quiet_zone = _barcode_option_int(element, "quiet_zone", 10, 0, 40)
    hri_enabled = _barcode_option_bool(element, "human_readable", True)
    text_height = 0
    if hri_enabled and height >= 24:
        font = _load_font(max(8, min(22, round(height * 0.17))), str(element.get("font_name") or "Consolas"))
        bbox = draw.textbbox((0, 0), display_value, font=font)
        text_height = min(max(12, bbox[3] - bbox[1] + 6), max(12, height // 3))

    bar_height = max(8, height - (padding * 2) - text_height)
    guard_extension = min(max(4, text_height // 2), max(4, height - padding - bar_height)) if text_height else 0
    guard_height = min(height - padding, bar_height + guard_extension)
    module_count = len(bits)
    available_width = max(1, width - (padding * 2))
    configured_module = _barcode_option_int(element, "module_width", 0, 0, 12)
    quiet_zone = max(10,quiet_zone)
    source_width = module_count + quiet_zone*2
    scale = configured_module or available_width//source_width
    if scale < 1 or source_width*scale > available_width:
        raise ValueError(f"바코드에 필요한 최소 폭은 {source_width*max(1,configured_module)}도트입니다. 개체 폭을 늘리세요.")
    target_width = source_width*scale
    # Resolve the odd leftover dot once. Rounding half-dot edges separately
    # merges bars at one dot per module and distorts wider odd scales.
    bar_left = padding + (available_width - target_width) // 2 + quiet_zone * scale
    top = padding

    for index, bit in enumerate(bits):
        if bit != "1":
            continue
        x1 = bar_left + (index * scale)
        x2 = bar_left + ((index + 1) * scale)
        is_guard = any(start <= index < end for start, end in guard_ranges)
        y2 = top + (guard_height if is_guard else bar_height)
        draw.rectangle((x1, top, x2 - 1, y2), fill=0)

    if hri_enabled and text_height:
        text_y = min(height - text_height + 1, top + bar_height + 2)
        if code_type == "ean13":
            _draw_centered_hri(draw, display_value[0], bar_left - (7 * scale), text_y, font)
            _draw_centered_hri(draw, display_value[1:7], bar_left + (24 * scale), text_y, font)
            _draw_centered_hri(draw, display_value[7:], bar_left + (72 * scale), text_y, font)
        elif code_type == "ean8":
            _draw_centered_hri(draw, display_value[:4], bar_left + (17 * scale), text_y, font)
            _draw_centered_hri(draw, display_value[4:], bar_left + (50 * scale), text_y, font)
        else:
            _draw_centered_hri(draw, display_value[0], bar_left - (6 * scale), text_y, font)
            _draw_centered_hri(draw, display_value[1:6], bar_left + (24 * scale), text_y, font)
            _draw_centered_hri(draw, display_value[6:11], bar_left + (72 * scale), text_y, font)
            _draw_centered_hri(draw, display_value[11], bar_left + (101 * scale), text_y, font)
    return image


def _draw_centered_hri(draw: ImageDraw.ImageDraw, text: str, center_x: float, y: float, font: ImageFont.ImageFont) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    width = bbox[2] - bbox[0]
    draw.text((round(center_x - (width / 2) - bbox[0]), round(y - bbox[1])), text, fill=0, font=font)


def _one_d_barcode_modules(code_type: str, value: str, element: dict[str, object]) -> tuple[list[int], str]:
    if code_type in {"code128", "gs1_128"}:
        clean = _clean_code128_value(value, gs1=code_type == "gs1_128")
        display = build_gs1(parse_gs1(value)).hri if code_type == "gs1_128" else clean
        return _code128_module_widths(clean, gs1=code_type == "gs1_128"), display
    if code_type == "code39":
        clean = _clean_code39_value(value)
        if _barcode_check_mode(element) == "on":
            clean += _code39_check_digit(clean)
        return _code39_module_widths(clean, _barcode_option_float(element, "wide_ratio", 2.5, 2.0, 4.0)), clean
    if code_type == "ean13":
        clean = _normalize_numeric_with_checksum(value, 12, 13, "EAN-13")
        return _runs_from_bits(_ean13_bits(clean)), clean
    if code_type == "ean8":
        clean = _normalize_numeric_with_checksum(value, 7, 8, "EAN-8")
        return _runs_from_bits(_ean8_bits(clean)), clean
    if code_type == "upca":
        clean = _normalize_numeric_with_checksum(value, 11, 12, "UPC-A")
        return _runs_from_bits(_ean13_bits("0" + clean)), clean
    if code_type == "itf":
        clean = _numeric_only(value)
        if _barcode_check_mode(element) == "on":
            clean += _ean_checksum(clean)
        if len(clean) % 2:
            raise ValueError("ITF는 짝수 자리 숫자가 필요합니다.")
        return _itf_module_widths(clean, _barcode_option_float(element, "wide_ratio", 2.5, 2.0, 4.0)), clean
    if code_type == "codabar":
        clean = _clean_codabar_value(value)
        return _codabar_module_widths(clean, _barcode_option_float(element, "wide_ratio", 2.5, 2.0, 4.0)), clean
    if code_type == "pharmacode":
        number = int(_numeric_only(value))
        if number < 3 or number > 131070:
            raise ValueError("Pharmacode는 3부터 131070까지 가능합니다.")
        return _pharmacode_module_widths(number), str(number)
    raise ValueError(f"{BARCODE_TYPES.get(code_type, code_type)}는 현재 실제 인코딩을 지원하지 않습니다.")


def _clean_code128_value(value: str, *, gs1: bool = False) -> str:
    text = sanitize_barcode(value)
    if gs1:
        from .gs1 import build_gs1, parse_gs1
        return build_gs1(parse_gs1(text)).payload
    if any(not 32 <= ord(char) <= 127 for char in text):
        raise ValueError("Code 128 값은 ASCII 문자여야 합니다. Unicode 데이터는 QR 또는 Data Matrix를 사용하세요.")
    return text


def _clean_code39_value(value: str) -> str:
    clean = sanitize_barcode(value)
    if any(char not in _CODE39_CHARS for char in clean):
        raise ValueError("Code 39는 대문자·숫자와 - . 공백 $ / + %만 사용할 수 있습니다. Full ASCII 형식을 선택하세요.")
    return clean


def _clean_codabar_value(value: str) -> str:
    clean = sanitize_barcode(value)
    if any(char not in _CODABAR_PATTERNS for char in clean):
        raise ValueError("Codabar에 허용되지 않는 문자가 있습니다.")
    starts = {"A", "B", "C", "D"}
    if clean[0] not in starts:
        clean = "A" + clean
    if clean[-1] not in starts:
        clean = clean + "A"
    return clean


def _numeric_only(value: str) -> str:
    digits = sanitize_barcode(value)
    if any(char not in "0123456789" for char in digits):
        raise ValueError("숫자 바코드는 ASCII 숫자만 사용할 수 있습니다. 원문을 확인하세요.")
    return digits


def _normalize_numeric_with_checksum(value: str, body_length: int, total_length: int, label: str) -> str:
    digits = _numeric_only(value)
    if len(digits) == body_length:
        return digits + _ean_checksum(digits)
    if len(digits) == total_length:
        expected = _ean_checksum(digits[:-1])
        if digits[-1] != expected:
            raise ValueError(f"{label} 체크디지트가 맞지 않습니다. 예상값: {expected}")
        return digits
    raise ValueError(f"{label}는 {body_length}자리 또는 {total_length}자리 숫자가 필요합니다.")


def _ean_checksum(body: str) -> str:
    total = 0
    for index, digit in enumerate(reversed(body)):
        total += int(digit) * (3 if index % 2 == 0 else 1)
    return str((10 - (total % 10)) % 10)


def _code39_check_digit(value: str) -> str:
    total = sum(_CODE39_CHARS.index(char) for char in value)
    return _CODE39_CHARS[total % 43]


def _code39_module_widths(value: str, wide_ratio: float) -> list[int]:
    modules: list[int] = []
    wide = max(2, round(wide_ratio))
    encoded = "*" + value + "*"
    for char_index, char in enumerate(encoded):
        pattern = _CODE39_PATTERNS[char]
        modules.extend(wide if part == "w" else 1 for part in pattern)
        if char_index < len(encoded) - 1:
            modules.append(1)
    return modules


def _itf_module_widths(value: str, wide_ratio: float) -> list[int]:
    wide = max(2, round(wide_ratio))
    modules: list[int] = [1, 1, 1, 1]
    for index in range(0, len(value), 2):
        bars = _ITF_PATTERNS[value[index]]
        spaces = _ITF_PATTERNS[value[index + 1]]
        for bar, space in zip(bars, spaces):
            modules.append(wide if bar == "w" else 1)
            modules.append(wide if space == "w" else 1)
    modules.extend([wide, 1, 1])
    return modules


def _codabar_module_widths(value: str, wide_ratio: float) -> list[int]:
    wide = max(2, round(wide_ratio))
    modules: list[int] = []
    for char_index, char in enumerate(value):
        modules.extend(wide if part == "w" else 1 for part in _CODABAR_PATTERNS[char])
        if char_index < len(value) - 1:
            modules.append(1)
    return modules


def _pharmacode_module_widths(value: int) -> list[int]:
    bars: list[int] = []
    number = value
    while number > 0:
        if number % 2:
            bars.append(1)
            number = (number - 1) // 2
        else:
            bars.append(3)
            number = (number - 2) // 2
    modules: list[int] = []
    for index, bar in enumerate(reversed(bars)):
        modules.append(bar)
        if index < len(bars) - 1:
            modules.append(1)
    return modules


def _ean13_bits(value: str) -> str:
    parity = _EAN13_PARITY[value[0]]
    left = "".join((_EAN_L if mode == "L" else _EAN_G)[digit] for mode, digit in zip(parity, value[1:7]))
    right = "".join(_EAN_R[digit] for digit in value[7:])
    return "101" + left + "01010" + right + "101"


def _ean8_bits(value: str) -> str:
    left = "".join(_EAN_L[digit] for digit in value[:4])
    right = "".join(_EAN_R[digit] for digit in value[4:])
    return "101" + left + "01010" + right + "101"


def _upca_bits(value: str) -> str:
    left = "".join(_EAN_L[digit] for digit in value[:6])
    right = "".join(_EAN_R[digit] for digit in value[6:])
    return "101" + left + "01010" + right + "101"


def _runs_from_bits(bits: str) -> list[int]:
    runs: list[int] = []
    current = bits[0]
    count = 0
    for bit in bits:
        if bit == current:
            count += 1
        else:
            runs.append(count)
            current = bit
            count = 1
    runs.append(count)
    return runs


def _render_code128_image(value: str, width: int, height: int) -> Image.Image:
    modules = _code128_module_widths(value)
    quiet_zone = 10
    source_width = max(1, sum(modules) + (quiet_zone * 2))
    source = Image.new("1", (source_width, max(1, height)), 1)
    draw = ImageDraw.Draw(source)
    cursor = quiet_zone
    black = True
    for module_width in modules:
        if black:
            draw.rectangle((cursor, 0, cursor + module_width - 1, height), fill=0)
        cursor += module_width
        black = not black
    return source.resize((max(1, width), max(1, height)), Image.Resampling.NEAREST)


def _code128_module_widths(value: str, *, gs1: bool = False) -> list[int]:
    codes = [104]
    if gs1:
        codes.append(102)
    for char in value:
        if gs1 and char == "\x1d":
            codes.append(102)
            continue
        code = ord(char) - 32
        if code < 0 or code > 95:
            raise ValueError("Code 128 인코딩에서 허용되지 않는 문자입니다.")
        codes.append(code)
    checksum = 104
    for index, code in enumerate(codes[1:], start=1):
        checksum += code * index
    codes.append(checksum % 103)
    codes.append(106)
    modules: list[int] = []
    for code in codes:
        modules.extend(int(width) for width in _CODE128_PATTERNS[code])
    return modules


def _design_analysis_counts(elements: list[dict[str, object]]) -> dict[str, int]:
    return {
        "table": sum(1 for element in elements if str(element.get("type")) == "table"),
        "line": sum(1 for element in elements if str(element.get("type")) == "line"),
        "box": sum(1 for element in elements if str(element.get("type")) == "box"),
        "text": sum(1 for element in elements if str(element.get("type")) in TEXT_ELEMENT_TYPES),
        "barcode": sum(1 for element in elements if _is_code_element(element)),
    }


def _render_elements_preview(label: dict[str, object], elements: list[dict[str, object]], base_dir: Path) -> Image.Image:
    app = LabelDesignerApp.__new__(LabelDesignerApp)
    app.base_dir = base_dir
    app.template = {"version": 1, "label": label, "elements": elements}
    app.elements = elements
    app.preview_row = _empty_row()
    return LabelDesignerApp.render_preview_image(app)


def _run_design_analysis_cli(args: argparse.Namespace, base_dir: Path) -> int:
    source = Path(args.analyze_design).resolve()
    if not source.exists():
        raise FileNotFoundError(f"도안 파일을 찾을 수 없습니다: {source}")
    config_template = default_template_from_config(base_dir / "config.ini")
    label = dict(config_template["label"])  # type: ignore[index]
    if args.label_width_mm is not None:
        label["width_mm"] = _normalize_label_mm(args.label_width_mm, DEFAULT_LABEL_WIDTH_MM)
    if args.label_height_mm is not None:
        label["height_mm"] = _normalize_label_mm(args.label_height_mm, DEFAULT_LABEL_HEIGHT_MM)
    image = _open_design_image(source)
    language = getattr(args, "ocr_language", DEFAULT_OCR_LANGUAGE)
    with ml.session(image, base_dir, language) as language:
        elements = _design_template_elements_from_image(image, label, base_dir=base_dir)
    for element in elements:
        element.pop("_retry", None)
    payload = {
        "ocr_language": language,
        "source": str(source),
        "base_dir": str(base_dir),
        "label": label,
        "ocr_engine": str(_resolve_tesseract_executable(base_dir) or ""),
        "counts": _design_analysis_counts(elements),
        "elements": elements,
    }
    if args.analysis_json:
        target = Path(args.analysis_json).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    if args.analysis_preview:
        preview_path = Path(args.analysis_preview).resolve()
        preview_path.parent.mkdir(parents=True, exist_ok=True)
        _render_elements_preview(label, elements, base_dir).save(preview_path)
    return 0


def _resolve_initial_document(source: Path | None, base_dir: Path, *, print_requested: bool = False) -> tuple[Path | None, dict[str, object] | None]:
    if source is not None and source.suffix.lower() in DIRECT_FORMATS and print_requested:
        raise ValueError(f"{DIRECT_FORMATS[source.suffix.lower()]} 도안은 먼저 열고 문자와 배치를 확인한 뒤 인쇄하세요.")
    if source is None or not is_project_file(source):
        return source, None
    if print_requested:
        raise ValueError("이동 프로젝트는 바로 인쇄할 수 없습니다. 먼저 가져온 뒤 엑셀·글꼴·프린터를 확인하세요.")
    label_path, profile = import_portable_project(source, base_dir)
    return label_path, profile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Visual label template designer.")
    parser.add_argument("label_file", nargs="?", help="Saved .cllabel/.gblabel/.json, supported .btw/.lafx or .clproject/.gbproject file")
    parser.add_argument("--import-project", type=Path, help="Import a portable .clproject or legacy .gbproject")
    association_group = parser.add_mutually_exclusive_group()
    association_group.add_argument("--register-file-associations", action="store_true", help="Register document/project icons and safe open commands without displaying the GUI")
    association_group.add_argument("--restore-file-associations", type=Path, help="Restore this application's registration snapshot")
    parser.add_argument("--base-dir", default=None, help="Folder containing config.ini and barcode_db.xlsx")
    parser.add_argument("--print", dest="print_on_open", action="store_true", help="Open the label file and show the print flow")
    parser.add_argument("--smoke-test", action="store_true", help="Load template and data source without showing the UI")
    parser.add_argument("--ui-smoke-test", action="store_true", help="Create the Tk UI once and exit without printing")
    parser.add_argument("--workflow-smoke-test", type=Path, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--analyze-design", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--ocr-language", choices=("auto", *OCR_LANGUAGE_OPTIONS.values()),
                        default=DEFAULT_OCR_LANGUAGE, help=argparse.SUPPRESS)
    parser.add_argument("--label-width-mm", type=float, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--label-height-mm", type=float, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--analysis-json", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--analysis-preview", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.workflow_smoke_test is not None:
        if args.print_on_open or args.label_file or args.import_project or args.register_file_associations or args.restore_file_associations:
            parser.error("워크플로 검증은 파일 열기·등록·실제 인쇄와 함께 실행할 수 없습니다.")
        from .workflow_probe import run_workflow_probe
        return run_workflow_probe(args.workflow_smoke_test.resolve())
    if args.register_file_associations or args.restore_file_associations:
        if args.label_file or args.import_project or args.print_on_open:
            parser.error("파일 연결 등록/복원은 도안 열기 또는 인쇄와 함께 실행할 수 없습니다.")
        if args.restore_file_associations:
            result = restore_file_association(args.restore_file_associations)
        else:
            result = ensure_label_file_association(executable_dir() / "라벨디자이너.exe")
        if not result.registered:
            print(result.error, file=sys.stderr)
            return 1
        print("채움랩 파일 연결 복원 완료" if args.restore_file_associations else "채움랩 도안·프로젝트 파일 연결 등록 완료")
        if result.rollback_path:
            print(f"복원 기록: {result.rollback_path}")
        return 0
    # The parallel test executable must not take over an installed designer's associations.
    portable = getattr(sys, "frozen", False) and Path(sys.executable).name.casefold() in ("chaeumlab-btw.exe", "chaeumlab-direct.exe", "chaeumlab-rc2.1.exe", "chaeumlab-rc2.2.exe")
    if (args.smoke_test or portable) and not args.base_dir:
        base_dir = executable_dir()
    else:
        base_dir = Path(args.base_dir).resolve() if args.base_dir else app_base_dir()
    label_file = Path(args.label_file).resolve() if args.label_file else None
    if args.import_project:
        if label_file is not None:
            parser.error("프로젝트 파일과 라벨 파일을 동시에 지정할 수 없습니다.")
        label_file = args.import_project.resolve()
        if not is_project_file(label_file):
            parser.error("프로젝트 확장자는 .clproject 또는 .gbproject여야 합니다.")
    if args.analyze_design:
        return _run_design_analysis_cli(args, base_dir)
    if args.print_on_open and label_file is None:
        parser.error("--print requires a label_file")
    try:
        label_file, project_profile = _resolve_initial_document(label_file, base_dir, print_requested=args.print_on_open)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.smoke_test:
        if label_file is not None:
            _load_editor_document(label_file)
        else:
            template_dir = base_dir / "templates"
            template_dir.mkdir(parents=True, exist_ok=True)
            template_path = template_dir / "default_label.json"
            ensure_blank_default_template(template_path, base_dir / "config.ini")
            load_template_file(template_path)
        try:
            load_db_rows(base_dir / "barcode_db.xlsx")
        except Exception:
            pass
        return 0
    if args.ui_smoke_test:
        # UI smoke tests must only construct the window. File association is
        # an operating-system registration step and can wait on Explorer.
        app = LabelDesignerApp(
            base_dir,
            initial_template_path=label_file,
            print_on_open=False,
            register_file_association=False,
        )
        try:
            app.update_idletasks()
            if label_file is not None and app._initial_template_error:
                raise ValueError(app._initial_template_error)
            if label_file and label_file.suffix.lower() in DIRECT_FORMATS:
                if not app.elements or app.template_path.resolve() != label_file.resolve():
                    raise ValueError("편집할 도안이 열리지 않았습니다.")
            app.open_printer_settings()
            app.update_idletasks()
        finally:
            app.destroy()
        return 0
    app = LabelDesignerApp(base_dir, initial_template_path=label_file, print_on_open=args.print_on_open,
                           register_file_association=not portable)
    if project_profile is not None:
        app.status_var.set("프로젝트 가져오기 완료 · 상품 엑셀 재연결 필요")
        source_name = str(project_profile.get("file_name", "")).strip()
        app._initial_template_notice = "라벨과 이미지를 가져왔습니다. 상품 엑셀·글꼴·프린터를 확인한 뒤 첫 장을 출력하세요."
        if source_name:
            app._initial_template_notice += f"\n이전에 연결한 엑셀: {source_name}"
        app.after(350, app._show_initial_template_notice)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
