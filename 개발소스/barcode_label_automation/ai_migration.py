"""R6.2 offline template migration, cross-PC portable reopen, Excel reconnection and serial-resume verifier.

Implements the verification gates in docs/TEMPLATE_MIGRATION_CHECKLIST.md and R60.md:
- Never auto-approves unreviewed OCR/AI elements or layout overlaps.
- Verifies portable (.clproject / legacy .gbproject) round-trip into an isolated clean
  directory while confirming existing out/value_jobs/ledger.json is never overwritten
  and tampered label_sha256 archives are rejected.
- Validates Excel (.xlsx) sheet/column mapping, text-formatted barcode cells
  (protecting leading zeros), Korean won suffix ('원' instead of '₩'), value_rules
  (serial/date/text/slice) expansion, and 203/300 DPI rendered barcode decode parity
  (1D, 2D, and GS1 AI payloads).
- Enforces separate human sign-off for serial/resume numbering when serial rules exist
  and separate physical first-sheet/repeat print & handheld scan sign-off, distinguishing
  planned sample count (>= 3) from completed verifications.
- Exports de-identified summaries with zero customer paths, cell values or hashes.
"""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from openpyxl import Workbook, load_workbook

MIN_PLANNED = 3
MAX_SLOTS = 12
MAX_VERIFY_ROWS = 50
PLAN_FILE = "migration_plan.json"
SLOTS_DIR = "slots"

CATEGORIES = ("standard_1d", "gs1_2d", "artwork_db")
CATEGORY_LABELS = {
    "standard_1d": "일반 1D·선행 0",
    "gs1_2d": "GS1·2D 코드",
    "artwork_db": "그림·순번·DB 결합",
}
GATE_STATES = ("pending", "passed", "failed")
SW_PASS = "소프트웨어 이전 적합"
FINAL_PASS = "이전·실물 확인 완료"


@dataclass(frozen=True)
class MigrationSlotConfig:
    slot: int
    category: str = "standard_1d"
    sheet_name: str = ""
    serial_status: str = "pending"
    physical_status: str = "pending"
    artifact_token: str | None = None


@dataclass(frozen=True)
class MigrationPlan:
    planned_count: int = MIN_PLANNED
    slots: tuple[MigrationSlotConfig, ...] = ()


@dataclass(frozen=True)
class SlotEvaluation:
    slot: int
    category: str
    has_template: bool
    has_excel: bool
    has_serial_rules: bool
    checked_rows: int
    geometry_ok: bool
    review_gate_ok: bool
    portable_reopen_ok: bool
    db_mapping_ok: bool
    barcode_roundtrip_ok: bool
    software_reason: str
    serial_status: str
    physical_status: str
    final_verdict: str

    @property
    def software_passed(self) -> bool:
        return self.software_reason == SW_PASS

    @property
    def fully_accepted(self) -> bool:
        return self.final_verdict == FINAL_PASS


def _atomic_write_json(folder: Path, filename: str, payload: object) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / filename
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as stream:
        tmp = Path(stream.name)
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    try:
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def _default_slots() -> list[MigrationSlotConfig]:
    defaults = ("standard_1d", "gs1_2d", "artwork_db")
    return [
        MigrationSlotConfig(slot=i, category=defaults[(i - 1) % len(defaults)])
        for i in range(1, MAX_SLOTS + 1)
    ]


def load_plan(folder: Path) -> MigrationPlan:
    path = folder / PLAN_FILE
    base_slots = {s.slot: s for s in _default_slots()}
    if not path.exists():
        return MigrationPlan(planned_count=MIN_PLANNED, slots=tuple(base_slots[i] for i in range(1, MAX_SLOTS + 1)))
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("migration_plan.json 형식이 올바르지 않습니다.")
    planned = raw.get("planned_count", MIN_PLANNED)
    if type(planned) is not int or not (MIN_PLANNED <= planned <= MAX_SLOTS):
        raise ValueError(f"이전 검토 계획 도안 수는 {MIN_PLANNED}~{MAX_SLOTS}건이어야 합니다.")
    items = raw.get("slots", [])
    if not isinstance(items, list):
        raise ValueError("슬롯 설정 목록이 올바르지 않습니다.")
    allowed = set(MigrationSlotConfig.__dataclass_fields__)
    for entry in items:
        if not isinstance(entry, dict) or not set(entry).issubset(allowed):
            raise ValueError("슬롯 설정에 허용되지 않은 필드가 있습니다.")
        cfg = MigrationSlotConfig(**entry)
        if type(cfg.slot) is not int or not (1 <= cfg.slot <= MAX_SLOTS):
            raise ValueError("슬롯 번호 범위를 확인하세요.")
        if cfg.category not in CATEGORIES:
            raise ValueError("도안 분류를 확인하세요.")
        if cfg.serial_status not in GATE_STATES or cfg.physical_status not in GATE_STATES:
            raise ValueError("번호 대조 또는 실물 확인 상태를 확인하세요.")
        if not isinstance(cfg.sheet_name, str) or len(cfg.sheet_name) > 64:
            raise ValueError("시트 이름 형식을 확인하세요.")
        if cfg.artifact_token is not None and (
            not isinstance(cfg.artifact_token, str) or len(cfg.artifact_token) != 24
        ):
            raise ValueError("내부 무결성 지문 형식을 확인하세요.")
        base_slots[cfg.slot] = cfg
    return MigrationPlan(
        planned_count=planned,
        slots=tuple(base_slots[i] for i in range(1, MAX_SLOTS + 1)),
    )


