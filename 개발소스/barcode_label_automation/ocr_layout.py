"""Review current, printable label rectangles independently of OCR values.

The designer stores the post-rotation bounding rectangle in millimetres.
These checks do not measure printed ink, quiet zones or physical tolerances.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
from pathlib import Path

from .font_assets import APP_FONT_FAMILY


_KINDS = {"text": "문자", "field": "필드", "multiline_text": "여러 줄", "barcode": "바코드", "qr": "QR"}
_DECORATIONS = {"image": "복원 그림", "line": "복원 선"}
_KINDS.update(_DECORATIONS)
_EPSILON_MM = 1e-7
# Same effective defaults as _normalize_barcode_options. Importing the Windows
# designer here would prevent headless use and introduce a circular dependency.
_CODE_DEFAULTS = {
    "module_width": 0, "wide_ratio": 2.5, "quiet_zone": 10, "human_readable": True,
    "check_digit": "auto", "cell_size": 0, "qr_ecc": "M",
    "pdf417_rows": 0, "pdf417_columns": 0, "pdf417_security": 2,
}


@dataclass(frozen=True)
class LayoutIssue:
    left: int   # positions in the input list, including any nonprinting reference
    right: int
    box: tuple[float, float, float, float]  # x, y, width, height in mm
    signature: str
    approved: bool


def _tracked(item):
    return item.get("review_source") in ("ocr_estimate", "ocr_fallback", "barcode", "code_read", "placeholder", "text_inference")


def value_stamp(item):
    """Bind review to the literal OCR value. Keep leading zeroes and whitespace."""
    fields = [str(item.get(key, "")) for key in ("text", "field", "prefix", "suffix")]
    return sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


def mark_reviewed(item):
    if _tracked(item):
        item["ocr_value_stamp"] = value_stamp(item)


def confirmed(item):
    return item.get("review_confirmed") is True and (
        not _tracked(item) or "ocr_value_stamp" not in item or item.get("ocr_value_stamp") == value_stamp(item)
    )


def restore_review(source, target):
    # Pre-migration projects have only the review flag. Bind it to the original
    # value once on load. Never re-stamp a previously edited, stale value.
    if _tracked(source) and source.get("review_confirmed") is True:
        valid = "ocr_value_stamp" not in source or confirmed(source)
        target["review_confirmed"] = valid and value_stamp(source) == value_stamp(target)
        if target["review_confirmed"]:
            mark_reviewed(target)
    stamps = source.get("layout_review")
    if isinstance(stamps, dict):
        target["layout_review"] = {
            key: digest for key, digest in stamps.items()
            if isinstance(key, str) and isinstance(digest, str) and len(digest) == 64
        }


_IDENTIFIER = re.compile(
    r"^\s*(?:(?:MODEL|PART|SERIAL)(?:\s*(?:NO\.?|NUMBER|#))?|[SP]/?N|모델명?|품번|일련번호)\s*[:：]\s*(.+?)\s*$",
    re.I,
)


def identifier_pairs(elements):
    """Pair an explicit identifier caption only with a single bar immediately below it."""
    codes = [e for e in elements if e.get("review_source") == "code_read"
             and e.get("barcode_type") in ("code128", "code39") and e.get("printable", True)]
    if not codes:
        return
    for line in elements:
        if line.get("review_source") != "ocr_estimate" or not line.get("printable", True):
            continue
        match = _IDENTIFIER.fullmatch(str(line.get("text", "")))
        if not match:
            continue
        x, y, w, h = _box(line)
        near = []
        for code in codes:
            left, top, width, _ = _box(code)
            overlap = min(x+w, left+width) - max(x, left)
            if -.25*h <= top-(y+h) <= h and overlap >= .65*min(w, width):
                near.append(code)
        if len(near) == 1:
            yield line, near[0], match[1]


def validate_identifiers(elements, *, rendered=None):
    for line, code, literal in identifier_pairs(elements):
        if rendered:
            match = _IDENTIFIER.fullmatch(rendered(line))
            value = match[1] if match else rendered(line)
            payload = rendered(code)
        elif any(e.get("field") or "{{" in str(e.get("text", "")) for e in (line, code)):
            continue  # Compare actual row values at output.
        else:
            value, payload = literal, code.get("text")
        if value != payload:
            raise ValueError("모델명·품번·일련번호와 바로 아래 바코드 값이 다릅니다. 원본과 대조해 수정하세요.")


def validate_print(elements):
    printable = [e for e in elements if e.get("printable", True)]
    for item in printable:
        if _tracked(item) and not confirmed(item):
            raise ValueError("도안 인식 값이 미확인입니다. '인식 값 전체 확인'에서 원본과 비교해 확인하세요.")
    validate_identifiers(printable)
    validate_layout(printable)


def _eligible(item):
    if item.get("type") in _DECORATIONS and item.get("ai_restored") is not True:
        return False
    return item.get("type") in _KINDS and item.get("printable", True)


def _box(item):
    try:
        x, y, w, h = (float(item.get(k, d)) for k, d in
                      (("x", 0), ("y", 0), ("width", 1), ("height", 1)))
    except (TypeError, ValueError, OverflowError):
        raise ValueError("배치 검수 전에 개체 위치와 크기를 숫자로 수정하세요.") from None
    if not all(math.isfinite(v) for v in (x, y, w, h)) or min(w, h) <= 0:
        raise ValueError("배치 검수 전에 개체 위치와 크기를 확인하세요.")
    return x, y, w, h


def _fingerprint(item, rect):
    # Explicit presentation keys prevent common save/load defaults, selection
    # state, group edits or review_confirmed from cancelling a valid decision.
    values = [
        str(item.get("id", "")), item["type"], [round(v, 7) or 0 for v in rect],
        *(str(item.get(k, "")) for k in ("text", "field", "prefix", "suffix")),
        item.get("font_name") or APP_FONT_FAMILY, float(item.get("font_size", 10)), item.get("text_scale_x", 1.0),
        int(item.get("rotation", 0)), item.get("align", "left"), item.get("arrange", "normal"),
        *(bool(item.get(k)) for k in ("bold", "italic", "underline", "strikethrough", "reverse")),
        bool(item.get("fit_text_to_box", True)), item.get("serialization"),
    ]
    if item["type"] in _DECORATIONS:
        values.extend((item.get("stroke_width"), item.get("image_path"), item.get("image_fit")))
    if item["type"] in {"barcode", "qr"}:
        options = item.get("barcode_options") or {}
        layout = item.get("barcode_layout")
        if layout is not None:
            layout = dict(layout)
            for key in ("symbol_width_mm", "symbol_height_mm", "hri_gap_mm"):
                if key in layout:
                    layout[key] = float(layout[key])
        values.extend((item.get("barcode_type") or ("qr" if item["type"] == "qr" else "code128"),
                       {**_CODE_DEFAULTS, **options}, layout, item.get("gs1_elements")))
    return sha256(json.dumps(values, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _has_stamp(item, other_id, signature):
    saved = item.get("layout_review")
    return isinstance(saved, dict) and saved.get(other_id) == signature


def layout_issues(elements: list[dict]) -> list[LayoutIssue]:
    """Return all overlap pairs involving at least one imported object."""
    if not any(_eligible(e) and _tracked(e) for e in elements):
        return []
    boxes = [(i, _box(e)) for i, e in enumerate(elements) if _eligible(e)]
    ids = Counter(str(e.get("id", "")) for e in elements)
    keys = {}
    result = []
    for pos, (i, (x, y, w, h)) in enumerate(boxes):
        a = elements[i]
        for j, (u, v, s, t) in boxes[pos + 1:]:
            b = elements[j]
            if not (_tracked(a) or _tracked(b)):
                continue
            # Two perpendicular restored dividers intentionally meet at a grid junction.
            if (a["type"] == b["type"] == "line"
                    and int(a.get("rotation", 0)) % 180 != int(b.get("rotation", 0)) % 180):
                continue
            x0, y0 = max(x, u), max(y, v)
            dw, dh = min(x + w, u + s) - x0, min(y + h, v + t) - y0
            if min(dw, dh) <= _EPSILON_MM:
                continue
            try:
                if i not in keys:
                    keys[i] = _fingerprint(a, (x, y, w, h))
                if j not in keys:
                    keys[j] = _fingerprint(b, (u, v, s, t))
            except (TypeError, ValueError, OverflowError):
                raise ValueError("배치 검수 전에 글꼴, 회전 및 코드 설정을 확인하세요.") from None
            aid, bid = str(a.get("id", "")), str(b.get("id", ""))
            signature = sha256("".join(sorted((keys[i], keys[j]))).encode()).hexdigest()
            if not (aid and bid and ids[aid] == ids[bid] == 1):
                signature = ""
            approved = bool(signature and _has_stamp(a, bid, signature) and _has_stamp(b, aid, signature))
            result.append(LayoutIssue(i, j, (x0, y0, dw, dh), signature, approved))
    return result


def approve_layout_issue(elements: list[dict], issue: LayoutIssue) -> None:
    """Persist only this exact pair. Reject a stale selection without writing."""
    if not issue.signature:
        raise ValueError("개체 ID가 없거나 중복됩니다. 도안을 다시 불러오세요.")
    if issue not in layout_issues(elements):
        raise ValueError("도안이 변경되었습니다. 배치 검수를 다시 여세요.")
    a, b = elements[issue.left], elements[issue.right]
    for item, other in ((a, b), (b, a)):
        old = item.get("layout_review")
        saved = old.copy() if isinstance(old, dict) else {}
        saved[str(other["id"])] = issue.signature
        item["layout_review"] = saved


def validate_layout(elements: list[dict]) -> None:
    count = sum(not issue.approved for issue in layout_issues(elements))
    if count:
        raise ValueError(f"미확인 겹침 {count}건이 있습니다. ‘배치 검수’에서 원본과 대조하거나 위치를 조정하세요.")


def _source_image(base_dir, items):
    """Open only local reference assets belonging to this workspace."""
    from PIL import Image, ImageOps
    for item in items:
        raw = str(item.get("review_image_path") or "")
        if not raw or raw.startswith(("//", "\\\\")):
            continue
        try:
            root = Path(base_dir).resolve()
            path = (root / raw).resolve()
            if not path.is_relative_to(root):
                continue
            with Image.open(path) as photo:
                photo.thumbnail((1400, 1400))
                return ImageOps.exif_transpose(photo).convert("RGBA")
        except (OSError, RuntimeError, ValueError, Image.DecompressionBombError):
            continue
    return None


def open_layout_review(app) -> None:
    """Inspect one pair at a time, preserving every original element position."""
    import tkinter as tk
    from tkinter import messagebox, ttk
    from PIL import Image, ImageDraw, ImageTk
    from .ui_style import classic_dialog_window
    from .ui_window import set_initial_window_size

    title = "배치 검수"
    try:
        issues = layout_issues(app.elements)
    except ValueError as error:
        messagebox.showwarning(title, str(error), parent=app)
        return
    if not issues:
        messagebox.showinfo(title, "인식한 문자와 코드의 영역이 서로 겹치지 않습니다.", parent=app)
        return
    label = app.template["label"]
    width, height = float(label["width_mm"]), float(label["height_mm"])
    scale = min(10, 1600 / max(width, height))
    art = Image.new("RGB", (max(1, round(width * scale)), max(1, round(height * scale))), "white")
    draw = ImageDraw.Draw(art)
    preview_title = "편집 도안  ·  빨간 영역이 겹칩니다"
    for e in app._drawing_elements():
        if _eligible(e):
            try:
                app._draw_element_to_image(art, draw, e, scale)
            except (OSError, ValueError):
                x, y, w, h = _box(e)
                draw.rectangle((x * scale, y * scale, (x+w) * scale, (y+h) * scale), outline="#8895a6")
                preview_title = "편집 도안  ·  일부 개체는 테두리로만 표시"

    dialog = tk.Toplevel(app)
    classic_dialog_window(dialog)
    dialog.title(title)
    dialog.transient(app)
    set_initial_window_size(dialog, preferred_width=1020, preferred_height=665, minimum_width=740, minimum_height=480)
    body = ttk.Frame(dialog, padding=16)
    body.pack(fill="both", expand=True)
    body.columnconfigure((0, 1), weight=1, uniform="art")
    body.rowconfigure(2, weight=1)
    top = ttk.Frame(body)
    top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
    top.columnconfigure(0, weight=1)
    heading = ttk.Label(top, style="Title.TLabel")
    heading.grid(row=0, column=0, sticky="w")
    panes = []
    for column, text in enumerate(("원본 도안", preview_title)):
        ttk.Label(body, text=text, style="PanelTitle.TLabel").grid(row=1, column=column, sticky="w", padx=4)
        canvas = tk.Canvas(body, highlightthickness=0, width=1, height=1, bg="#e3eaf3")
        canvas.grid(row=2, column=column, sticky="nsew", padx=4, pady=8)
        panes.append(canvas)
    details = ttk.Label(body, anchor="w", justify="left", wraplength=685)
    details.grid(row=3, column=0, columnspan=2, sticky="ew")
    compared = tk.BooleanVar(master=dialog, value=False)
    check = ttk.Checkbutton(body, variable=compared, text="선택한 두 개체의 위치를 원본과 대조했습니다.",
                            command=lambda: approve.configure(state="normal" if compared.get() else "disabled"))
    check.grid(row=4, column=0, columnspan=2, sticky="w", pady=(5, 0))
    controls = ttk.Frame(body)
    controls.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(12, 0))
    controls.columnconfigure(2, weight=1)
    pos = next((n for n, issue in enumerate(issues) if not issue.approved), 0)
    original = None

    def draw_pane(canvas, image):
        canvas.delete("all")
        cw, ch = canvas.winfo_width(), canvas.winfo_height()
        if image is None:
            canvas.create_text(cw/2, ch/2, text="원본 사진을 열 수 없습니다.\n실물 도안과 대조하세요.",
                               justify="center", fill="#263952")
            return
        factor = min(max(1, cw - 20) / image.width, max(1, ch - 20) / image.height)
        size = max(1, round(image.width * factor)), max(1, round(image.height * factor))
        photo = ImageTk.PhotoImage(image.resize(size, Image.Resampling.LANCZOS), master=dialog)
        canvas.photo = photo
        ox, oy = (cw-size[0])/2, (ch-size[1])/2
        canvas.create_rectangle(ox, oy, ox+size[0], oy+size[1], fill="white", outline="#aabbcc")
        canvas.create_image(ox, oy, image=photo, anchor="nw")
        if image is art:
            issue = issues[pos]
            sx, sy = size[0]/width, size[1]/height
            for index, color in ((issue.left, "#1762a9"), (issue.right, "#146c4e")):
                x, y, w, h = _box(app.elements[index])
                canvas.create_rectangle(ox+x*sx, oy+y*sy, ox+(x+w)*sx, oy+(y+h)*sy,
                                        width=2, outline=color)
            x, y, w, h = issue.box
            canvas.create_rectangle(ox+x*sx, oy+y*sy, ox+(x+w)*sx, oy+(y+h)*sy,
                                    fill="#d52829", stipple="gray25", outline="#c41c21", width=2)

    def select(n):
        nonlocal pos, original
        pos = n % len(issues)
        issue = issues[pos]
        a, b = app.elements[issue.left], app.elements[issue.right]
        original = _source_image(app.base_dir, (a, b))
        pending = sum(not row.approved for row in issues)
        state = "허용" if issue.approved else "미확인"
        heading.configure(text=f"겹침 {pos+1} / {len(issues)}   ·   {state}   ·   남은 항목 {pending}건")
        _, _, w, h = issue.box
        details.configure(text=f"A (파랑)   {issue.left+1}번 {_KINDS[a['type']]}       B (초록)   {issue.right+1}번 {_KINDS[b['type']]}       "
                          f"겹친 크기 {w:.2f} × {h:.2f} mm\n원본에도 겹쳐 있으면 허용하세요. 위치 수정은 해당 개체를 선택하고 허용을 취소합니다.")
        compared.set(issue.approved)
        check.configure(state="disabled" if issue.approved else "normal")
        approve.configure(state="disabled")
        draw_pane(panes[0], original)
        draw_pane(panes[1], art)

    def accept():
        if not compared.get() or issues[pos].approved:
            return
        try:
            approve_layout_issue(app.elements, issues[pos])
        except ValueError as error:
            messagebox.showwarning(title, str(error), parent=dialog)
            dialog.destroy()
            return
        app._record_history()
        issues[:] = layout_issues(app.elements)
        pending = [n for n, row in enumerate(issues) if not row.approved]
        if pending:
            select(next((n for n in pending if n > pos), pending[0]))
        else:
            dialog.destroy()
            app.status_var.set("배치 검수를 마쳤습니다. 인식 값은 별도로 확인하세요.")

    def edit(index):
        issue = issues[pos]
        a, b = app.elements[issue.left], app.elements[issue.right]
        if issue.approved:
            for item, other in ((a, b), (b, a)):
                item["layout_review"].pop(str(other["id"]), None)
            app._record_history()
        dialog.destroy()
        app.selected_id = str(app.elements[index]["id"])
        app.selected_ids = {app.selected_id}
        app.load_selected_properties()
        app.redraw()
        app.status_var.set("선택 개체의 위치나 크기를 조정한 뒤 배치 검수를 다시 여세요.")

    ttk.Button(top, text="이전 겹침", command=lambda: select(pos-1)).grid(row=0, column=1, padx=4)
    ttk.Button(top, text="다음 겹침", command=lambda: select(pos+1)).grid(row=0, column=2)
    ttk.Button(controls, text="A 위치 수정", command=lambda: edit(issues[pos].left)).grid(row=0, column=0)
    ttk.Button(controls, text="B 위치 수정", command=lambda: edit(issues[pos].right)).grid(row=0, column=1, padx=6)
    ttk.Button(controls, text="닫기", command=dialog.destroy).grid(row=0, column=3, padx=6)
    approve = ttk.Button(controls, text="이 겹침만 허용", command=accept, style="Primary.TButton")
    approve.grid(row=0, column=4)
    panes[0].bind("<Configure>", lambda event: draw_pane(panes[0], original))
    panes[1].bind("<Configure>", lambda event: draw_pane(panes[1], art))
    dialog.bind("<Escape>", lambda event: dialog.destroy())
    select(pos)
    dialog.grab_set()
