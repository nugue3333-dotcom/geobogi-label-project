"""R6.2 offline template migration, portable reopen, Excel reconnection and serial-resume checks."""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import sys
import time
from zipfile import ZipFile

from openpyxl import Workbook
from PIL import Image
import pytest

import start_r5
from barcode_label_automation import ai_migration as mig
from barcode_label_automation import portable_project as project
from barcode_label_automation.label_designer_app import _element, normalize_template
from scripts import check_ai_samples as checks
from scripts.stage_customer import stage


def _write_excel(path: Path, headers: list[str], rows: list[list[object]], *, sheet: str = "Sheet1") -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(headers)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def _make_1d_template(src_dir: Path) -> Path:
    tpl = normalize_template({
        "version": 1,
        "label": {"width_mm": 60, "height_mm": 40},
        "elements": [
            _element("text", "{상품명} / {판매가}", 4, 4, 52, 6),
            dict(_element("barcode", "", 4, 14, 52, 18), barcode_type="code128", field="바코드"),
        ],
    })
    p = src_dir / "std_1d.cllabel"
    p.write_text(json.dumps(tpl, ensure_ascii=False), encoding="utf-8")
    return p


def _make_gs1_2d_template(src_dir: Path) -> Path:
    tpl = normalize_template({
        "version": 1,
        "label": {"width_mm": 60, "height_mm": 60},
        "elements": [
            dict(
                _element("barcode", "(01)09506000134376(10)LOT01", 8, 8, 26, 26),
                barcode_type="gs1_datamatrix",
                human_readable=False,
            ),
            dict(_element("qr", "", 36, 8, 18, 18), barcode_type="qr", field="추적코드"),
        ],
    })
    p = src_dir / "gs1_2d.cllabel"
    p.write_text(json.dumps(tpl, ensure_ascii=False), encoding="utf-8")
    return p


def _make_artwork_serial_template(src_dir: Path) -> Path:
    (src_dir / "assets").mkdir(exist_ok=True)
    logo = Image.new("RGB", (40, 24), "white")
    for x in range(6, 34):
        for y in range(6, 18):
            logo.putpixel((x, y), (0, 0, 0))
    logo.save(src_dir / "assets/mark.png")
    tpl = normalize_template({
        "version": 1,
        "label": {"width_mm": 75, "height_mm": 50},
        "value_rules": [
            {
                "name": "일련번호",
                "kind": "serial",
                "alphabet": "numeric",
                "direction": "up",
                "step": 1,
                "digits": 6,
                "copies_per_value": 1,
                "preserve_width": True,
                "start": 45,
                "reset": "continue",
                "prefix": "SN",
                "suffix": "",
            },
            {
                "name": "사용기한",
                "kind": "date",
                "base": "field",
                "field": "제조일",
                "offset_days": 365,
                "format": "YYYY-MM-DD",
            },
        ],
        "elements": [
            dict(_element("image", "", 4, 4, 12, 8), image_path="assets/mark.png", ai_restored=True),
            _element("line", "", 4, 14, 67, 0.3),
            _element("text", "{품명} ({판매가}) 기한:{사용기한}", 18, 4, 53, 7),
            dict(_element("barcode", "", 6, 20, 63, 18), barcode_type="code128", field="일련번호"),
        ],
    })
    p = src_dir / "artwork_serial.cllabel"
    p.write_text(json.dumps(tpl, ensure_ascii=False), encoding="utf-8")
    return p


def test_r62_diagnostics_and_migration_self_check(tmp_path, monkeypatch):
    monkeypatch.setattr(start_r5, "local_dir", lambda: tmp_path)
    start_r5.report("passed", "Complete", ["Field", "Device", "Migration"])
    record, = tmp_path.rglob("R59_*.json")
    payload = json.loads(record.read_text(encoding="utf-8"))
    assert payload["version"] == "5.9"
    assert payload["passed"] == ["Field", "Device", "Migration"]

    sub = tmp_path / "self_test"
    sub.mkdir()
    assert mig.self_check(sub)
    assert not list(sub.iterdir())


@pytest.mark.parametrize("bad_count", [0, 1, 2, 13, -1, True, "3"])
def test_planned_count_enforces_minimum_three(tmp_path, bad_count):
    with pytest.raises(ValueError):
        mig.set_planned_count(tmp_path, bad_count)
    assert mig.load_plan(tmp_path).planned_count == 3