def save_plan(folder: Path, plan: MigrationPlan) -> MigrationPlan:
    if type(plan.planned_count) is not int or not (MIN_PLANNED <= plan.planned_count <= MAX_SLOTS):
        raise ValueError(f"이전 검토 계획 도안 수는 최소 {MIN_PLANNED}건 이상({MIN_PLANNED}~{MAX_SLOTS}건)이어야 합니다.")
    by_slot = {s.slot: s for s in _default_slots()}
    for cfg in plan.slots:
        if (
            cfg.category not in CATEGORIES
            or cfg.serial_status not in GATE_STATES
            or cfg.physical_status not in GATE_STATES
        ):
            raise ValueError("슬롯 분류 또는 현장 확인 상태를 확인하세요.")
        by_slot[cfg.slot] = cfg
    normalized = MigrationPlan(
        planned_count=plan.planned_count,
        slots=tuple(by_slot[i] for i in range(1, MAX_SLOTS + 1)),
    )
    _atomic_write_json(
        folder,
        PLAN_FILE,
        {
            "version": "6.2",
            "planned_count": normalized.planned_count,
            "slots": [asdict(s) for s in normalized.slots],
        },
    )
    return normalized


def set_planned_count(folder: Path, count: int) -> MigrationPlan:
    current = load_plan(folder)
    return save_plan(folder, MigrationPlan(planned_count=count, slots=current.slots))


def update_slot_config(
    folder: Path,
    slot: int,
    *,
    category: str | None = None,
    sheet_name: str | None = None,
    serial_status: str | None = None,
    physical_status: str | None = None,
    record_token: bool = False,
) -> MigrationSlotConfig:
    if not 1 <= slot <= MAX_SLOTS:
        raise ValueError("슬롯 번호는 1~12 사이여야 합니다.")
    plan = load_plan(folder)
    old = plan.slots[slot - 1]
    token = current_slot_token(folder, slot) if record_token else old.artifact_token
    updated = MigrationSlotConfig(
        slot=slot,
        category=category if category is not None else old.category,
        sheet_name=sheet_name.strip() if sheet_name is not None else old.sheet_name,
        serial_status=serial_status if serial_status is not None else old.serial_status,
        physical_status=physical_status if physical_status is not None else old.physical_status,
        artifact_token=token,
    )
    slots = list(plan.slots)
    slots[slot - 1] = updated
    save_plan(folder, MigrationPlan(planned_count=plan.planned_count, slots=tuple(slots)))
    return updated


def slot_dir(folder: Path, slot: int) -> Path:
    if not 1 <= slot <= MAX_SLOTS:
        raise ValueError("슬롯 번호 범위를 확인하세요.")
    return folder / SLOTS_DIR / f"{slot:02d}"


def slot_files(folder: Path, slot: int) -> tuple[Path | None, Path | None]:
    sdir = slot_dir(folder, slot)
    if not sdir.is_dir():
        return None, None
    tpl_candidates = [
        p for p in sorted(sdir.iterdir())
        if p.is_file() and p.name.startswith("design.")
        and p.suffix.lower() in {".clproject", ".gbproject", ".cllabel", ".gblabel"}
    ]
    xls_candidates = [
        p for p in sorted(sdir.iterdir())
        if p.is_file() and p.name == "data.xlsx"
    ]
    tpl = tpl_candidates[0] if len(tpl_candidates) == 1 else None
    xls = xls_candidates[0] if len(xls_candidates) == 1 else None
    return tpl, xls


def current_slot_token(folder: Path, slot: int) -> str | None:
    tpl, xls = slot_files(folder, slot)
    if tpl is None:
        return None
    h = sha256()
    h.update(tpl.read_bytes())
    if xls is not None:
        h.update(b"|xlsx|")
        h.update(xls.read_bytes())
    return h.hexdigest()[:24]


