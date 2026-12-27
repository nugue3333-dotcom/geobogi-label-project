"""R5.8 device-specific physical measurement and layout-order verification.

Strictly offline. Never stores or exports file paths, decoded barcode payloads,
image hashes, IP addresses, or customer identifiers. Does not grant public
hardware compatibility approval (see docs/PRODUCT_PACKAGES.md).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile, TemporaryDirectory

from PIL import Image, ImageDraw, ImageOps

COUNT = 30
PROFILE_FILE = "device_profile.json"
MEASURE_FILE = "measurements.json"

BRANDS = ("bixolon", "tsc", "zebra", "sewoo")
BRAND_LABELS = {
    "bixolon": "BIXOLON",
    "tsc": "TSC",
    "zebra": "Zebra",
    "sewoo": "SEWOO",
}
LANGUAGES_BY_BRAND = {
    "bixolon": ("slcs",),
    "tsc": ("tspl",),
    "zebra": ("zpl",),
    "sewoo": ("zpl",),
}
PHYSICAL_DPIS = (203, 300)
PRINT_METHODS = ("thermal_transfer", "direct_thermal")
RIBBON_TYPES = ("none", "wax", "wax_resin", "resin")
MEDIA_TYPES = ("gap", "black_mark", "continuous")
HANDLING_BY_BRAND = {
    "bixolon": ("tear_off", "cutter", "printer_default"),
    "tsc": ("tear_off", "cutter", "peeler"),
    "zebra": ("tear_off", "cutter", "peeler"),
    "sewoo": ("tear_off",),
}
CONNECTIONS = ("usb", "network", "serial", "windows_raw")
SCANNER_MODES = ("keyboard_wedge", "usb_hid", "serial_com")
CHECK_STATES = ("pending", "passed", "failed")

ORDER_MISMATCH = "코드 위치 순서 불일치"
VERDICT_PASS = "실측 적합"

_SAFE_TAG_RE = re.compile(r"^[A-Za-z0-9가-힣 _.\-]{0,32}$")
_FORBIDDEN_RE = re.compile(
    r"(?:AIza[\w-]{10,}|AQ\.[\w.-]{10,}|https?://|[\\/]|@|"
    r"\b\d{1,3}(?:\.\d{1,3}){3}\b|\d{10,})"
)


def _is_real_number(val: object) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


def _clean_tag(value: object, field_name: str, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} 형식을 확인하세요.")
    cleaned = value.strip()
    if required and not cleaned:
        raise ValueError(f"{field_name} 항목을 입력하세요.")
    if not _SAFE_TAG_RE.match(cleaned) or _FORBIDDEN_RE.search(cleaned):
        raise ValueError(f"{field_name}에는 경로, 주소, 긴 숫자 식별자를 넣을 수 없습니다.")
    return cleaned


@dataclass(frozen=True)
class DeviceProfile:
    brand: str
    model_tag: str
    language: str
    dpi: int
    print_method: str
    ribbon_type: str
    media_type: str
    media_tag: str
    target_width_mm: float
    target_height_mm: float
    gap_mm: float
    speed: int
    density: int
    media_handling: str
    connection: str
    scanner_mode: str
    tolerance_mm: float = 1.0


@dataclass(frozen=True)
class SampleMeasurement:
    number: int
    width_mm: float | None = None
    height_mm: float | None = None
    scanner_status: str = "pending"
    scanner_count: int | None = None
    visual_status: str = "pending"
    pair_token: str | None = None


@dataclass(frozen=True)
class DeviceEvaluation:
    number: int
    photo_matched: bool
    width_mm: float | None
    height_mm: float | None
    delta_w_mm: float | None
    delta_h_mm: float | None
    size_ok: bool | None
    scanner_status: str
    visual_status: str
    verdict: str

    @property
    def accepted(self) -> bool:
        return self.verdict == VERDICT_PASS


def validate_profile(profile: DeviceProfile) -> DeviceProfile:
    brand = profile.brand.strip().lower() if isinstance(profile.brand, str) else ""
    if brand not in BRANDS:
        raise ValueError("지원 제조사(bixolon, tsc, zebra, sewoo)를 선택하세요.")
    language = profile.language.strip().lower() if isinstance(profile.language, str) else ""
    if language not in LANGUAGES_BY_BRAND[brand]:
        raise ValueError(f"{BRAND_LABELS[brand]} 기종의 명령 언어를 확인하세요.")
    if type(profile.dpi) is not int or profile.dpi not in PHYSICAL_DPIS:
        raise ValueError("실제 헤드 해상도는 203 또는 300 dpi만 허용합니다(가상 200 dpi 제외).")
    method = profile.print_method.strip().lower() if isinstance(profile.print_method, str) else ""
    if method not in PRINT_METHODS:
        raise ValueError("인쇄 방식(열전사/감열)을 확인하세요.")
    ribbon = profile.ribbon_type.strip().lower() if isinstance(profile.ribbon_type, str) else ""
    if ribbon not in RIBBON_TYPES:
        raise ValueError("리본 종류를 확인하세요.")
    if method == "thermal_transfer" and ribbon == "none":
        raise ValueError("열전사 실측에는 리본 종류(wax, wax_resin, resin)를 지정해야 합니다.")
    if method == "direct_thermal" and ribbon != "none":
        raise ValueError("감열 실측에는 리본을 사용할 수 없습니다(none).")
    media_type = profile.media_type.strip().lower() if isinstance(profile.media_type, str) else ""
    if media_type not in MEDIA_TYPES:
        raise ValueError("용지 센서 방식(gap, black_mark, continuous)을 확인하세요.")
    handling = profile.media_handling.strip().lower() if isinstance(profile.media_handling, str) else ""
    if handling not in HANDLING_BY_BRAND[brand]:
        if brand == "sewoo" and handling in ("cutter", "peeler"):
            raise ValueError("SEWOO 기종은 별도 실물 승인 전까지 커터·필러를 사용할 수 없습니다.")
        raise ValueError(f"{BRAND_LABELS[brand]} 기종에서 지원하지 않는 후처리입니다.")
    connection = profile.connection.strip().lower() if isinstance(profile.connection, str) else ""
    if connection not in CONNECTIONS:
        raise ValueError("연결 방식(usb, network, serial, windows_raw)을 확인하세요.")
    scanner_mode = profile.scanner_mode.strip().lower() if isinstance(profile.scanner_mode, str) else ""
    if scanner_mode not in SCANNER_MODES:
        raise ValueError("스캐너 입력 방식(keyboard_wedge, usb_hid, serial_com)을 확인하세요.")

    model_tag = _clean_tag(profile.model_tag, "모델 구분", required=True)
    media_tag = _clean_tag(profile.media_tag, "용지·리본 구분", required=False)

    if not _is_real_number(profile.target_width_mm) or not (10.0 <= float(profile.target_width_mm) <= 300.0):
        raise ValueError("목표 라벨 가로 크기(10~300 mm)를 확인하세요.")
    if not _is_real_number(profile.target_height_mm) or not (10.0 <= float(profile.target_height_mm) <= 500.0):
        raise ValueError("목표 라벨 세로 크기(10~500 mm)를 확인하세요.")
    if not _is_real_number(profile.gap_mm) or not (0.0 <= float(profile.gap_mm) <= 20.0):
        raise ValueError("용지 간격(0~20 mm)을 확인하세요.")
    if media_type == "continuous" and float(profile.gap_mm) != 0.0:
        raise ValueError("연속 용지(continuous)의 간격은 0 mm여야 합니다.")
    if not _is_real_number(profile.tolerance_mm) or not (0.2 <= float(profile.tolerance_mm) <= 2.0):
        raise ValueError("치수 허용 오차는 0.2~2.0 mm 범위여야 합니다.")
    if type(profile.speed) is not int or not (1 <= profile.speed <= 14):
        raise ValueError("인쇄 속도(1~14)를 확인하세요.")
    if type(profile.density) is not int or not (1 <= profile.density <= 30):
        raise ValueError("인쇄 농도(1~30)를 확인하세요.")

    return DeviceProfile(
        brand=brand,
        model_tag=model_tag,
        language=language,
        dpi=profile.dpi,
        print_method=method,
        ribbon_type=ribbon,
        media_type=media_type,
        media_tag=media_tag,
        target_width_mm=round(float(profile.target_width_mm), 2),
        target_height_mm=round(float(profile.target_height_mm), 2),
        gap_mm=round(float(profile.gap_mm), 2),
        speed=profile.speed,
        density=profile.density,
        media_handling=handling,
        connection=connection,
        scanner_mode=scanner_mode,
        tolerance_mm=round(float(profile.tolerance_mm), 2),
    )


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


def save_profile(folder: Path, profile: DeviceProfile) -> DeviceProfile:
    checked = validate_profile(profile)
    _atomic_write_json(folder, PROFILE_FILE, asdict(checked))
    return checked


def load_profile(folder: Path) -> DeviceProfile | None:
    path = folder / PROFILE_FILE
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("기종 조건 파일 형식이 올바르지 않습니다.")
    allowed = set(DeviceProfile.__dataclass_fields__)
    if not set(raw).issubset(allowed):
        raise ValueError("기종 조건에 허용되지 않은 항목이 있습니다.")
    try:
        candidate = DeviceProfile(**raw)
    except TypeError as exc:
        raise ValueError("기종 조건 필수 항목이 누락되었습니다.") from exc
    return validate_profile(candidate)


def reading_order(detections: list) -> tuple[tuple[object, str, bytes], ...]:
    """Return top-to-bottom band, left-to-right reading order of detected barcodes.

    Invariant to uniform padding/translation and scale changes between original
    and rescan photos, while detecting vertical or horizontal position swaps of
    distinct barcode payloads.
    """
    if not detections:
        return ()
    entries = []
    for d in detections:
        left, top, right, bottom = d.box
        key = (d.code.format, d.code.symbology_identifier, bytes(d.code.bytes))
        entries.append((top, bottom, left, right, (top + bottom) / 2.0, (left + right) / 2.0, key))
    entries.sort(key=lambda item: (item[4], item[5]))

    bands: list[list[tuple]] = []
    for item in entries:
        top, bottom, _, _, cy, _, _ = item
        h = max(1, bottom - top)
        placed = False
        for band in bands:
            b_top = min(x[0] for x in band)
            b_bot = max(x[1] for x in band)
            b_h = max(1, b_bot - b_top)
            overlap = min(bottom, b_bot) - max(top, b_top)
            if overlap >= 0.35 * min(h, b_h):
                band.append(item)
                placed = True
                break
        if not placed:
            bands.append([item])

    bands.sort(key=lambda band: sum(x[4] for x in band) / len(band))
    ordered: list[tuple[object, str, bytes]] = []
    for band in bands:
        band.sort(key=lambda x: x[5])
        ordered.extend(x[6] for x in band)
    return tuple(ordered)


def pair_fingerprint(sig_original: bytes | None, sig_rescan: bytes | None) -> str | None:
    if sig_original is None or sig_rescan is None:
        return None
    return sha256(sig_original + b":" + sig_rescan).hexdigest()[:24]


def current_pair_token(folder: Path, number: int) -> str | None:
    from . import ai_field as field
    if not 1 <= number <= COUNT:
        raise ValueError("번호 범위를 확인하세요.")
    sigs: list[bytes] = []
    for side in field.SIDES:
        files = field.candidates(folder / side, number)
        if len(files) != 1:
            return None
        try:
            gray = field._gray(files[0])
        except field.ERRORS:
            return None
        sigs.append(sha256(gray.tobytes()).digest())
    return pair_fingerprint(sigs[0], sigs[1])


def validate_measurement(item: SampleMeasurement) -> SampleMeasurement:
    if type(item.number) is not int or not 1 <= item.number <= COUNT:
        raise ValueError("번호는 1~30 사이 정수여야 합니다.")
    w = item.width_mm
    h = item.height_mm
    if (w is None) != (h is None):
        raise ValueError("실측 가로와 세로 치수(mm)를 함께 입력하세요.")
    if w is not None:
        if not _is_real_number(w) or not (5.0 <= float(w) <= 350.0):
            raise ValueError("실측 가로 치수(5~350 mm)를 확인하세요.")
        if not _is_real_number(h) or not (5.0 <= float(h) <= 550.0):
            raise ValueError("실측 세로 치수(5~550 mm)를 확인하세요.")
        w = round(float(w), 2)
        h = round(float(h), 2)
    if item.scanner_status not in CHECK_STATES:
        raise ValueError("스캐너 판정 상태를 확인하세요.")
    if item.visual_status not in CHECK_STATES:
        raise ValueError("육안 검수 상태를 확인하세요.")
    sc = item.scanner_count
    if sc is not None and (type(sc) is not int or sc < 0 or sc > 200):
        raise ValueError("스캐너 확인 개수를 확인하세요.")
    token = item.pair_token
    if token is not None and (not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{24}", token)):
        raise ValueError("내부 사진 지문 형식이 올바르지 않습니다.")
    return SampleMeasurement(
        number=item.number,
        width_mm=w,
        height_mm=h,
        scanner_status=item.scanner_status,
        scanner_count=sc,
        visual_status=item.visual_status,
        pair_token=token,
    )


def load_measurements(folder: Path) -> list[SampleMeasurement]:
    path = folder / MEASURE_FILE
    defaults = [SampleMeasurement(i) for i in range(1, COUNT + 1)]
    if not path.exists():
        return defaults
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        raise ValueError("measurements.json 형식이 올바르지 않습니다.")
    by_num = {i: defaults[i - 1] for i in range(1, COUNT + 1)}
    allowed = set(SampleMeasurement.__dataclass_fields__)
    for entry in raw["items"]:
        if not isinstance(entry, dict) or not set(entry).issubset(allowed):
            raise ValueError("실측 기록에 허용되지 않은 항목이 있습니다.")
        checked = validate_measurement(SampleMeasurement(**entry))
        by_num[checked.number] = checked
    return [by_num[i] for i in range(1, COUNT + 1)]


def save_measurement(folder: Path, item: SampleMeasurement) -> SampleMeasurement:
    checked = validate_measurement(item)
    items = load_measurements(folder)
    items[checked.number - 1] = checked
    _atomic_write_json(
        folder,
        MEASURE_FILE,
        {"version": "5.8", "items": [asdict(m) for m in items]},
    )
    return checked


def verify_scanner_inputs(folder: Path, number: int, scanned_lines: list[str]) -> tuple[bool, int, str]:
    """Compare live handheld scanner lines in memory against the original sample.

    Preserves leading zeros and internal spaces verbatim; only trailing CR/LF
    terminators emitted by keyboard-wedge scanners are stripped. Raw barcode
    strings are never written to disk or returned in error messages.
    """
    from . import ai_field as field
    from .ai_bands import detect

    if not 1 <= number <= COUNT:
        raise ValueError("번호는 1~30 사이여야 합니다.")
    files = field.candidates(folder / "original", number)
    if len(files) != 1:
        return False, 0, "원본 사진 1장을 먼저 등록하세요."
    gray = field._gray(files[0])
    detections = detect(gray)
    if not detections:
        return False, 0, "원본 미판독"

    expected_bytes = Counter(bytes(d.code.bytes) for d in detections)
    normalized = [line.rstrip("\r\n") for line in scanned_lines if line.rstrip("\r\n") != ""]
    if not normalized:
        return False, 0, "스캔 입력 없음"
    actual_bytes = Counter(s.encode("utf-8") for s in normalized)
    total_expected = sum(expected_bytes.values())
    if len(normalized) != total_expected:
        return False, len(normalized), f"스캔 개수 불일치 ({len(normalized)}/{total_expected})"
    if actual_bytes != expected_bytes:
        return False, len(normalized), "스캐너 값 불일치 (선행 0·공백·데이터 확인)"
    return True, total_expected, "스캐너 실측 일치"


def _has_recorded_data(m: SampleMeasurement) -> bool:
    return (
        m.width_mm is not None
        or m.height_mm is not None
        or m.scanner_status != "pending"
        or m.visual_status != "pending"
    )


def evaluate_row(
    row,
    profile: DeviceProfile | None,
    measurement: SampleMeasurement,
    live_pair_token: str | None,
) -> DeviceEvaluation:
    if profile is None:
        return DeviceEvaluation(
            row.number, row.matched, measurement.width_mm, measurement.height_mm,
            None, None, None, measurement.scanner_status, measurement.visual_status,
            "기종 조건 필요",
        )

    if _has_recorded_data(measurement):
        if measurement.pair_token is None or live_pair_token != measurement.pair_token:
            return DeviceEvaluation(
                row.number, row.matched, measurement.width_mm, measurement.height_mm,
                None, None, None, measurement.scanner_status, measurement.visual_status,
                "사진 변경·재실측",
            )

    dw = dh = None
    size_ok = None
    if measurement.width_mm is not None and measurement.height_mm is not None:
        dw = round(measurement.width_mm - profile.target_width_mm, 2)
        dh = round(measurement.height_mm - profile.target_height_mm, 2)
        size_ok = abs(dw) <= profile.tolerance_mm + 1e-9 and abs(dh) <= profile.tolerance_mm + 1e-9

    if size_ok is False:
        verdict = "치수 오차 초과"
    elif measurement.scanner_status == "failed":
        verdict = "스캐너 불일치"
    elif measurement.visual_status == "failed":
        verdict = "육안 불합격"
    elif size_ok is None or measurement.scanner_status != "passed" or measurement.visual_status != "passed":
        verdict = "실측 대기"
    elif not row.matched:
        verdict = "사진 대조 확인"
    else:
        verdict = VERDICT_PASS

    return DeviceEvaluation(
        number=row.number,
        photo_matched=row.matched,
        width_mm=measurement.width_mm,
        height_mm=measurement.height_mm,
        delta_w_mm=dw,
        delta_h_mm=dh,
        size_ok=size_ok,
        scanner_status=measurement.scanner_status,
        visual_status=measurement.visual_status,
        verdict=verdict,
    )


def evaluate_all(folder: Path, rows: list) -> tuple[DeviceProfile | None, list[DeviceEvaluation]]:
    profile = load_profile(folder)
    measurements = load_measurements(folder)
    evaluations = []
    for row, m in zip(rows, measurements):
        token = current_pair_token(folder, row.number) if _has_recorded_data(m) else None
        evaluations.append(evaluate_row(row, profile, m, token))
    return profile, evaluations


def _state_ko(status: str) -> str:
    return {"pending": "미확인", "passed": "통과", "failed": "불합격"}.get(status, "미확인")


def write_acceptance_markdown(
    path: Path,
    profile: DeviceProfile,
    rows: list,
    evaluations: list[DeviceEvaluation],
) -> None:
    """Write a de-identified DEVICE_ACCEPTANCE_RECORD-compatible summary.

    Exclusive file creation. Never writes paths, filenames, raw barcode strings,
    or image hashes.
    """
    checked = validate_profile(profile)
    if len(rows) != COUNT or len(evaluations) != COUNT:
        raise ValueError("30쌍 전체 판정 결과가 필요합니다.")
    photo_ok = sum(1 for r in rows if r.matched)
    device_ok = sum(1 for e in evaluations if e.accepted)

    lines = [
        "# 기종별 실물 라벨 실측 기록 (R5.9 내부 검수용)",
        "",
        "**주의: 본 문서는 내부 기종별 실측 기록이며 공개 호환성 승인이나 인증 결과가 아닙니다.**",
        "**현재 공개 승인 모델은 없습니다 (`docs/PRODUCT_PACKAGES.md` 기준).**",
        "파일 경로, 사진, 바코드 원문 데이터 및 이미지 해시는 본 기록에 포함되지 않습니다.",
        "",
        "## 1. 장비 및 매체 조건",
        "",
        "| 항목 | 기록 |",
        "| --- | --- |",
        f"| 제조사 / 내부 구분 | {BRAND_LABELS[checked.brand]} / {checked.model_tag} |",
        f"| 명령 언어 / 실제 헤드 DPI | {checked.language.upper()} / {checked.dpi} dpi |",
        f"| 인쇄 방식 / 리본 | {checked.print_method} / {checked.ribbon_type} |",
        f"| 용지 센서 / 매체 구분 | {checked.media_type} / {checked.media_tag or '-'} |",
        f"| 목표 규격 / 간격 / 허용 오차 | {checked.target_width_mm:g} × {checked.target_height_mm:g} mm / 간격 {checked.gap_mm:g} mm / ±{checked.tolerance_mm:g} mm |",
        f"| 속도 / 농도 / 후처리 | 속도 {checked.speed} / 농도 {checked.density} / {checked.media_handling} |",
        f"| 연결 방식 / 스캐너 입력 | {checked.connection} / {checked.scanner_mode} |",
        f"| 사진 판독 일치 / 기종 실측 적합 | {photo_ok}/{COUNT}쌍 / {device_ok}/{COUNT}쌍 |",
        "",
        "## 2. 30쌍 번호별 사진 대조 및 실측 요약",
        "",
        "| 번호 | 기준 수 | 사진 대조 | 치수 편차(가로/세로 mm) | 현장 스캐너 | 육안·표기·품질 | 최종 기종 판정 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r, ev in zip(rows, evaluations):
        if ev.delta_w_mm is not None and ev.delta_h_mm is not None:
            delta_str = f"{ev.delta_w_mm:+.2f} / {ev.delta_h_mm:+.2f}"
        else:
            delta_str = "미측정"
        exp_str = str(r.expected) if r.expected is not None else "—"
        lines.append(
            f"| {r.number:02d} | {exp_str} | {r.reason} | {delta_str} | "
            f"{_state_ko(ev.scanner_status)} | {_state_ko(ev.visual_status)} | {ev.verdict} |"
        )
    lines.append("")

    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines))


def self_check(directory: Path) -> bool:
    """Offline self-test covering layout swap detection, tolerance gate and photo-tamper invalidation."""
    from . import ai_field as field
    from .barcode_engine import render_barcode

    with TemporaryDirectory(dir=directory, prefix="기종 점검 ") as temp:
        root = Path(temp)
        for side in field.SIDES:
            (root / side).mkdir()

        top_bar = render_barcode("code128", "000111").convert("L")
        bot_bar = render_barcode("code128", "000222").convert("L")
        w = max(top_bar.width, bot_bar.width) + 80
        h = top_bar.height + bot_bar.height + 120

        orig = Image.new("L", (w, h), 255)
        orig.paste(top_bar, (40, 25))
        orig.paste(bot_bar, (40, 75 + top_bar.height))
        orig.save(root / "original/01.png")

        aligned = ImageOps.expand(orig, border=14, fill=255)
        aligned.save(root / "rescan/01.png")
        field.set_count(root, 1, 2)

        swapped_orig = Image.new("L", (w, h), 255)
        bar_c = render_barcode("code128", "000333").convert("L")
        bar_d = render_barcode("code128", "000444").convert("L")
        swapped_orig.paste(bar_c, (40, 25))
        swapped_orig.paste(bar_d, (40, 75 + bar_c.height))
        swapped = Image.new("L", (w, h), 255)
        swapped.paste(bar_d, (40, 25))
        swapped.paste(bar_c, (40, 75 + bar_d.height))
        swapped_orig.save(root / "original/02.png")
        ImageOps.expand(swapped, border=10, fill=255).save(root / "rescan/02.png")
        field.set_count(root, 2, 2)

        rows = field.compare(root, field.load_counts(root))
        if not rows[0].matched or rows[1].reason != ORDER_MISMATCH:
            return False

        prof = save_profile(
            root,
            DeviceProfile(
                brand="bixolon", model_tag="SLCS-TT", language="slcs", dpi=300,
                print_method="thermal_transfer", ribbon_type="wax_resin",
                media_type="gap", media_tag="ART-100", target_width_mm=100.0,
                target_height_mm=100.0, gap_mm=3.0, speed=4, density=12,
                media_handling="tear_off", connection="usb",
                scanner_mode="keyboard_wedge", tolerance_mm=1.0,
            ),
        )
        ok_scan, cnt, _ = verify_scanner_inputs(root, 1, ["000111\r\n", "000222\n"])
        if not ok_scan or cnt != 2:
            return False
        token = current_pair_token(root, 1)
        save_measurement(
            root,
            SampleMeasurement(
                number=1, width_mm=100.2, height_mm=99.8,
                scanner_status="passed", scanner_count=cnt,
                visual_status="passed", pair_token=token,
            ),
        )
        _, evals = evaluate_all(root, rows)
        if not evals[0].accepted or evals[1].accepted:
            return False

        # Modifying the rescan photo after measurement must invalidate prior approval
        tampered = aligned.copy()
        ImageDraw.Draw(tampered).point((0, 0), fill=250)
        tampered.save(root / "rescan/01.png")
        _, evals_after = evaluate_all(root, rows)
        if evals_after[0].verdict != "사진 변경·재실측":
            return False
        return prof.dpi == 300
