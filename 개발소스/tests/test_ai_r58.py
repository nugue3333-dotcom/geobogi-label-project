"""R5.8 offline device-specific measurement, layout-order and scanner checks."""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import sys
import time

from PIL import Image, ImageDraw, ImageOps
import pytest

import start_r5
from barcode_label_automation import ai_device as dev
from barcode_label_automation import ai_device_ui as dev_ui
from barcode_label_automation import ai_field as field
from barcode_label_automation.barcode_engine import render_barcode
from scripts import check_ai_samples as checks


def _valid_profile(**overrides) -> dev.DeviceProfile:
    base = dict(
        brand="bixolon",
        model_tag="SLCS-TT",
        language="slcs",
        dpi=300,
        print_method="thermal_transfer",
        ribbon_type="wax_resin",
        media_type="gap",
        media_tag="ART-100",
        target_width_mm=100.0,
        target_height_mm=100.0,
        gap_mm=3.0,
        speed=4,
        density=12,
        media_handling="tear_off",
        connection="usb",
        scanner_mode="keyboard_wedge",
        tolerance_mm=1.0,
    )
    base.update(overrides)
    return dev.DeviceProfile(**base)


def test_r58_diagnostics_and_device_self_check(tmp_path, monkeypatch):
    monkeypatch.setattr(start_r5, "local_dir", lambda: tmp_path)
    start_r5.report("passed", "Complete", ["Field", "Device"])
    record, = tmp_path.rglob("R58_*.json")
    payload = json.loads(record.read_text(encoding="utf-8"))
    assert payload["version"] == "5.8" and payload["passed"] == ["Field", "Device"]

    work_dir = tmp_path / "self_check"
    work_dir.mkdir()
    assert dev.self_check(work_dir)
    assert not list(work_dir.iterdir())


@pytest.mark.parametrize(
    "brand,lang,handling",
    [
        ("bixolon", "slcs", "cutter"),
        ("tsc", "tspl", "peeler"),
        ("zebra", "zpl", "cutter"),
        ("sewoo", "zpl", "tear_off"),
    ],
)
def test_supported_brand_profiles_roundtrip(tmp_path, brand, lang, handling):
    prof = _valid_profile(brand=brand, language=lang, media_handling=handling)
    saved = dev.save_profile(tmp_path, prof)
    reloaded = dev.load_profile(tmp_path)
    assert saved == reloaded
    assert dev.BRAND_LABELS[brand] in dev_ui.profile_summary(reloaded)


@pytest.mark.parametrize(
    "overrides",
    [
        {"dpi": 200},
        {"dpi": 600},
        {"dpi": True},
        {"brand": "sewoo", "language": "zpl", "media_handling": "cutter"},
        {"brand": "sewoo", "language": "zpl", "media_handling": "peeler"},
        {"brand": "bixolon", "language": "zpl"},
        {"brand": "tsc", "language": "slcs"},
        {"print_method": "thermal_transfer", "ribbon_type": "none"},
        {"print_method": "direct_thermal", "ribbon_type": "wax"},
        {"media_type": "continuous", "gap_mm": 3.0},
        {"tolerance_mm": 2.5},
        {"tolerance_mm": 0.05},
        {"model_tag": ""},
        {"model_tag": "C:\\Users\\secret"},
        {"model_tag": "/home/private/label"},
        {"model_tag": "192.168.0.50"},
        {"model_tag": "user@example.com"},
        {"model_tag": "AIzaSyA12345678901234567890"},
        {"media_tag": "8801234567890"},
    ],
)
def test_invalid_or_identifying_profiles_rejected(tmp_path, overrides):
    with pytest.raises(ValueError):
        dev.save_profile(tmp_path, _valid_profile(**overrides))
    assert not (tmp_path / dev.PROFILE_FILE).exists()


def _compose_two_codes(a_text: str, b_text: str, *, horizontal: bool = False) -> Image.Image:
    bar_a = render_barcode("code128", a_text).convert("L")
    bar_b = render_barcode("code128", b_text).convert("L")
    if horizontal:
        canvas = Image.new("L", (bar_a.width + bar_b.width + 120, max(bar_a.height, bar_b.height) + 80), 255)
        canvas.paste(bar_a, (30, 40))
        canvas.paste(bar_b, (70 + bar_a.width, 40))
    else:
        canvas = Image.new("L", (max(bar_a.width, bar_b.width) + 80, bar_a.height + bar_b.height + 120), 255)
        canvas.paste(bar_a, (40, 25))
        canvas.paste(bar_b, (40, 75 + bar_a.height))
    return canvas