def register_slot_template(
    folder: Path,
    slot: int,
    source_path: Path,
    *,
    base_dir: Path | None = None,
) -> Path:
    """Package or copy a template into an isolated slot without overwriting existing files."""
    from .label_designer_app import load_template_file
    from .label_file_types import is_project_file
    from .portable_project import export_portable_project

    if not 1 <= slot <= MAX_SLOTS:
        raise ValueError("슬롯 번호는 1~12 사이여야 합니다.")
    if not source_path.is_file():
        raise FileNotFoundError("도안 파일을 찾을 수 없습니다.")
    sdir = slot_dir(folder, slot)
    sdir.mkdir(parents=True, exist_ok=True)
    existing_tpl, _ = slot_files(folder, slot)
    if existing_tpl is not None:
        raise FileExistsError("이미 도안이 등록된 슬롯입니다. 교체하려면 슬롯 폴더의 기존 파일을 밖으로 옮기세요.")

    suffix = source_path.suffix.lower()
    if is_project_file(source_path):
        target = sdir / f"design{suffix}"
        with target.open("xb") as dst:
            dst.write(source_path.read_bytes())
        return target
    if suffix in {".cllabel", ".gblabel", ".json"}:
        template = load_template_file(source_path)
        asset_base = base_dir if base_dir is not None else source_path.parent
        target = sdir / "design.clproject"
        export_portable_project(template, asset_base, target)
        return target
    raise ValueError("지원 도안 형식(.clproject, .gbproject, .cllabel, .gblabel, .json)을 선택하세요.")


def register_slot_excel(folder: Path, slot: int, excel_path: Path) -> Path:
    if not 1 <= slot <= MAX_SLOTS:
        raise ValueError("슬롯 번호는 1~12 사이여야 합니다.")
    if not excel_path.is_file() or excel_path.suffix.lower() != ".xlsx":
        raise ValueError(".xlsx 형식의 엑셀 파일만 등록할 수 있습니다.")
    sdir = slot_dir(folder, slot)
    sdir.mkdir(parents=True, exist_ok=True)
    _, existing_xls = slot_files(folder, slot)
    if existing_xls is not None:
        raise FileExistsError("이미 엑셀 파일이 등록된 슬롯입니다.")
    target = sdir / "data.xlsx"
    with target.open("xb") as dst:
        dst.write(excel_path.read_bytes())
    return target


def _extract_rule_info(template: dict) -> tuple[list[dict], set[str], set[str], bool]:
    """Return (raw_rules, generated_rule_names, db_cols_referenced_by_rules, has_serial_rules)."""
    from .value_rules import FIELD_RE

    raw_rules = template.get("value_rules") or []
    if not isinstance(raw_rules, list):
        raise ValueError("값 생성 규칙 형식이 올바르지 않습니다.")
    rule_names: set[str] = set()
    rule_db_cols: set[str] = set()
    has_serial = False
    for r in raw_rules:
        if not isinstance(r, dict):
            raise ValueError("값 생성 규칙 항목이 올바르지 않습니다.")
        name = str(r.get("name", "")).strip()
        if name:
            rule_names.add(name)
        kind = str(r.get("kind", ""))
        if kind == "serial":
            has_serial = True
            tf = str(r.get("target_field", "")).strip()
            if tf and tf not in rule_names:
                rule_db_cols.add(tf)
        elif kind == "date" and str(r.get("base", "job")) == "field":
            df = str(r.get("field", "")).strip()
            if df and df not in rule_names:
                rule_db_cols.add(df)
        elif kind == "slice":
            sf = str(r.get("field", "")).strip()
            if sf and sf not in rule_names:
                rule_db_cols.add(sf)
        elif kind == "text":
            for m in FIELD_RE.finditer(str(r.get("template", ""))):
                ref = m.group(1).strip()
                if ref and ref not in rule_names:
                    rule_db_cols.add(ref)
    return raw_rules, rule_names, rule_db_cols, has_serial


def _referenced_columns(template: dict) -> tuple[set[str], set[str], list[dict], bool]:
    """Return (required_excel_columns, barcode_excel_columns, raw_rules, has_serial)."""
    from .label_designer_app import TEMPLATE_FIELD_RE

    raw_rules, rule_names, rule_db_cols, has_serial = _extract_rule_info(template)
    elements = template.get("elements", [])
    all_cols: set[str] = set(rule_db_cols)
    code_cols: set[str] = set()
    for e in elements:
        if not isinstance(e, dict) or not bool(e.get("printable", True)):
            continue
        refs = {m.group(1).strip() for m in TEMPLATE_FIELD_RE.finditer(str(e.get("text", ""))) if m.group(1).strip()}
        for key in ("field", "db_column"):
            val = str(e.get(key, "")).strip()
            if val:
                refs.add(val)
        for gs in e.get("gs1_elements", []):
            if isinstance(gs, dict) and gs.get("source") == "db":
                fval = str(gs.get("field", "")).strip()
                if fval:
                    refs.add(fval)
        db_refs = refs - rule_names
        all_cols.update(db_refs)
        if e.get("type") in {"barcode", "qr"}:
            code_cols.update(db_refs)
    return all_cols, code_cols, raw_rules, has_serial


