"""Resolve a code without guessing a symbology or reactivating external data."""
import tkinter as tk
from tkinter import ttk

from .barcode_catalog import BARCODE_TYPES, BARCODE_1D_TYPES, option_definitions
from .barcode_engine import render_barcode, validate_barcode


def resolved_symbol(element, kind, value, primary=""):
    if kind not in BARCODE_TYPES or not value.strip():
        raise ValueError("원본과 같은 바코드 종류와 값을 지정하세요.")
    if any(delimiter in value for delimiter in ("{{", "}}")):
        raise ValueError("고정값을 입력하세요. 데이터 연결은 속성 창에서 설정합니다.")
    options = {"human_readable": kind in BARCODE_1D_TYPES, "quiet_zone": 10 if kind in BARCODE_1D_TYPES else 0}
    if "primary" in option_definitions(kind) and primary:
        options["primary"] = primary
    validate_barcode(kind, value, options)
    return dict(element, barcode_type=kind, text=value, field="", review_confirmed=False,
                type="qr" if kind == "qr" else "barcode", barcode_options=options)


def fit_imported_symbol(draft, label, others, dpi):
    """Expand to the encoder's minimum module span, without scaling module pixels."""
    kind = draft["barcode_type"]
    options = draft["barcode_options"]
    image = render_barcode(kind, draft["text"], options)
    w, h = float(draft["width"]), float(draft["height"])
    # The 1D renderer handles bar height and caption separately.
    need_w = image.width
    need_h = 0 if kind in BARCODE_1D_TYPES else image.height
    new_w = w if round(w*dpi/25.4) >= need_w else round(need_w*25.4/dpi, 3)
    new_h = h if round(h*dpi/25.4) >= need_h else round(need_h*25.4/dpi, 3)
    if (new_w, new_h) == (w, h):
        return draft
    warning = (f"{dpi} dpi 기준으로 {new_w:g} × {new_h:g} mm 공간이 필요합니다. "
               "취소 후 주변 개체를 이동하거나 자동 확장을 해제하고 크기를 직접 조정하세요.")
    right = float(label["width_mm"]) - new_w
    bottom = float(label["height_mm"]) - new_h
    if min(right, bottom) < 0 or draft.get("rotation", 0):
        raise ValueError(warning)
    x = min(right, max(0, float(draft["x"]) - (new_w - w)/2))
    y = min(bottom, max(0, float(draft["y"]) - (new_h - h)/2))
    for obj in others:
        if obj.get("printable", True) is False:
            continue
        left, top = float(obj["x"]), float(obj["y"])
        if (x < left + float(obj["width"]) and y < top + float(obj["height"])
                and x + new_w > left and y + new_h > top):
            raise ValueError(warning)
    return dict(draft, x=x, y=y, width=new_w, height=new_h)


def _complete_gtin(value: str, digits: int) -> bool:
    if len(value) != digits or not value.isascii() or not value.isdigit():
        return False
    # Rightmost digit is the supplied check digit. Do not silently append,
    # replace or remove it when adapting the original to the encoder.
    return sum(int(d) * (1 if i % 2 == 0 else 3)
               for i, d in enumerate(reversed(value))) % 10 == 0


