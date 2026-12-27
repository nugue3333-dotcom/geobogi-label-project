"""R5.8 device condition and physical measurement dialogs.

Offline only. Never transmits to a printer or writes raw barcode values to disk.
"""
from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from . import ai_device as dev

STATE_TO_KO = {"pending": "미확인", "passed": "통과", "failed": "불합격"}
KO_TO_STATE = {v: k for k, v in STATE_TO_KO.items()}


def profile_summary(profile: dev.DeviceProfile | None) -> str:
    if profile is None:
        return "기종 조건: 미설정 ([기종 조건 설정]에서 헤드 DPI·매체·목표 규격을 먼저 저장하세요)"
    brand = dev.BRAND_LABELS[profile.brand]
    return (
        f"기종 조건: {brand} ({profile.model_tag}) · {profile.language.upper()} {profile.dpi}dpi · "
        f"{profile.print_method}/{profile.ribbon_type} · "
        f"{profile.target_width_mm:g}×{profile.target_height_mm:g}mm (±{profile.tolerance_mm:g}mm) · "
        f"속도 {profile.speed}/농도 {profile.density} · {profile.media_handling}"
    )


def edit_profile_dialog(parent: tk.Misc, folder: Path) -> dev.DeviceProfile | None:
    existing = None
    try:
        existing = dev.load_profile(folder)
    except (OSError, ValueError):
        existing = None

    win = tk.Toplevel(parent)
    win.title("기종 및 매체 실측 조건 설정")
    win.transient(parent)
    win.grab_set()
    frame = ttk.Frame(win, padding=14)
    frame.pack(fill="both", expand=True)

    ttk.Label(
        frame,
        text="경로·IP·바코드 원문·고객 식별자는 입력하지 마세요. 내부 실측 기록이며 공개 호환 승인이 아닙니다.",
        wraplength=480,
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))

    vars_map: dict[str, tk.StringVar] = {}
    defaults = {
        "brand": existing.brand if existing else "bixolon",
        "model_tag": existing.model_tag if existing else "SLCS-TEST",
        "language": existing.language if existing else "slcs",
        "dpi": str(existing.dpi if existing else 203),
        "print_method": existing.print_method if existing else "thermal_transfer",
        "ribbon_type": existing.ribbon_type if existing else "wax_resin",
        "media_type": existing.media_type if existing else "gap",
        "media_tag": existing.media_tag if existing else "ART-100",
        "target_width_mm": f"{existing.target_width_mm:g}" if existing else "100",
        "target_height_mm": f"{existing.target_height_mm:g}" if existing else "100",
        "gap_mm": f"{existing.gap_mm:g}" if existing else "3",
        "tolerance_mm": f"{existing.tolerance_mm:g}" if existing else "1.0",
        "speed": str(existing.speed if existing else 4),
        "density": str(existing.density if existing else 10),
        "media_handling": existing.media_handling if existing else "tear_off",
        "connection": existing.connection if existing else "usb",
        "scanner_mode": existing.scanner_mode if existing else "keyboard_wedge",
    }
    for k, v in defaults.items():
        vars_map[k] = tk.StringVar(master=win, value=v)

    fields: list[tuple[str, str, tuple[str, ...] | None]] = [
        ("제조사", "brand", dev.BRANDS),
        ("내부 모델 구분(비식별)", "model_tag", None),
        ("명령 언어", "language", ("slcs", "tspl", "zpl")),
        ("실제 헤드 해상도(dpi)", "dpi", ("203", "300")),
        ("인쇄 방식", "print_method", dev.PRINT_METHODS),
        ("리본 종류", "ribbon_type", dev.RIBBON_TYPES),
        ("용지 센서", "media_type", dev.MEDIA_TYPES),
        ("용지·매체 구분(선택)", "media_tag", None),
        ("목표 가로(mm)", "target_width_mm", None),
        ("목표 세로(mm)", "target_height_mm", None),
        ("용지 간격(mm)", "gap_mm", None),
        ("치수 허용 오차(±mm)", "tolerance_mm", None),
        ("인쇄 속도(1~14)", "speed", None),
        ("인쇄 농도(1~30)", "density", None),
        ("후처리 방식", "media_handling", ("tear_off", "cutter", "peeler", "printer_default")),
        ("프린터 연결 방식", "connection", dev.CONNECTIONS),
        ("스캐너 입력 방식", "scanner_mode", dev.SCANNER_MODES),
    ]
    widgets: dict[str, tk.Widget] = {}
    for idx, (label_text, key, choices) in enumerate(fields, start=1):
        ttk.Label(frame, text=label_text).grid(row=idx, column=0, sticky="w", padx=(0, 10), pady=2)
        if choices is not None:
            w = ttk.Combobox(frame, textvariable=vars_map[key], values=choices, state="readonly", width=26)
        else:
            w = ttk.Entry(frame, textvariable=vars_map[key], width=28)
        w.grid(row=idx, column=1, sticky="ew", pady=2)
        widgets[key] = w

    def sync_brand(*_args) -> None:
        b = vars_map["brand"].get()
        if b in dev.LANGUAGES_BY_BRAND:
            vars_map["language"].set(dev.LANGUAGES_BY_BRAND[b][0])
        allowed_h = dev.HANDLING_BY_BRAND.get(b, ("tear_off",))
        if vars_map["media_handling"].get() not in allowed_h:
            vars_map["media_handling"].set(allowed_h[0])

    def sync_method(*_args) -> None:
        m = vars_map["print_method"].get()
        if m == "direct_thermal":
            vars_map["ribbon_type"].set("none")
        elif vars_map["ribbon_type"].get() == "none":
            vars_map["ribbon_type"].set("wax_resin")

    vars_map["brand"].trace_add("write", sync_brand)
    vars_map["print_method"].trace_add("write", sync_method)

    saved_result: list[dev.DeviceProfile] = []

    def on_save() -> None:
        try:
            candidate = dev.DeviceProfile(
                brand=vars_map["brand"].get(),
                model_tag=vars_map["model_tag"].get(),
                language=vars_map["language"].get(),
                dpi=int(vars_map["dpi"].get().strip()),
                print_method=vars_map["print_method"].get(),
                ribbon_type=vars_map["ribbon_type"].get(),
                media_type=vars_map["media_type"].get(),
                media_tag=vars_map["media_tag"].get(),
                target_width_mm=float(vars_map["target_width_mm"].get().strip()),
                target_height_mm=float(vars_map["target_height_mm"].get().strip()),
                gap_mm=float(vars_map["gap_mm"].get().strip()),
                speed=int(vars_map["speed"].get().strip()),
                density=int(vars_map["density"].get().strip()),
                media_handling=vars_map["media_handling"].get(),
                connection=vars_map["connection"].get(),
                scanner_mode=vars_map["scanner_mode"].get(),
                tolerance_mm=float(vars_map["tolerance_mm"].get().strip()),
            )
            saved = dev.save_profile(folder, candidate)
        except (ValueError, OSError) as exc:
            messagebox.showwarning("기종 조건 확인", str(exc), parent=win)
            return
        saved_result.append(saved)
        win.destroy()

    btns = ttk.Frame(frame)
    btns.grid(row=len(fields) + 1, column=0, columnspan=2, sticky="e", pady=(12, 0))
    win._save_button = ttk.Button(btns, text="기종 조건 저장", command=on_save)
    win._save_button.pack(side="left", padx=(0, 6))
    ttk.Button(btns, text="조건 설정 취소", command=win.destroy).pack(side="left")
    win.vars_map = vars_map

    win.wait_window()
    return saved_result[0] if saved_result else None