def _check_geometry_and_won_glyph(template: dict) -> tuple[bool, str | None]:
    label = template.get("label", {})
    w = float(label.get("width_mm", 0) or 0)
    h = float(label.get("height_mm", 0) or 0)
    if not (10.0 <= w <= 300.0 and 10.0 <= h <= 500.0):
        return False, "라벨 규격 범위 오류"
    elements = [e for e in template.get("elements", []) if isinstance(e, dict) and bool(e.get("printable", True))]
    if not elements:
        return False, "출력 개체 없음"
    for e in elements:
        if "\u20a9" in str(e.get("text", "")) or "\u20a9" in str(e.get("prefix", "")) or "\u20a9" in str(e.get("suffix", "")):
            return False, "원화 기호(₩) 포함(원 표기 필요)"
        ex = float(e.get("x", 0) or 0)
        ey = float(e.get("y", 0) or 0)
        ew = float(e.get("width", 0) or 0)
        eh = float(e.get("height", 0) or 0)
        if ex < -0.05 or ey < -0.05 or ex + ew > w + 0.15 or ey + eh > h + 0.15:
            return False, "라벨 영역 이탈 개체 존재"
    return True, None


def _check_review_gates(elements: list[dict]) -> tuple[bool, str | None]:
    from . import ai_layout, ai_review

    for e in elements:
        if not isinstance(e, dict) or not bool(e.get("printable", True)):
            continue
        if (e.get("ai_import") or e.get("review_source")) and not ai_review.confirmed(e):
            return False, "미검수 인식 값 존재"
    try:
        ai_layout.validate_layout(elements)
    except ValueError:
        return False, "미승인 배치 겹침 존재"
    return True, None


def _load_excel_rows(
    excel_path: Path,
    sheet_name: str,
    required_cols: set[str],
    code_cols: set[str],
) -> tuple[bool, list[dict[str, str]], tuple[str, ...], str | None]:
    wb = load_workbook(excel_path, data_only=True)
    try:
        if sheet_name:
            if sheet_name not in wb.sheetnames:
                return False, [], (), "지정 시트 누락"
            ws = wb[sheet_name]
        else:
            ws = wb.active

        headers: dict[str, int] = {}
        for col_idx, cell in enumerate(ws[1], start=1):
            if cell.value is not None and str(cell.value).strip():
                headers[str(cell.value).strip()] = col_idx

        missing = sorted(c for c in required_cols if c not in headers)
        if missing:
            return False, [], tuple(headers), "필수 DB 열 누락"

        rows: list[dict[str, str]] = []
        for row_idx in range(2, ws.max_row + 1):
            if len(rows) >= MAX_VERIFY_ROWS:
                break
            raw_cells = {name: ws.cell(row=row_idx, column=cidx) for name, cidx in headers.items()}
            if all(c.value is None or str(c.value).strip() == "" for c in raw_cells.values()):
                continue
            row_dict: dict[str, str] = {}
            for name, cell in raw_cells.items():
                val = cell.value
                if name in code_cols:
                    if val is None or (isinstance(val, str) and val == ""):
                        return False, [], tuple(headers), "바코드 열 빈 셀 존재"
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        return False, [], tuple(headers), "엑셀 숫자 서식(선행 0 손실 위험)"
                text_val = "" if val is None else (val if isinstance(val, str) else str(val))
                if "\u20a9" in text_val:
                    return False, [], tuple(headers), "DB 원화 기호(₩) 포함(원 표기 필요)"
                row_dict[name] = text_val
            rows.append(row_dict)

        if not rows:
            return False, [], tuple(headers), "DB 데이터 행 없음"
        return True, rows, tuple(headers), None
    finally:
        wb.close()


def _expand_value_rules(
    rows: list[dict[str, str]],
    headers: tuple[str, ...],
    raw_rules: list[dict],
) -> tuple[bool, list[dict[str, str]], str | None]:
    if not raw_rules:
        return True, rows, None
    from .value_rules import iter_generated_labels, validate_value_rules

    try:
        validate_value_rules(raw_rules, headers)
        expanded = [
            item.row
            for item in iter_generated_labels(
                rows,
                [1] * len(rows),
                raw_rules,
                job_date="2026-12-27",
            )
        ]
    except ValueError:
        return False, [], "일련번호·날짜 생성 규칙 오류"
    for r in expanded:
        if any("\u20a9" in str(v) for v in r.values()):
            return False, [], "생성 규칙 원화 기호(₩) 포함"
    return True, expanded or rows, None


