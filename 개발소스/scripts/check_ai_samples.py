"""Offline barcode checks. Run from 개발소스 with --synthetic or --field DIR.

실물은 DIR/original/01.png ~ 30.png, DIR/rescan/01.png ~ 30.png로 구성합니다.
각 쌍은 같은 값을 인쇄한 고정 샘플이어야 합니다. jpg, jpeg, tif, tiff, bmp도 지원합니다.
DIR/counts.txt에 사람이 센 바코드 개수를 01부터 순서대로 한 줄에 하나씩 적어야
양쪽에서 같은 바코드가 누락된 경우도 확인할 수 있습니다. 코드 위치, 문자 및
실제 스캐너 검수는 별도입니다. 이 도구는 파일 쓰기, 전송, 인쇄를 하지 않습니다.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import math
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image, ImageOps
import zxingcpp as zx

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


COUNT = 30
FORMATS = {
    "ean13": zx.BarcodeFormat.EAN13,
    "code128": zx.BarcodeFormat.Code128,
    "code39": zx.BarcodeFormat.Code39,
    "qr": zx.BarcodeFormat.QRCode,
    "datamatrix": zx.BarcodeFormat.DataMatrix,
}
MAX_ERROR_MM = 0.8  # 합성 회귀검사 기준. 현장 프린터 허용 오차와 무관합니다.


def _codes(image):
    from barcode_label_automation.ai_bands import detect
    if not isinstance(image, Image.Image):
        image = Image.fromarray(image)
    return Counter(
        (d.code.format, d.code.symbology_identifier, bytes(d.code.bytes))
        for d in detect(image.convert("L"))
    )


def _sample(index):
    row, column = divmod(index, len(FORMATS))
    kind = tuple(FORMATS)[column]
    # Same bytes for EAN-13 and Code 128. Guessing by length must fail.
    digits = f"8801234500{row:02d}"
    check = -sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(digits)) % 10
    value = {
        "ean13": digits + str(check),
        "code128": digits + str(check),
        "code39": f"00B-{row:02d}",
        "qr": f"LOT 00{row} A",
        "datamatrix": f"00042-{row:02d}",
    }[kind]
    return kind, value, (203 if index % 2 == 0 else 300)


def _symbol(kind, value, scale):
    code = zx.create_barcode(value, FORMATS[kind])
    return np.asarray(zx.write_barcode_to_image(code, scale=scale)).copy()


def _scene(index):
    """Known corners and a synthetic candidate. No model, printer or scanner."""
    # Keep the synthetic fixture usable without a project checkout.
    def mm_to_dots(mm, dpi):
        return round(float(mm) / 25.4 * dpi)

    kind, value, dpi = _sample(index)
    size = (90 + 5 * (index % 3), 50 + 5 * (index % 4))
    width, height = (mm_to_dots(mm, dpi) for mm in size)
    scale = 3 if dpi == 203 else 4
    square = kind in ("qr", "datamatrix")
    symbol = _symbol(kind, value, scale * (2 if square else 1))
    turns = index // 5 % 4 if square else 2 * (index // 5 % 2)
    symbol = np.rot90(symbol, turns)
    sh, sw = symbol.shape
    x = round((width - sw) * (0.25 + (index % 3) / 4))
    y = round((height - sh) * (0.3 + (index % 5) / 10))
    flat = np.full((height, width), 255, dtype=np.uint8)
    flat[y:y + sh, x:x + sw] = symbol
    ys, xs = np.nonzero(symbol == 0)
    candidate = dict(
        id="synthetic", type="qr" if kind == "qr" else "barcode",
        text=value, barcode_type=kind, barcode_options={"human_readable": False},
        rotation=(-90 * turns) % 360,
        x=float(x + xs.min()) * size[0] / width, y=float(y + ys.min()) * size[1] / height,
        width=float(np.ptp(xs) + 1) * size[0] / width, height=float(np.ptp(ys) + 1) * size[1] / height,
    )
    # Tilt, keystone and translation vary independently of the payload.
    source = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
    offset = width * (0.02 + (index % 4) * 0.009)
    tilt = (1 if index % 2 else -1) * height * (0.04 + 0.012 * (index // 5))
    target = source + np.float32([[offset, -tilt], [0, tilt], [-offset, tilt / 2], [0, 0]]) + 85
    matrix = cv2.getPerspectiveTransform(source, target)
    photo = cv2.warpPerspective(flat, matrix, (width + 170, height + 170), borderValue=55)
    return Image.fromarray(photo).convert("RGB"), target.tolist(), size, candidate, scale


def _center(element):
    return (element["x"] + element["width"] / 2, element["y"] + element["height"] / 2)


def _check_corrected(corrected, size, candidate, scale):
    from barcode_label_automation.ai_vision import reconcile

    kind, value = candidate["barcode_type"], candidate["text"]
    decoded = _codes(corrected)
    if sum(decoded.values()) != 1:
        raise ValueError("보정본 판독 수 오류")
    fmt, aim, raw = next(iter(decoded))
    if fmt != FORMATS[kind] or raw != value.encode("ascii"):
        raise ValueError("보정본 종류 또는 원문 불일치")
    # A shifted mock estimate must not be kept as the measured position.
    shifted = dict(candidate, x=candidate["x"] + 1.3, y=candidate["y"] - 1.0, rotation=0)
    elements, _ = reconcile(corrected, [shifted], *size)
    if len(elements) != 1 or elements[0].get("ai_code_status") != "matched":
        raise ValueError("교차 검증 실패")
    result = elements[0]
    if result["barcode_type"] != kind or result["text"] != value:
        raise ValueError("저장 후보 불일치")
    metadata = result["barcode_recognition"]
    if metadata["raw_hex"] != raw.hex() or metadata["aim"] != aim:
        raise ValueError("원문 바이트 또는 AIM 불일치")
    if result["rotation"] != candidate["rotation"] or result["review_confirmed"] is not False:
        raise ValueError("회전 또는 검수 상태 오류")
    # Independent ZXing re-encoding in memory, not a Zint or printer output.
    rerendered = _symbol(result["barcode_type"], result["text"], scale)
    if _codes(np.rot90(rerendered, -result["rotation"] // 90).copy()) != decoded:
        raise ValueError("모의 재판독 불일치")
    return math.dist(_center(candidate), _center(result))


def synthetic_case(index):
    """Worst center offset in mm across auto-detection and explicit corners."""
    from barcode_label_automation.ai_vision import rectify

    photo, corners, size, candidate, scale = _scene(index)
    offsets = []
    for points in (None, corners):
        corrected, _ = rectify(photo, *size, corners=points)
        if corrected is photo:
            raise ValueError("보정 실패")
        offsets.append(_check_corrected(corrected, size, candidate, scale))
    return max(offsets)


def _read_sample(directory, number):
    from barcode_label_automation.ai_field import read_sample
    return read_sample(directory, number)


def check_field(directory):
    """Strict CLI. Partial results are available in the field window."""
    from barcode_label_automation.ai_field import load_counts, compare
    try:
        counts = load_counts(directory)
    except (ValueError, OSError):
        print("counts.txt 형식 오류 · 양의 정수를 한 줄에 하나씩 30줄 입력하세요.")
        return 2
    if not all(counts):
        print("counts.txt에 원본별 바코드 수 30개를 입력하세요.")
        return 2
    rows = compare(directory, counts, reader=_read_sample)
    for row in rows:
        print(f"{row.number:02d}  원본 {row.original}  재촬영 {row.rescan}  {row.reason}")
    matched = sum(r.matched for r in rows)
    print(f"원본과 출력 재스캔 이미지의 판독 결과 일치 {matched}/{COUNT}쌍")
    print("실물 위치·문자와 현장 스캐너 판독은 별도 확인이 필요합니다.")
    return 0 if matched == COUNT else 1


def check_device(directory):
    """Strict 30-pair device measurement gate (photo match + physical mm + scanner + visual)."""
    from barcode_label_automation.ai_device import evaluate_all, load_profile
    from barcode_label_automation.ai_field import compare, load_counts
    try:
        counts = load_counts(directory)
        profile = load_profile(directory)
    except (ValueError, OSError):
        print("counts.txt 또는 기종 조건 파일 형식을 확인하세요.")
        return 2
    if not all(counts) or profile is None:
        print("counts.txt 30줄과 기종 조건(device_profile.json)을 모두 먼저 설정하세요.")
        return 2
    rows = compare(directory, counts, reader=_read_sample)
    _, evals = evaluate_all(directory, rows)
    for row, ev in zip(rows, evals):
        print(f"{row.number:02d}  사진 {row.reason}  실측 {ev.verdict}")
    photo_ok = sum(r.matched for r in rows)
    device_ok = sum(ev.accepted for ev in evals)
    print(f"사진 판독 일치 {photo_ok}/{COUNT}쌍 · 기종 실측 적합 {device_ok}/{COUNT}쌍")
    print("내부 실측 기록이며 공개 호환성 승인이 아닙니다.")
    return 0 if (photo_ok == COUNT and device_ok == COUNT) else 1


def check_synthetic():
    print("합성 30종 · 모서리 자동 검출과 수동 지정 중 큰 오차 · 모의 후보 · 모델 호출·실물 인쇄 없음")
    count = 0
    errors = []
    for i in range(COUNT):
        kind, _, dpi = _sample(i)
        try:
            distance = synthetic_case(i)
            errors.append(distance)
            passed = distance <= MAX_ERROR_MM
            count += passed
            detail = f"중심 오차 {distance:.3f} mm  " + ("통과" if passed else "초과")
        except (ValueError, RuntimeError, cv2.error, KeyError):
            detail = "검사 실패"
        print(f"{i + 1:02d}  {kind:<10}  {dpi} dpi  {detail}")
    print(f"합성 검사 {count}/{COUNT} 통과. 합성 중심 오차 기준 {MAX_ERROR_MM} mm 이하.")
    if errors:
        print(f"측정 {len(errors)}건 · 최대 {max(errors):.3f} mm · 평균 {sum(errors)/len(errors):.3f} mm")
    return 0 if count == COUNT else 1



def _photo_read(path):
    from barcode_label_automation.ai_bands import detect
    with Image.open(path) as src:
        if getattr(src, "n_frames", 1) != 1:
            raise ValueError("한 장씩 저장 필요")
        gray = ImageOps.exif_transpose(src).convert("L")
    hits = detect(gray)
    codes = Counter((d.code.format.name, d.code.symbology_identifier, bytes(d.code.bytes)) for d in hits)
    signature = hashlib.sha256(gray.tobytes()).digest()
    return signature, codes, sum(hit.parent is not None for hit in hits)


def check_photos(files, expected=None):
    """Read the full photos. Never emit source paths, payloads or their hashes."""
    if len(files) not in (1, 2) or (expected is not None and expected < 1):
        print("사진을 한 장 또는 두 장 선택하고 기준 개수는 1 이상으로 지정하세요.")
        return 2
    try:
        scans = [_photo_read(path) for path in files]
    except (OSError, RuntimeError, ValueError, Image.DecompressionBombError):
        print("사진을 읽지 못했습니다. 파일 형식과 이미지 크기를 확인하세요.")
        return 2
    for i, (_, codes, split) in enumerate(scans, 1):
        formats = Counter()
        for (fmt, _, _), n in codes.items():
            formats[fmt] += n
        summary = " · ".join(f"{k} {v}개" for k, v in sorted(formats.items()))
        print(f"사진 {i}  판독 {sum(codes.values())}개  /  분리 판독 포함 {split}개  {summary}")
    if any(not codes for _, codes, _ in scans):
        print("미판독된 사진이 있습니다.")
        return 1
    if expected is not None and any(sum(c.values()) != expected for _, c, _ in scans):
        print("기준 개수와 일치하지 않습니다. 사진 속 바코드 전체를 확인하세요.")
        return 1
    if len(scans) == 2:
        if scans[0][0] == scans[1][0]:
            print("같은 이미지입니다. 새로 촬영한 사진으로 대조하세요.")
            return 1
        if scans[0][1] != scans[1][1]:
            print("두 사진의 종류·AIM·원문 또는 중복 개수가 다릅니다.")
            return 1
        print("두 사진에서 판독한 종류·AIM·원문·개수가 일치합니다.")
    if expected is None:
        print("기준 개수를 입력하지 않아 공통 누락을 확인할 수 없습니다.")
    print("실물 검증은 별도입니다. 코드 위치와 원문 표기, 현장 스캐너 판독을 대조하세요.")
    return 0


def photo_dialog(files):
    import tkinter as tk
    from tkinter import filedialog, simpledialog
    app = tk.Tk()
    app.withdraw()
    try:
        if not files:
            files = filedialog.askopenfilenames(title="원본 한 장 또는 원본과 재촬영 사진 두 장 선택",
                                                 filetypes=[("사진", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff")])
        if len(files) not in (1, 2):
            print("사진을 한 장 또는 두 장 선택하세요.")
            return 2
        count = simpledialog.askinteger("바코드 개수", "원본 라벨 한 장의 바코드 개수 (같은 값도 따로 셉니다)",
                                        minvalue=1, parent=app)
    finally:
        app.destroy()
    if count is None:
        print("검사를 취소했습니다.")
        return 2
    return check_photos(files, count)


def check_migration(directory):
    """Strict customer template migration gate (>=3 planned + software + serial resume + physical)."""
    from barcode_label_automation.ai_migration import MIN_PLANNED, evaluate_plan
    try:
        plan, evals = evaluate_plan(directory)
    except (ValueError, OSError):
        print("migration_plan.json 형식 또는 슬롯 폴더 구성을 확인하세요.")
        return 2
    if plan.planned_count < MIN_PLANNED:
        print(f"이전 검토 계획 도안 수는 최소 {MIN_PLANNED}건 이상이어야 합니다.")
        return 2
    registered = [ev for ev in evals if ev.has_template]
    if not registered:
        print("등록된 이전 도안이 없습니다.")
        return 2
    for ev in evals:
        if ev.has_template or ev.slot <= plan.planned_count:
            print(
                f"{ev.slot:02d}  소프트웨어 {ev.software_reason}  "
                f"번호대조 {ev.serial_status if ev.has_serial_rules else 'n/a'}  "
                f"실물 {ev.physical_status}  최종 {ev.final_verdict}"
            )
    sw_ok = sum(ev.software_passed for ev in evals)
    full_ok = sum(ev.fully_accepted for ev in evals)
    print(f"검토 목표 {plan.planned_count}건 · 소프트웨어 적합 {sw_ok}건 · 번호·실물 확인 완료 {full_ok}건")
    if any(ev.has_template and not ev.software_passed for ev in evals) or sw_ok < plan.planned_count:
        return 2
    return 0 if full_ok >= plan.planned_count else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--synthetic", action="store_true", help="합성 라벨 30종 검사")
    group.add_argument("--field", type=Path, metavar="DIR", help="원본과 출력물 재스캔 이미지 30쌍 비교")
    group.add_argument("--device", type=Path, metavar="DIR", help="기종별 30쌍 실물 측정·스캐너 대조")
    group.add_argument("--migration", type=Path, metavar="DIR", help="고객 도안 이전·재열기·DB 재연결 대조")
    group.add_argument("--photo", nargs="*", type=Path, help="원본 사진 1장 또는 비교 사진 2장")
    parser.add_argument("--expected", type=int, help="라벨당 기준 개수")
    parser.add_argument("--dialog", action="store_true", help="사진·기준 개수 선택 창 표시")
    args = parser.parse_args()
    if args.photo is not None:
        return photo_dialog(args.photo) if args.dialog else check_photos(args.photo, args.expected)
    if args.expected is not None or args.dialog:
        parser.error("--expected 또는 --dialog는 --photo와 함께 사용하세요.")
    if args.synthetic:
        return check_synthetic()
    if args.device is not None:
        return check_device(args.device)
    if args.migration is not None:
        return check_migration(args.migration)
    return check_field(args.field)


if __name__ == "__main__":
    raise SystemExit(main())