@pytest.mark.parametrize("horizontal", [False, True])
def test_barcode_position_swap_rejected_while_identical_repeats_pass(tmp_path, horizontal):
    for side in field.SIDES:
        (tmp_path / side).mkdir()

    orig_ab = _compose_two_codes("LOT-001", "LOT-002", horizontal=horizontal)
    orig_cd = _compose_two_codes("LOT-101", "LOT-102", horizontal=horizontal)
    swap_dc = _compose_two_codes("LOT-102", "LOT-101", horizontal=horizontal)
    same_aa = _compose_two_codes("000777", "000777", horizontal=horizontal)

    orig_ab.save(tmp_path / "original/01.png")
    ImageOps.expand(orig_ab, border=16, fill=255).save(tmp_path / "rescan/01.png")
    field.set_count(tmp_path, 1, 2)

    orig_cd.save(tmp_path / "original/02.png")
    ImageOps.expand(swap_dc, border=12, fill=255).save(tmp_path / "rescan/02.png")
    field.set_count(tmp_path, 2, 2)

    same_aa.save(tmp_path / "original/03.png")
    ImageOps.expand(same_aa, border=20, fill=255).save(tmp_path / "rescan/03.png")
    field.set_count(tmp_path, 3, 2)

    rows = field.compare(tmp_path, field.load_counts(tmp_path))
    assert rows[0].matched
    assert not rows[1].matched and rows[1].reason == dev.ORDER_MISMATCH
    assert rows[2].matched


def test_scanner_verification_preserves_leading_zero_and_internal_space_without_disk_leak(tmp_path):
    (tmp_path / "original").mkdir()
    secret_zero = "000482910"
    secret_space = "LOT A 01"
    sheet = _compose_two_codes(secret_zero, secret_space)
    sheet.save(tmp_path / "original/01.png")

    ok, cnt, _ = dev.verify_scanner_inputs(tmp_path, 1, [secret_space + "\r\n", secret_zero + "\n"])
    assert ok and cnt == 2

    # Stripping leading zero or collapsing internal spaces must fail
    assert not dev.verify_scanner_inputs(tmp_path, 1, ["482910", secret_space])[0]
    assert not dev.verify_scanner_inputs(tmp_path, 1, [secret_zero, "LOT A01"])[0]
    assert not dev.verify_scanner_inputs(tmp_path, 1, [secret_zero])[0]
    assert not (tmp_path / dev.MEASURE_FILE).exists()


def test_independent_measurement_gates_and_photo_tamper_invalidation(tmp_path):
    for side in field.SIDES:
        (tmp_path / side).mkdir()
    code_img = ImageOps.expand(render_barcode("code128", "009900").convert("L"), border=24, fill=255)
    code_img.save(tmp_path / "original/01.png")
    ImageOps.expand(code_img, border=10, fill=255).save(tmp_path / "rescan/01.png")
    field.set_count(tmp_path, 1, 1)

    rows = field.compare(tmp_path, field.load_counts(tmp_path))
    assert rows[0].matched

    # Without profile -> 기종 조건 필요
    _, evals = dev.evaluate_all(tmp_path, rows)
    assert evals[0].verdict == "기종 조건 필요" and not evals[0].accepted

    dev.save_profile(tmp_path, _valid_profile(target_width_mm=100.0, target_height_mm=60.0, tolerance_mm=0.8))
    _, evals = dev.evaluate_all(tmp_path, rows)
    assert evals[0].verdict == "실측 대기" and not evals[0].accepted

    token = dev.current_pair_token(tmp_path, 1)
    # Out-of-tolerance physical dimension -> 치수 오차 초과
    dev.save_measurement(
        tmp_path,
        dev.SampleMeasurement(1, width_mm=101.2, height_mm=60.0, scanner_status="passed",
                              scanner_count=1, visual_status="passed", pair_token=token),
    )
    assert dev.evaluate_all(tmp_path, rows)[1][0].verdict == "치수 오차 초과"

    # Scanner pending -> 실측 대기 (never auto-approved)
    dev.save_measurement(
        tmp_path,
        dev.SampleMeasurement(1, width_mm=100.3, height_mm=59.7, scanner_status="pending",
                              visual_status="passed", pair_token=token),
    )
    assert dev.evaluate_all(tmp_path, rows)[1][0].verdict == "실측 대기"

    # All gates satisfied -> 실측 적합
    dev.save_measurement(
        tmp_path,
        dev.SampleMeasurement(1, width_mm=100.3, height_mm=59.7, scanner_status="passed",
                              scanner_count=1, visual_status="passed", pair_token=token),
    )
    _, evals = dev.evaluate_all(tmp_path, rows)
    assert evals[0].accepted and evals[0].verdict == dev.VERDICT_PASS

    # Replacing or editing the rescan image afterwards must invalidate measurement approval
    edited = Image.open(tmp_path / "rescan/01.png").convert("L")
    ImageDraw.Draw(edited).point((1, 1), fill=240)
    edited.save(tmp_path / "rescan/01.png")
    rows_after = field.compare(tmp_path, field.load_counts(tmp_path))
    assert rows_after[0].matched
    assert dev.evaluate_all(tmp_path, rows_after)[1][0].verdict == "사진 변경·재실측"