def _verify_rendered_barcodes(template: dict, rows: list[dict[str, str]], base_dir: Path) -> tuple[bool, str | None]:
    from .ai_bands import detect
    from .ai_device import reading_order
    from .gs1 import GS1ValidationError, build_gs1, parse_gs1
    from .label_designer_app import _designer_code_value
    from .template_output import renderer, validate_rows

    elements = [e for e in template.get("elements", []) if isinstance(e, dict) and bool(e.get("printable", True))]
    code_elements = [e for e in elements if e.get("type") in {"barcode", "qr"}]

    for dpi in (203, 300):
        issues = validate_rows(template, rows, base_dir, dpi=dpi)
        if issues:
            return False, f"{dpi}dpi 출력 검증 차단"
        if not code_elements:
            continue

        orders_by_dpi: list[tuple] = []
        for row in rows[:10]:
            work = renderer(template, base_dir, row)
            work.template.setdefault("label", {})["dpi"] = dpi
            for elem in code_elements:
                btype = str(elem.get("barcode_type") or ("qr" if elem["type"] == "qr" else "code128")).lower()
                expected_value = _designer_code_value(elem, row)
                w_px = max(80, round(float(elem["width"]) * dpi / 25.4))
                h_px = max(40, round(float(elem["height"]) * dpi / 25.4))
                tile = work._render_element_bitmap(elem, row, w_px, h_px, transparent=False).convert("L")
                from PIL import ImageOps
                padded = ImageOps.expand(tile, border=24, fill=255)
                hits = detect(padded)
                if not hits:
                    return False, f"{dpi}dpi 바코드 역판독 실패"
                decoded_bytes = bytes(hits[0].code.bytes)
                if btype.startswith("gs1"):
                    try:
                        exp_gs1 = [(x.ai, x.value) for x in build_gs1(parse_gs1(expected_value)).elements]
                        dec_text = decoded_bytes.decode("utf-8", errors="replace").lstrip("\x1d")
                        act_gs1 = [(x.ai, x.value) for x in build_gs1(parse_gs1(dec_text)).elements]
                    except (GS1ValidationError, ValueError):
                        return False, f"{dpi}dpi GS1 해독 불일치"
                    if exp_gs1 != act_gs1:
                        return False, f"{dpi}dpi GS1 AI 데이터 불일치"
                else:
                    if decoded_bytes != expected_value.encode("utf-8"):
                        return False, f"{dpi}dpi 바코드 원문·선행 0 불일치"

            if len(code_elements) >= 2:
                lw = max(120, round(float(template["label"]["width_mm"]) * dpi / 25.4))
                lh = max(120, round(float(template["label"]["height_mm"]) * dpi / 25.4))
                from PIL import Image
                canvas = Image.new("RGB", (lw, lh), "white")
                for elem in elements:
                    ex = round(float(elem["x"]) * dpi / 25.4)
                    ey = round(float(elem["y"]) * dpi / 25.4)
                    ew = max(1, round(float(elem["width"]) * dpi / 25.4))
                    eh = max(1, round(float(elem["height"]) * dpi / 25.4))
                    bmp = work._render_element_bitmap(elem, row, ew, eh, transparent=True)
                    if bmp.mode == "RGBA":
                        canvas.paste(bmp, (ex, ey), bmp)
                    else:
                        canvas.paste(bmp, (ex, ey))
                orders_by_dpi.append(reading_order(detect(canvas.convert("L"))))
        if len(orders_by_dpi) >= 2 and not all(o == orders_by_dpi[0] for o in orders_by_dpi):
            return False, "행간 코드 배치 순서 변동"
    return True, None


def _portable_content_digest(template: dict, base_dir: Path) -> str:
    """Digest normalized template while resolving relative asset paths to their actual byte SHA-256."""
    import copy
    from .portable_project import IMAGE_KEYS
    from .template_output import template_digest

    cloned = copy.deepcopy(template)
    for elem in cloned.get("elements", []):
        if not isinstance(elem, dict):
            continue
        for key in IMAGE_KEYS:
            rel = str(elem.get(key, "")).strip()
            if not rel:
                continue
            asset_file = base_dir / Path(rel)
            if not asset_file.is_file():
                raise FileNotFoundError(rel)
            elem[key] = "sha256:" + sha256(asset_file.read_bytes()).hexdigest()
    return template_digest(cloned)