def test_unreviewed_ai_or_overlap_blocked_from_migration_approval(tmp_path):
    src = tmp_path / "src"
    work = tmp_path / "work"
    src.mkdir()
    work.mkdir()

    unreviewed = normalize_template({
        "version": 1,
        "label": {"width_mm": 60, "height_mm": 40},
        "elements": [
            dict(
                _element("text", "OCR미확인", 5, 5, 30, 6),
                ai_import=True,
                review_source="ocr_estimate",
                review_confirmed=False,
            ),
        ],
    })
    p1 = src / "unreviewed.cllabel"
    p1.write_text(json.dumps(unreviewed, ensure_ascii=False), encoding="utf-8")
    mig.register_slot_template(work, 1, p1, base_dir=src)

    from barcode_label_automation import ai_review
    ea = dict(_element("text", "겹침A", 10, 10, 25, 8), ai_import=True, review_source="ocr_estimate", review_confirmed=True)
    eb = dict(_element("text", "겹침B", 12, 11, 25, 8), ai_import=True, review_source="ocr_estimate", review_confirmed=True)
    ea["ai_value_stamp"] = ai_review.value_stamp(ea)
    eb["ai_value_stamp"] = ai_review.value_stamp(eb)
    overlapped = normalize_template({
        "version": 1,
        "label": {"width_mm": 60, "height_mm": 40},
        "elements": [ea, eb],
    })
    p2 = src / "overlap.cllabel"
    p2.write_text(json.dumps(overlapped, ensure_ascii=False), encoding="utf-8")
    mig.register_slot_template(work, 2, p2, base_dir=src)

    _, evals = mig.evaluate_plan(work)
    assert not evals[0].software_passed and "미검수" in evals[0].software_reason
    assert not evals[1].software_passed and "겹침" in evals[1].software_reason


def test_excel_numeric_leading_zero_won_glyph_and_out_of_bounds_rejected(tmp_path):
    src = tmp_path / "src"
    work = tmp_path / "work"
    src.mkdir()
    work.mkdir()

    tpl_1d = _make_1d_template(src)

    xls_num = _write_excel(src / "num.xlsx", ["상품명", "판매가", "바코드"], [["샘플", "4,600원", 12345]])
    mig.register_slot_template(work, 1, tpl_1d, base_dir=src)
    mig.register_slot_excel(work, 1, xls_num)

    xls_won = _write_excel(src / "won.xlsx", ["상품명", "판매가", "바코드"], [["샘플", "₩4,600", "00012345"]])
    mig.register_slot_template(work, 2, tpl_1d, base_dir=src)
    mig.register_slot_excel(work, 2, xls_won)

    oob_tpl = normalize_template({
        "version": 1,
        "label": {"width_mm": 50, "height_mm": 40},
        "elements": [_element("text", "영역이탈", 35, 10, 25, 6)],
    })
    oob_path = src / "oob.cllabel"
    oob_path.write_text(json.dumps(oob_tpl, ensure_ascii=False), encoding="utf-8")
    mig.register_slot_template(work, 3, oob_path, base_dir=src)

    mig.register_slot_template(work, 4, tpl_1d, base_dir=src)

    _, evals = mig.evaluate_plan(work)
    assert not evals[0].software_passed and "선행 0" in evals[0].software_reason
    assert not evals[1].software_passed and "원화 기호" in evals[1].software_reason
    assert not evals[2].software_passed and "이탈" in evals[2].software_reason
    assert not evals[3].software_passed and evals[3].final_verdict == "DB 연결 대기"