def edit_measurement_dialog(
    parent: tk.Misc,
    folder: Path,
    number: int,
    profile: dev.DeviceProfile | None,
) -> dev.SampleMeasurement | None:
    if profile is None:
        messagebox.showinfo("기종 조건 필요", "먼저 [기종 조건 설정]에서 목표 라벨 규격과 해상도를 저장하세요.", parent=parent)
        return None
    current = dev.load_measurements(folder)[number - 1]
    token = dev.current_pair_token(folder, number)
    if token is None:
        messagebox.showinfo("사진 등록 필요", f"{number:02d}번 원본과 출력 재촬영 사진을 각각 1장씩 먼저 등록하세요.", parent=parent)
        return None

    win = tk.Toplevel(parent)
    win.title(f"{number:02d}번 기종 실측 및 현장 스캐너 확인")
    win.transient(parent)
    win.grab_set()
    frame = ttk.Frame(win, padding=14)
    frame.pack(fill="both", expand=True)

    ttk.Label(
        frame,
        text=(
            f"목표 규격: {profile.target_width_mm:g} × {profile.target_height_mm:g} mm "
            f"(허용 ±{profile.tolerance_mm:g} mm) · 스캔 입력 원문은 메모리에만 대조되며 파일에 저장되지 않습니다."
        ),
        wraplength=500,
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))

    w_var = tk.StringVar(master=win, value="" if current.width_mm is None else f"{current.width_mm:g}")
    h_var = tk.StringVar(master=win, value="" if current.height_mm is None else f"{current.height_mm:g}")
    scan_state_var = tk.StringVar(master=win, value=STATE_TO_KO.get(current.scanner_status, "미확인"))
    vis_state_var = tk.StringVar(master=win, value=STATE_TO_KO.get(current.visual_status, "미확인"))
    scan_msg_var = tk.StringVar(master=win, value="스캐너 입력칸에 한 줄씩 스캔한 뒤 [스캐너 입력 대조]를 누르세요.")
    scan_count_holder: list[int | None] = [current.scanner_count]

    ttk.Label(frame, text="실측 가로(mm)").grid(row=1, column=0, sticky="w", pady=3)
    ttk.Entry(frame, textvariable=w_var, width=24).grid(row=1, column=1, sticky="w", pady=3)

    ttk.Label(frame, text="실측 세로(mm)").grid(row=2, column=0, sticky="w", pady=3)
    ttk.Entry(frame, textvariable=h_var, width=24).grid(row=2, column=1, sticky="w", pady=3)

    ttk.Label(frame, text="현장 스캐너 스캔값(줄 단위)").grid(row=3, column=0, sticky="nw", pady=3)
    scan_box = tk.Text(frame, width=34, height=4)
    scan_box.grid(row=3, column=1, sticky="ew", pady=3)

    def on_verify_scan() -> None:
        lines = scan_box.get("1.0", "end").splitlines()
        ok, cnt, msg = dev.verify_scanner_inputs(folder, number, lines)
        scan_count_holder[0] = cnt
        scan_state_var.set("통과" if ok else "불합격")
        scan_msg_var.set(msg)
        scan_box.delete("1.0", "end")

    scan_btn_row = ttk.Frame(frame)
    scan_btn_row.grid(row=4, column=1, sticky="w", pady=(2, 4))
    win._verify_scan_button = ttk.Button(scan_btn_row, text="스캐너 입력 대조", command=on_verify_scan)
    win._verify_scan_button.pack(side="left")
    ttk.Label(frame, textvariable=scan_msg_var, wraplength=420).grid(row=5, column=0, columnspan=2, sticky="w", pady=2)

    ttk.Label(frame, text="현장 스캐너 판정").grid(row=6, column=0, sticky="w", pady=3)
    ttk.Combobox(
        frame, textvariable=scan_state_var, values=("미확인", "통과", "불합격"),
        state="readonly", width=22,
    ).grid(row=6, column=1, sticky="w", pady=3)

    ttk.Label(frame, text="표기·문자·여백·인쇄품질 육안 확인").grid(row=7, column=0, sticky="w", pady=3)
    ttk.Combobox(
        frame, textvariable=vis_state_var, values=("미확인", "통과", "불합격"),
        state="readonly", width=22,
    ).grid(row=7, column=1, sticky="w", pady=3)

    saved_item: list[dev.SampleMeasurement] = []

    def on_save() -> None:
        raw_w = w_var.get().strip()
        raw_h = h_var.get().strip()
        try:
            w_val = float(raw_w) if raw_w else None
            h_val = float(raw_h) if raw_h else None
            live_token = dev.current_pair_token(folder, number)
            if live_token is None:
                raise ValueError("원본 또는 재촬영 사진을 확인할 수 없습니다.")
            record = dev.SampleMeasurement(
                number=number,
                width_mm=w_val,
                height_mm=h_val,
                scanner_status=KO_TO_STATE[scan_state_var.get()],
                scanner_count=scan_count_holder[0],
                visual_status=KO_TO_STATE[vis_state_var.get()],
                pair_token=live_token,
            )
            saved = dev.save_measurement(folder, record)
        except (ValueError, OSError) as exc:
            messagebox.showwarning("실측 저장 확인", str(exc), parent=win)
            return
        scan_box.delete("1.0", "end")
        saved_item.append(saved)
        win.destroy()

    btns = ttk.Frame(frame)
    btns.grid(row=8, column=0, columnspan=2, sticky="e", pady=(12, 0))
    win._save_button = ttk.Button(btns, text="실측 결과 저장", command=on_save)
    win._save_button.pack(side="left", padx=(0, 6))
    ttk.Button(btns, text="실측 취소", command=win.destroy).pack(side="left")

    win.w_var = w_var
    win.h_var = h_var
    win.scan_box = scan_box
    win.scan_state_var = scan_state_var
    win.vis_state_var = vis_state_var

    win.wait_window()
    return saved_item[0] if saved_item else None
