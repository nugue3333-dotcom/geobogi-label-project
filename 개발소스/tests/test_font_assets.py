from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from barcode_label_automation.font_assets import (
    APP_FONT_FAMILY,
    APP_FONT_RELATIVE_PATH,
    APP_FONT_SHA256,
    bundled_font_path,
    register_bundled_font,
)
from barcode_label_automation.label_designer_app import DEFAULT_FONT_NAME, _load_font
from barcode_label_automation.release_manifest import MANIFEST_FILES
from barcode_label_automation.ui_tokens import TYPOGRAPHY, UI_FONT_FAMILY


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_noto_font_asset_matches_upstream_file() -> None:
    path = PROJECT_ROOT / APP_FONT_RELATIVE_PATH

    assert path.is_file()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == APP_FONT_SHA256
    assert bundled_font_path(base_dir=PROJECT_ROOT) == path


def test_interface_font_is_separate_from_label_print_font() -> None:
    assert UI_FONT_FAMILY == "Malgun Gothic"
    assert TYPOGRAPHY.page_title[0] == UI_FONT_FAMILY
    assert TYPOGRAPHY.section_title[0] == UI_FONT_FAMILY
    assert TYPOGRAPHY.body[0] == UI_FONT_FAMILY
    assert TYPOGRAPHY.caption[0] == UI_FONT_FAMILY
    assert TYPOGRAPHY.table_text[0] == UI_FONT_FAMILY
    assert TYPOGRAPHY.button_text[0] == UI_FONT_FAMILY
    assert DEFAULT_FONT_NAME == APP_FONT_FAMILY


@pytest.mark.skipif(os.name != "nt", reason="Windows GDI font registration")
def test_bundled_font_registers_and_strictly_loads_for_label_rendering() -> None:
    assert register_bundled_font(base_dir=PROJECT_ROOT)
    assert _load_font(14, APP_FONT_FAMILY).getname()[0] == "Noto Sans CJK KR"


def test_three_gui_specs_bundle_font_assets() -> None:
    for spec_name in ("label_designer.spec", "label_manager.spec", "printer_settings.spec"):
        source = (PROJECT_ROOT / spec_name).read_text(encoding="utf-8")
        assert 'collect_data_tree("assets/fonts", "assets/fonts")' in source
        assert "+ font_datas" in source


def test_customer_manifest_and_first_run_include_font_installation() -> None:
    manifest_paths = {item.path.replace("\\", "/") for item in MANIFEST_FILES}
    assert APP_FONT_RELATIVE_PATH.as_posix() in manifest_paths
    assert "assets/fonts/OFL.txt" in manifest_paths
    assert "assets/fonts/README.txt" in manifest_paths
    assert "scripts/install_chaeumlab_font.ps1" in manifest_paths

    first_run = (PROJECT_ROOT / "처음실행_점검.cmd").read_text(encoding="utf-8")
    installer = (PROJECT_ROOT / "00_install_trusted_location.cmd").read_text(encoding="utf-8")
    assert "install_chaeumlab_font.ps1" in first_run
    assert "install_chaeumlab_font.ps1" in installer


@pytest.mark.parametrize("alias", ["머니그라피TTF Rounded", "MoneygraphyTTF Rounded", "Moneygraphy-Rounded"])
def test_legacy_document_keeps_font_name_but_renders_with_available_default(tmp_path, monkeypatch, alias):
    import json
    from barcode_label_automation import label_designer_app as designer

    face = designer.FontFace(PROJECT_ROOT / APP_FONT_RELATIVE_PATH, 0)
    monkeypatch.setattr(designer, "_font_registry", lambda: {APP_FONT_FAMILY: face})
    element = designer._element("text", "라벨 ABC Привет 日本 中文", 0, 0, 40, 10, font_name=alias)
    saved = tmp_path / "legacy.cllabel"
    saved.write_text(json.dumps({"label": {"width_mm": 50, "height_mm": 30}, "elements": [element]}), encoding="utf-8")
    original = saved.read_bytes()
    doc = designer.load_template_file(saved)
    name = doc["elements"][0]["font_name"]
    assert name == alias
    font = designer._load_font(20, name)
    assert font.getname()[0] == APP_FONT_FAMILY
    assert all(bytes(font.getmask(c)) != bytes(font.getmask("\U0010ffff")) for c in "라AП日中")
    assert saved.read_bytes() == original


def test_separately_installed_original_and_explicit_fonts_win(monkeypatch):
    from barcode_label_automation import label_designer_app as designer

    names = ["MoneygraphyTTF Rounded", APP_FONT_FAMILY, "Customer Gothic"]
    monkeypatch.setattr(designer, "_font_registry", lambda: dict.fromkeys(names))
    assert designer._font_key("머니그라피TTF Rounded") == names[0]
    assert designer._font_key("Customer Gothic") == names[2]
    with pytest.raises(ValueError, match="Missing Explicit Font"):
        designer._load_font(12, "Missing Explicit Font")