def test_legacy_v1_gbproject_accepted_and_tampered_v2_rejected(tmp_path):
    src = tmp_path / "src"
    work = tmp_path / "work"
    src.mkdir()
    work.mkdir()

    tpl = normalize_template({
        "version": 1,
        "label": {"width_mm": 60, "height_mm": 40},
        "elements": [
            dict(_element("barcode", "00054321", 5, 10, 50, 18), barcode_type="code128"),
        ],
    })
    v2_proj = src / "modern.clproject"
    project.export_portable_project(tpl, src, v2_proj)

    with ZipFile(v2_proj, "r") as zf:
        entries = {k: zf.read(k) for k in zf.namelist()}

    # Build legacy v1 .gbproject without label_sha256
    old_meta = json.loads(entries["project.json"])
    old_meta.pop("label_sha256")
    legacy_proj = src / "legacy.gbproject"
    with ZipFile(legacy_proj, "w") as zf:
        for k, raw in entries.items():
            zf.writestr(k, json.dumps(old_meta) if k == "project.json" else raw)

    # Build tampered v2 .clproject where label.gblabel differs from label_sha256
    tampered_proj = src / "tampered.clproject"
    with ZipFile(tampered_proj, "w") as zf:
        for k, raw in entries.items():
            zf.writestr(k, raw.replace(b"00054321", b"00099999") if k == "label.gblabel" else raw)

    mig.register_slot_template(work, 1, legacy_proj)
    mig.register_slot_template(work, 2, tampered_proj)

    _, evals = mig.evaluate_plan(work)
    assert evals[0].software_passed and evals[0].portable_reopen_ok
    assert not evals[1].software_passed and not evals[1].portable_reopen_ok
    assert evals[1].software_reason == "다른 PC 재열기 실패"


def test_serial_and_date_value_rules_require_separate_resume_signoff(tmp_path):
    src = tmp_path / "src"
    work = tmp_path / "work"
    src.mkdir()
    work.mkdir()

    t_ser = _make_artwork_serial_template(src)
    x_ser = _write_excel(
        src / "serial_db.xlsx",
        ["품명", "판매가", "제조일"],
        [["멸균키트", "15,000원", "2026-10-01"], ["멸균키트2", "15,000원", "20261015"]],
    )
    mig.register_slot_template(work, 1, t_ser, base_dir=src)
    mig.register_slot_excel(work, 1, x_ser)

    _, evals = mig.evaluate_plan(work)
    assert evals[0].has_serial_rules is True
    assert evals[0].software_passed
    assert evals[0].final_verdict == "재개 번호 대조 대기"

    # Physical passed alone is NOT enough when serial resume numbering is unverified
    mig.update_slot_config(work, 1, physical_status="passed", record_token=True)
    _, evals2 = mig.evaluate_plan(work)
    assert evals2[0].software_passed and not evals2[0].fully_accepted
    assert evals2[0].final_verdict == "재개 번호 대조 대기"

    # Duplicate serial risk blocks acceptance
    mig.update_slot_config(work, 1, serial_status="failed", physical_status="passed", record_token=True)
    _, evals3 = mig.evaluate_plan(work)
    assert evals3[0].final_verdict == "일련번호 중복 위험"

    # Only after both serial resume check and physical scan pass -> FINAL_PASS
    mig.update_slot_config(work, 1, serial_status="passed", physical_status="passed", record_token=True)
    _, evals4 = mig.evaluate_plan(work)
    assert evals4[0].fully_accepted


def test_three_diverse_templates_roundtrip_cli_and_deidentified_exports(tmp_path):
    src = tmp_path / "private_customer_src"
    work = tmp_path / "work"
    src.mkdir()
    work.mkdir()

    # 1) Standard 1D with leading zeros
    t1 = _make_1d_template(src)
    x1 = _write_excel(
        src / "db1.xlsx",
        ["상품명", "판매가", "바코드"],
        [["비공개고객상품A", "4,600원", "000482910"], ["비공개고객상품B", "12,000원", "00991122"]],
        sheet="품목시트",
    )
    mig.register_slot_template(work, 1, t1, base_dir=src)
    mig.register_slot_excel(work, 1, x1)
    mig.update_slot_config(work, 1, category="standard_1d", sheet_name="품목시트")

    # 2) GS1 DataMatrix + QR
    t2 = _make_gs1_2d_template(src)
    x2 = _write_excel(src / "db2.xlsx", ["추적코드"], [["000-QR-SECRET-99"]])
    mig.register_slot_template(work, 2, t2, base_dir=src)
    mig.register_slot_excel(work, 2, x2)
    mig.update_slot_config(work, 2, category="gs1_2d")

    # 3) Restored artwork + rule line + serial/date value_rules + DB
    t3 = _make_artwork_serial_template(src)
    x3 = _write_excel(src / "db3.xlsx", ["품명", "판매가", "제조일"], [["의료소모품SECRET", "8,500원", "2026-12-01"]])
    mig.register_slot_template(work, 3, t3, base_dir=src)
    mig.register_slot_excel(work, 3, x3)
    mig.update_slot_config(work, 3, category="artwork_db")

    plan, evals = mig.evaluate_plan(work)
    assert sum(1 for e in evals if e.software_passed) == 3
    assert sum(1 for e in evals if e.fully_accepted) == 0
    assert checks.check_migration(work) == 1

    tokens = []
    for s in (1, 2):
        cfg = mig.update_slot_config(work, s, physical_status="passed", record_token=True)
        tokens.append(cfg.artifact_token)
    # Slot 3 has serial rules, so serial_status is also required
    assert checks.check_migration(work) == 1
    cfg3 = mig.update_slot_config(work, 3, serial_status="passed", physical_status="passed", record_token=True)
    tokens.append(cfg3.artifact_token)
    assert checks.check_migration(work) == 0

    plan, evals = mig.evaluate_plan(work)
    md_out = tmp_path / "migration_report.md"
    csv_out = tmp_path / "migration_summary.csv"
    mig.write_migration_markdown(md_out, plan, evals)
    mig.write_migration_csv(csv_out, plan, evals)

    with pytest.raises(FileExistsError):
        mig.write_migration_markdown(md_out, plan, evals)
    with pytest.raises(FileExistsError):
        mig.write_migration_csv(csv_out, plan, evals)

    md_text = md_out.read_text(encoding="utf-8")
    csv_text = csv_out.read_text(encoding="utf-8-sig")
    assert "계획 수량 충족" in md_text
    assert len(list(csv.reader(csv_text.splitlines()))) == mig.MAX_SLOTS + 1

    for secret in (
        str(src), str(work), "비공개고객상품", "000482910", "000-QR-SECRET-99",
        "의료소모품SECRET", "SN000045", *tokens,
    ):
        assert secret not in md_text
        assert secret not in csv_text