def evaluate_slot(folder: Path, cfg: MigrationSlotConfig) -> SlotEvaluation:
    from .label_designer_app import load_template_file
    from .portable_project import export_portable_project, import_portable_project
    from .template_output import validate_rows

    tpl_path, xls_path = slot_files(folder, cfg.slot)
    if tpl_path is None:
        return SlotEvaluation(
            slot=cfg.slot, category=cfg.category, has_template=False,
            has_excel=xls_path is not None, has_serial_rules=False, checked_rows=0,
            geometry_ok=False, review_gate_ok=False, portable_reopen_ok=False,
            db_mapping_ok=False, barcode_roundtrip_ok=False,
            software_reason="미등록", serial_status=cfg.serial_status,
            physical_status=cfg.physical_status, final_verdict="도안 등록 필요",
        )

    live_token = current_slot_token(folder, cfg.slot)
    ser_state = cfg.serial_status
    phys = cfg.physical_status
    signoff_stale = (phys != "pending" or ser_state != "pending") and (
        cfg.artifact_token is None or cfg.artifact_token != live_token
    )

    with TemporaryDirectory(prefix="chaeum-mig-") as tmp:
        sandbox = Path(tmp)
        pc_a = sandbox / "pc_origin"
        pc_b = sandbox / "pc_reopen"
        pc_a.mkdir()
        pc_b.mkdir()
        sentinel_ledger = pc_b / "out/value_jobs/ledger.json"
        sentinel_ledger.parent.mkdir(parents=True)
        sentinel_ledger.write_bytes(b'{"sentinel":"keep-existing-ledger"}')

        try:
            reopened_label, _ = import_portable_project(tpl_path, pc_a)
            origin_tpl = load_template_file(reopened_label)
            repacked = sandbox / "roundtrip.clproject"
            export_portable_project(origin_tpl, pc_a, repacked)
            second_label, _ = import_portable_project(repacked, pc_b)
            reopened_tpl = load_template_file(second_label)
            ledger_preserved = sentinel_ledger.read_bytes() == b'{"sentinel":"keep-existing-ledger"}'
            portable_ok = (
                ledger_preserved
                and _portable_content_digest(origin_tpl, pc_a) == _portable_content_digest(reopened_tpl, pc_b)
            )
        except Exception:
            return SlotEvaluation(
                cfg.slot, cfg.category, True, xls_path is not None, False, 0,
                False, False, False, False, False,
                "다른 PC 재열기 실패", ser_state, phys, "이전 부적합",
            )

        if not portable_ok:
            return SlotEvaluation(
                cfg.slot, cfg.category, True, xls_path is not None, False, 0,
                False, False, False, False, False,
                "재열기 도안 불일치", ser_state, phys, "이전 부적합",
            )

        geom_ok, geom_err = _check_geometry_and_won_glyph(reopened_tpl)
        review_ok, rev_err = _check_review_gates(reopened_tpl.get("elements", []))

        try:
            all_cols, code_cols, raw_rules, has_serial = _referenced_columns(reopened_tpl)
            rule_extract_err = None
        except ValueError as exc:
            all_cols, code_cols, raw_rules, has_serial = set(), set(), [], False
            rule_extract_err = str(exc)

        headers: tuple[str, ...] = ()
        if rule_extract_err is not None:
            db_ok, rows, db_err = False, [], "값 생성 규칙 형식 오류"
        elif all_cols:
            disc_issues = validate_rows(reopened_tpl, [{}], pc_b, dpi=203, disconnected=True)
            if not disc_issues:
                return SlotEvaluation(
                    cfg.slot, cfg.category, True, xls_path is not None, has_serial, 0,
                    geom_ok, review_ok, False, False, False,
                    "DB 해제 차단 누락", ser_state, phys, "이전 부적합",
                )
            if xls_path is None:
                return SlotEvaluation(
                    cfg.slot, cfg.category, True, False, has_serial, 0,
                    geom_ok, review_ok, True, False, False,
                    geom_err or rev_err or "DB 재연결 필요", ser_state, phys, "DB 연결 대기",
                )
            try:
                db_ok, rows, headers, db_err = _load_excel_rows(xls_path, cfg.sheet_name, all_cols, code_cols)
            except Exception:
                db_ok, rows, headers, db_err = False, [], (), "엑셀 읽기 실패"
        else:
            if xls_path is not None:
                try:
                    db_ok, rows, headers, db_err = _load_excel_rows(xls_path, cfg.sheet_name, set(), set())
                except Exception:
                    db_ok, rows, headers, db_err = False, [], (), "엑셀 읽기 실패"
            else:
                db_ok, rows, headers, db_err = True, [{}], (), None

        if db_ok and raw_rules:
            rules_ok, expanded_rows, rules_err = _expand_value_rules(rows, headers, raw_rules)
            if not rules_ok:
                db_ok = False
                db_err = rules_err
            else:
                rows = expanded_rows

        if not geom_ok:
            sw_reason = geom_err or "규격 오류"
            code_ok = False
        elif not review_ok:
            sw_reason = rev_err or "검수 미완료"
            code_ok = False
        elif not db_ok:
            sw_reason = db_err or "DB 매핑 오류"
            code_ok = False
        else:
            code_ok, code_err = _verify_rendered_barcodes(reopened_tpl, rows, pc_b)
            sw_reason = SW_PASS if code_ok else (code_err or "바코드 해독 오류")

    eff_ser = "pending" if signoff_stale else ser_state
    eff_phys = "pending" if signoff_stale else phys

    if sw_reason != SW_PASS:
        verdict = "이전 부적합"
    elif signoff_stale:
        verdict = "파일 변경·재확인"
    elif has_serial and eff_ser == "failed":
        verdict = "일련번호 중복 위험"
    elif eff_phys == "failed":
        verdict = "실물 스캔 불합격"
    elif has_serial and eff_ser != "passed":
        verdict = "재개 번호 대조 대기"
    elif eff_phys != "passed":
        verdict = "실물 출력·스캔 대기"
    else:
        verdict = FINAL_PASS

    return SlotEvaluation(
        slot=cfg.slot,
        category=cfg.category,
        has_template=True,
        has_excel=xls_path is not None,
        has_serial_rules=has_serial,
        checked_rows=len(rows) if db_ok else 0,
        geometry_ok=geom_ok,
        review_gate_ok=review_ok,
        portable_reopen_ok=True,
        db_mapping_ok=db_ok,
        barcode_roundtrip_ok=code_ok,
        software_reason=sw_reason,
        serial_status=eff_ser,
        physical_status=eff_phys,
        final_verdict=verdict,
    )