def test_strict_30_pair_device_cli_and_deidentified_reports(tmp_path):
    for side in field.SIDES:
        (tmp_path / side).mkdir()
    (tmp_path / "counts.txt").write_text("1\n" * 30, encoding="utf-8")
    secret_payloads = []
    for i in range(30):
        kind, value, dpi = checks._sample(i)
        secret_payloads.append(value)
        photo = Image.fromarray(checks._symbol(kind, value, 3 if dpi == 203 else 4))
        photo.save(tmp_path / f"original/{i+1:02d}.png")
        ImageOps.expand(photo, border=15, fill=255).save(tmp_path / f"rescan/{i+1:02d}.png")

    # Missing profile -> exit code 2
    assert checks.check_device(tmp_path) == 2

    prof = dev.save_profile(tmp_path, _valid_profile(brand="tsc", model_tag="TSPL-300", language="tspl", dpi=300))
    # Measurements still pending -> exit code 1
    assert checks.check_device(tmp_path) == 1

    tokens = []
    for n in range(1, 31):
        tok = dev.current_pair_token(tmp_path, n)
        tokens.append(tok)
        dev.save_measurement(
            tmp_path,
            dev.SampleMeasurement(n, width_mm=99.8, height_mm=100.2, scanner_status="passed",
                                  scanner_count=1, visual_status="passed", pair_token=tok),
        )
    assert checks.check_device(tmp_path) == 0

    rows = field.compare(tmp_path, field.load_counts(tmp_path))
    _, evals = dev.evaluate_all(tmp_path, rows)
    md_path = tmp_path / "acceptance.md"
    csv_path = tmp_path / "summary.csv"
    dev.write_acceptance_markdown(md_path, prof, rows, evals)
    field.write_csv(csv_path, rows, reviews=[e.verdict for e in evals])

    with pytest.raises(FileExistsError):
        dev.write_acceptance_markdown(md_path, prof, rows, evals)

    md_text = md_path.read_text(encoding="utf-8")
    csv_text = csv_path.read_text(encoding="utf-8-sig")
    assert "공개 호환성 승인이나 인증 결과가 아닙니다" in md_text
    assert "30/30쌍 / 30/30쌍" in md_text
    assert len(list(csv.reader(csv_text.splitlines()))) == 31
    assert "실측 적합" in csv_text
    for forbidden in [str(tmp_path), *tokens, *(p for p in secret_payloads if len(p) >= 6)]:
        assert forbidden not in md_text
        assert forbidden not in csv_text


@pytest.mark.skipif(sys.platform != "win32" and not os.environ.get("DISPLAY"), reason="desktop required")
def test_desktop_device_workbench_flow(tmp_path, monkeypatch):
    from barcode_label_automation import ai_field_ui as ui

    root = ui.tk.Tk()
    try:
        work = ui.Workbench(root)
        folder = tmp_path / "기종 실측 폴더"
        folder.mkdir()
        work.open_folder(folder)

        photo = ImageOps.expand(render_barcode("code128", "000555").convert("L"), border=20, fill=255)
        src_a, src_b = tmp_path / "orig.png", tmp_path / "rescan.png"
        photo.save(src_a)
        ImageOps.expand(photo, border=16, fill=255).save(src_b)

        picks = iter((str(src_a), str(src_b)))
        monkeypatch.setattr(ui.filedialog, "askopenfilename", lambda **kw: next(picks))
        monkeypatch.setattr(ui.simpledialog, "askinteger", lambda *a, **kw: 1)

        work.buttons[0].invoke()
        work.buttons[1].invoke()
        work.buttons[2].invoke()

        monkeypatch.setattr(
            ui.dev_ui, "edit_profile_dialog",
            lambda parent, fld: dev.save_profile(fld, _valid_profile()),
        )
        work.device_buttons[0].invoke()
        assert "BIXOLON" in work.device_var.get()

        def fake_measure_dialog(parent, fld, num, prof):
            ok, cnt, _ = dev.verify_scanner_inputs(fld, num, ["000555\r\n"])
            assert ok
            return dev.save_measurement(
                fld,
                dev.SampleMeasurement(
                    num, width_mm=100.1, height_mm=99.9,
                    scanner_status="passed", scanner_count=cnt,
                    visual_status="passed", pair_token=dev.current_pair_token(fld, num),
                ),
            )

        monkeypatch.setattr(ui.dev_ui, "edit_measurement_dialog", fake_measure_dialog)
        work.device_buttons[1].invoke()

        work.buttons[4].invoke()
        deadline = time.monotonic() + 20
        while work.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        assert not work.busy
        assert "사진 판독 일치 1/30쌍" in work.status.get()
        assert "기종 실측 적합 1/30쌍" in work.status.get()

        md_out = tmp_path / "기종검수표.md"
        csv_out = tmp_path / "대조요약.csv"
        monkeypatch.setattr(ui.filedialog, "asksaveasfilename", lambda **kw: str(md_out))
        work.device_buttons[2].invoke()
        monkeypatch.setattr(ui.filedialog, "asksaveasfilename", lambda **kw: str(csv_out))
        work.buttons[5].invoke()

        assert "000555" not in md_out.read_text(encoding="utf-8")
        assert "실측 적합" in md_out.read_text(encoding="utf-8")
        assert "실측 적합" in csv_out.read_text(encoding="utf-8-sig")
    finally:
        root.destroy()