def test_customer_staging_excludes_migration_developer_modules(tmp_path):
    source_root = Path(__file__).resolve().parents[1]
    staged = tmp_path / "customer_rc1"
    stage(source_root, staged)
    pkg = staged / "barcode_label_automation"
    assert not (pkg / "ai_migration.py").exists()
    assert not (pkg / "ai_migration_ui.py").exists()


@pytest.mark.skipif(sys.platform != "win32" and not os.environ.get("DISPLAY"), reason="desktop required")
def test_desktop_migration_workbench_flow(tmp_path, monkeypatch):
    from barcode_label_automation import ai_migration_ui as ui

    src = tmp_path / "원본폴더"
    work_dir = tmp_path / "이전검증폴더"
    src.mkdir()
    work_dir.mkdir()

    t1 = _make_1d_template(src)
    x1 = _write_excel(src / "items.xlsx", ["상품명", "판매가", "바코드"], [["한글품명", "3,500원", "00076543"]])

    root = ui.tk.Tk()
    try:
        wb_ui = ui.MigrationWorkbench(root)
        wb_ui.open_folder(work_dir)
        assert len(wb_ui.table.get_children()) == mig.MAX_SLOTS

        monkeypatch.setattr(ui.filedialog, "askopenfilename", lambda **kw: str(t1))
        wb_ui.buttons[1].invoke()
        monkeypatch.setattr(ui.filedialog, "askopenfilename", lambda **kw: str(x1))
        wb_ui.buttons[2].invoke()

        monkeypatch.setattr(
            ui, "edit_slot_dialog",
            lambda parent, fld, slt: mig.update_slot_config(fld, slt, physical_status="passed", record_token=True),
        )
        wb_ui.buttons[3].invoke()

        wb_ui.buttons[4].invoke()
        deadline = time.monotonic() + 25
        while wb_ui.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        assert not wb_ui.busy
        assert "소프트웨어 적합 1건" in wb_ui.status.get()
        assert "최종 완료 1건" in wb_ui.status.get()

        md_target = tmp_path / "이전대조표.md"
        csv_target = tmp_path / "이전요약.csv"
        monkeypatch.setattr(ui.filedialog, "asksaveasfilename", lambda **kw: str(md_target))
        wb_ui.buttons[5].invoke()
        monkeypatch.setattr(ui.filedialog, "asksaveasfilename", lambda **kw: str(csv_target))
        wb_ui.buttons[6].invoke()

        assert "이전·실물 확인 완료" in md_target.read_text(encoding="utf-8")
        assert "00076543" not in md_target.read_text(encoding="utf-8")
        assert "이전·실물 확인 완료" in csv_target.read_text(encoding="utf-8-sig")
    finally:
        root.destroy()