def evaluate_plan(folder: Path) -> tuple[MigrationPlan, list[SlotEvaluation]]:
    plan = load_plan(folder)
    evals = [evaluate_slot(folder, cfg) for cfg in plan.slots]
    return plan, evals


def _bool_ko(flag: bool, registered: bool) -> str:
    if not registered:
        return "—"
    return "통과" if flag else "확인 필요"


def _gate_ko(status: str, *, applicable: bool = True) -> str:
    if not applicable:
        return "해당 없음"
    return {"pending": "미실행", "passed": "통과", "failed": "불합격"}.get(status, "미실행")


def write_migration_markdown(path: Path, plan: MigrationPlan, evals: list[SlotEvaluation]) -> None:
    """Write a de-identified TEMPLATE_MIGRATION_CHECKLIST-compatible report."""
    if plan.planned_count < MIN_PLANNED or len(evals) != MAX_SLOTS:
        raise ValueError("계획 도안 수(최소 3건)와 전체 슬롯 평가 결과가 필요합니다.")
    registered = sum(1 for e in evals if e.has_template)
    sw_ok = sum(1 for e in evals if e.software_passed)
    full_ok = sum(1 for e in evals if e.fully_accepted)

    lines = [
        "# 고객 도안 이전·재열기·DB 재연결 대조 기록 (R6.2 내부 검수용)",
        "",
        "**주의: 본 문서는 비식별 내부 이전 검증 기록이며 고객 원본·엑셀 데이터·파일 경로·바코드 원문·발행 이력을 포함하지 않습니다.**",
        "명령 생성 또는 소프트웨어 검증 통과는 재개 일련번호 대조 및 실제 물리 라벨 출력·스캔 완료와 구분하여 기록합니다 (`docs/TEMPLATE_MIGRATION_CHECKLIST.md`, `R60.md`).",
        "",
        "## 1. 이전 검토 계획 대비 완료 집계",
        "",
        "| 구분 | 건수 | 비고 |",
        "| --- | --- | --- |",
        f"| 검토 목표(계획) 도안 수 | {plan.planned_count}건 | 최소 {MIN_PLANNED}건 이상 기준 |",
        f"| 실제 등록된 도안 수 | {registered}건 | 비공개 슬롯 기준 |",
        f"| 소프트웨어 이전·재열기·역판독 통과 | {sw_ok}건 | 203·300dpi 및 선행 0 검증 |",
        f"| 번호 대조 및 물리 출력·스캔 완료 | {full_ok}건 | 현장 별도 실측·재개 번호 게이트 |",
        f"| 계획 달성 판정 | {'계획 수량 충족' if full_ok >= plan.planned_count else '추가 검증 필요'} | 소프트웨어·번호·물리 분리 게이트 |",
        "",
        "## 2. 슬롯별 이전·재열기·DB 재연결 대조표",
        "",
        "| 슬롯 | 도안 분류 | 검증 행수 | 규격·원화 | 검수 게이트 | 다른 PC 재열기 | DB·선행 0 | 203·300dpi 해독 | 재개 번호 대조 | 실물 출력·스캔 | 최종 판정 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for ev in evals:
        if not ev.has_template and ev.slot > plan.planned_count:
            continue
        lines.append(
            f"| {ev.slot:02d} | {CATEGORY_LABELS[ev.category]} | {ev.checked_rows} | "
            f"{_bool_ko(ev.geometry_ok, ev.has_template)} | {_bool_ko(ev.review_gate_ok, ev.has_template)} | "
            f"{_bool_ko(ev.portable_reopen_ok, ev.has_template)} | {_bool_ko(ev.db_mapping_ok, ev.has_template)} | "
            f"{_bool_ko(ev.barcode_roundtrip_ok, ev.has_template)} | "
            f"{_gate_ko(ev.serial_status, applicable=ev.has_serial_rules)} | {_gate_ko(ev.physical_status)} | {ev.final_verdict} |"
        )
    lines.append("")

    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines))