def prepare_artist_symbols(template: dict, dpi: int) -> None:
    """Preserve the stored value. Expand only for validated encoder margins in free space."""
    from .barcode_engine import BarcodeEncodingError

    for item in template["elements"]:
        kind = item.get("source_symbol")
        if not kind:
            continue
        value = item["text"]
        # A missing check digit, an implicit character conversion, and an
        # empty linked value must be resolved before making a scannable mark.
        digits = {"ean13": 13, "ean8": 8, "upca": 12, "itf14": 14}.get(kind)
        invalid = (
            not value.strip() or not value.isascii() or not value.isprintable()
            or value.strip() != value
            or (digits and not _complete_gtin(value, digits))
            or (kind == "code39" and any(c not in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%" for c in value))
        )
        if invalid:
            item["barcode_type"] = "unconfirmed"
            continue
        try:
            draft = resolved_symbol(item, kind, value)
        except BarcodeEncodingError:
            # Keep the object editable and require an explicit correction;
            # the print and file-output paths reject unresolved types.
            item["barcode_type"] = "unconfirmed"
            continue
        others = (other for other in template["elements"] if other is not item)
        try:
            fitted = fit_imported_symbol(draft, template["label"], others, dpi)
        except ValueError:
            # A neighbouring object or paper edge prevents a safe fit. The
            # manual dialog can revalidate after the layout has been changed.
            item["barcode_type"] = "unconfirmed"
            continue
        if fitted["width"] != item["width"]:
            if item.get("printable") is False or item.get("locked"):
                # Preserve hidden and locked source geometry. A new layout
                # needs explicit review after unlocking / including it.
                item["barcode_type"] = "unconfirmed"
                continue
            fitted["source_width_mm"] = item["width"]
        item.update(fitted)


def review_symbol(app, element, *, then_print=False):
    window = tk.Toplevel(app)
    source = "Label Artist-II" if element.get("review_source") == "lafx" else "BarTender"
    window.title(f"{source} · 바코드 확인")
    window.transient(app)
    window.bind("<Control-KeyPress>", lambda event: "break")
    window.bind("<Escape>", lambda event: window.destroy())
    panel = ttk.Frame(window, padding=22)
    panel.pack(fill="both", expand=True)
    hint = element.get("source_field_hint")
    known = BARCODE_TYPES.get(element.get("source_symbol"))
    meta = element.get("barcode_recognition")
    family = BARCODE_TYPES.get(meta.get("family")) if isinstance(meta, dict) else None
    ttk.Label(panel, text="바코드 종류와 값을 확인하세요" if known else "원본과 같은 바코드 종류를 선택하세요",
              style="Title.TLabel").pack(anchor="w")
    reason = (f"원본은 {known}입니다. 값·여백·인쇄 크기를 확인하세요. " if known
              else "값만으로 종류를 판단할 수 없습니다. ")
    if family and not known:
        reason = f"문서 구조상 {family} 계열로 보입니다. 판독하지 못한 값과 정확한 종류를 원본에서 확인하세요. "
    ttk.Label(panel, text=(f"원본 필드 {hint}은 연결되지 않았습니다. " if hint else "")
              + reason + "DB 연결은 확인 후 개체 속성에서 설정하세요.",
              wraplength=410).pack(anchor="w", pady=(8, 16))
    if family and not known and app.template["label"].get("btw_proof") and element.get("ocr_source_region"):
        from PIL import ImageTk
        from .artist_picture import decode_picture
        original = decode_picture(app.template["label"]["btw_proof"])
        l, t, r, b = element["ocr_source_region"]
        area = (int(max(0, l-.035)*original.width), int(max(0, t-.04)*original.height),
                int(min(1, r+.12)*original.width), int(min(1, b+.06)*original.height))
        fragment = original.crop(area)
        fragment.thumbnail((400, 104))
        panel.proof = ImageTk.PhotoImage(fragment, master=panel)
        ttk.Label(panel, image=panel.proof).pack(pady=(0, 6))
    choices = {label: key for key, label in BARCODE_TYPES.items()}
    box = ttk.Combobox(panel, values=tuple(choices), state="readonly", width=48, height=14)
    box.pack(fill="x", pady=(0, 12))
    if known:
        box.set(known)
    ttk.Label(panel, text="인쇄할 바코드 값 · 원본을 스캔하거나 직접 입력").pack(anchor="w")
    val = ttk.Entry(panel)
    val.insert(0, element["text"])
    val.pack(fill="x", pady=(4, 10))
    extra = ttk.Frame(panel)
    extra.pack(fill="x")
    ttk.Label(extra, text="주 메시지 / 선형 구성 데이터").pack(anchor="w")
    primary = ttk.Entry(extra)
    primary.pack(fill="x", pady=(4, 10))
    agree = tk.BooleanVar(master=window)
    ttk.Checkbutton(panel, text="표시된 값을 고정값으로 사용합니다.", variable=agree).pack(anchor="w")
    expand = tk.BooleanVar(master=window, value=True)
    ttk.Checkbutton(panel, text="공간이 부족하면 빈 영역으로 바코드 칸 자동 확장",
                    variable=expand).pack(anchor="w", pady=(6, 0))
    status = tk.StringVar(master=window)
    ttk.Label(panel, textvariable=status, wraplength=405, foreground="#922800").pack(anchor="w", pady=8)

    def select(event=None):
        active = "primary" in option_definitions(choices.get(box.get(), ""))
        primary.configure(state="normal" if active else "disabled")
        agree.set(False)
        status.set("")

    def apply():
        try:
            if not agree.get():
                raise ValueError("고정값 사용 여부를 확인하세요.")
            draft = resolved_symbol(element, choices.get(box.get()), val.get(), primary.get())
            if expand.get():
                others = (obj for obj in app.elements if obj is not element)
                draft = fit_imported_symbol(draft, app.template["label"], others, app._validation_dpi())
        except (OSError, ValueError) as exc:
            status.set(str(exc))
            return
        element.update(draft)
        window.destroy()
        app.load_selected_properties()
        app.redraw()
        if then_print:
            app.open_print_dialog()

    select()
    box.bind("<<ComboboxSelected>>", select)
    val.bind("<Return>", lambda _event: "break")
    val.bind("<KeyRelease>", lambda _event: agree.set(False))
    ttk.Button(panel, text="확인", command=apply).pack(side="right")
    ttk.Button(panel, text="취소", command=window.destroy).pack(side="right", padx=8)
    window.update_idletasks()
    x = app.winfo_rootx() + (app.winfo_width() - window.winfo_reqwidth()) // 2
    y = app.winfo_rooty() + (app.winfo_height() - window.winfo_reqheight()) // 2
    window.geometry(f"+{max(0, x)}+{max(0, y)}")
    window.grab_set()
    box.focus_set()