def write_migration_csv(path: Path, plan: MigrationPlan, evals: list[SlotEvaluation]) -> None:
    """Exclusive CSV export with zero paths, filenames or cell payloads."""
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("슬롯", "분류", "계획포함", "검증행수", "소프트웨어검증", "재개번호대조", "실물출력스캔", "최종판정"))
        for ev in evals:
            in_plan = "계획" if ev.slot <= plan.planned_count else "추가"
            writer.writerow((
                ev.slot,
                CATEGORY_LABELS[ev.category],
                in_plan,
                ev.checked_rows,
                ev.software_reason,
                _gate_ko(ev.serial_status, applicable=ev.has_serial_rules),
                _gate_ko(ev.physical_status),
                ev.final_verdict,
            ))


def self_check(directory: Path) -> bool:
    """Offline self-test for portable reopen, Excel leading-zero guard, and physical gate separation."""
    from PIL import Image
    from .label_designer_app import _element, normalize_template

    with TemporaryDirectory(dir=directory, prefix="이전 점검 ") as temp:
        root = Path(temp)
        src_dir = root / "src"
        work_dir = root / "work"
        src_dir.mkdir()
        work_dir.mkdir()

        # 1. Valid migrated template with logo + DB-bound leading-zero Code128 + Korean won price
        (src_dir / "assets").mkdir()
        Image.new("RGB", (32, 20), "black").save(src_dir / "assets/logo.png")
        tpl = normalize_template({
            "version": 1,
            "label": {"width_mm": 60, "height_mm": 40},
            "elements": [
                dict(_element("image", "", 3, 3, 10, 6), image_path="assets/logo.png"),
                _element("text", "{상품명} {판매가}", 15, 3, 40, 6),
                dict(_element("barcode", "", 5, 14, 50, 16), barcode_type="code128", field="바코드"),
            ],
        })
        tpl_file = src_dir / "valid.cllabel"
        tpl_file.write_text(json.dumps(tpl, ensure_ascii=False), encoding="utf-8")

        wb_ok = Workbook()
        ws_ok = wb_ok.active
        ws_ok.title = "상품"
        ws_ok.append(["상품명", "판매가", "바코드"])
        ws_ok.append(["테스트품목", "4,600원", "00012345"])
        ws_ok.cell(row=2, column=3).number_format = "@"
        xls_ok = src_dir / "ok.xlsx"
        wb_ok.save(xls_ok)

        register_slot_template(work_dir, 1, tpl_file, base_dir=src_dir)
        register_slot_excel(work_dir, 1, xls_ok)
        update_slot_config(work_dir, 1, category="artwork_db", sheet_name="상품")

        # 2. Numeric barcode cell in Excel must be flagged for leading-zero risk
        wb_bad = Workbook()
        ws_bad = wb_bad.active
        ws_bad.append(["상품명", "판매가", "바코드"])
        ws_bad.append(["숫자서식위험", "4,600원", 12345])
        xls_bad = src_dir / "bad_num.xlsx"
        wb_bad.save(xls_bad)

        register_slot_template(work_dir, 2, tpl_file, base_dir=src_dir)
        register_slot_excel(work_dir, 2, xls_bad)

        _, evals = evaluate_plan(work_dir)
        if not evals[0].software_passed or evals[0].fully_accepted:
            return False
        if evals[0].final_verdict != "실물 출력·스캔 대기":
            return False
        if evals[1].software_passed or "선행 0" not in evals[1].software_reason:
            return False

        update_slot_config(work_dir, 1, physical_status="passed", record_token=True)
        _, evals2 = evaluate_plan(work_dir)
        if not evals2[0].fully_accepted:
            return False

        # Modifying the connected Excel file afterwards must invalidate prior physical approval
        wb_ok.active.append(["추가행", "5,000원", "00099999"])
        wb_ok.save(work_dir / "slots/01/data.xlsx")
        _, evals3 = evaluate_plan(work_dir)
        return evals3[0].software_passed and evals3[0].final_verdict == "파일 변경·재확인"
