"""Photo comparison and reversible draft edits. No print transport."""
from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageOps, ImageDraw

from . import ai_review
from .template_output import renderer


def render(label, elements, base_dir, dpi):
    if dpi not in (203, 300):
        raise ValueError("해상도를 확인하세요.")
    scale = dpi / 25.4
    dims = [float(label[k]) for k in ("width_mm", "height_mm")]
    if not all(1 <= v <= 300 for v in dims):
        raise ValueError("규격을 확인하세요.")
    size = tuple(round(v*scale) for v in dims)
    page = Image.new("RGB", size, "white")
    work = renderer({"label":dict(label, dpi=dpi), "elements":elements}, base_dir)
    skipped = []
    for e in work.elements:
        if not e.get("printable", True):
            continue
        x, y, w, h = (round(float(e[k])*scale) for k in ("x","y","width","height"))
        w, h = max(1,w), max(1,h)
        if w > size[0]+1 or h > size[1]+1:
            raise ValueError("범위를 벗어난 개체가 있습니다.")
        try:
            if e["type"] == "image" and e.get("ai_restored") and e.get("_restore_png"):
                with Image.open(BytesIO(e["_restore_png"])) as mark:
                    page.paste(mark.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS), (x, y))
                continue
            if e["type"] in ai_review.CODES:
                ai_review._check_symbol(e)
            elif e["type"] not in ("text", "multiline_text", "line", "box"):
                raise ValueError("지원하지 않는 개체")
            bitmap = work._render_element_bitmap(e, {}, w, h, transparent=True)
            page.paste(bitmap, (x, y), bitmap.getchannel("A"))
        except (ValueError, OSError, RuntimeError):
            skipped.append((x, y, x+w-1, y+h-1))
    return page, skipped


def highlight(photo, page, dpi):
    """Show substantial dark marks outside a 0.6 mm neighbourhood of draft ink."""
    import cv2
    import numpy as np
    gray = np.asarray(photo.convert("L"))
    threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    original = gray <= min(165, threshold)
    radius = max(1, round(.6*dpi/25.4))
    kernel = np.ones((2*radius+1,)*2, dtype="uint8")
    near = cv2.dilate((np.asarray(page.convert("L")) < 180).astype("uint8"), kernel)
    missing = (original & (near == 0)).astype("uint8")
    _, labels, stats, _ = cv2.connectedComponentsWithStats(missing)
    keep = stats[:,cv2.CC_STAT_AREA] >= max(4, round(.12*(dpi/25.4)**2))
    keep[0] = False
    result = np.array(photo.convert("RGB"))
    result[keep[labels]] = (222, 35, 32)
    return Image.fromarray(result)


def views(image, label, elements, base_dir, dpi):
    page, skipped = render(label, elements, base_dir, dpi)
    photo = image.convert("RGB").resize(page.size, Image.Resampling.LANCZOS)
    marked = highlight(photo, page, dpi)
    draw = ImageDraw.Draw(page)
    for box in skipped:
        draw.rectangle(box, outline="#b46000", width=3)
        draw.line(box, fill="#b46000", width=2)
    return photo, marked, page, len(skipped)


def show(parent, image, label, elements, base_dir):
    import tkinter as tk
    from tkinter import ttk
    from PIL import ImageTk
    from .ui_style import classic_dialog_window

    from . import ai_restore
    history = [elements]
    result = []
    drag = []
    win = tk.Toplevel(parent)
    classic_dialog_window(win)
    practice_mode = isinstance(parent, tk.Tk)
    win.title("복원 연습 · 저장 안 함" if practice_mode else "원본과 초안 비교")
    win.transient(parent)
    body = ttk.Frame(win, padding=12)
    body.pack(fill="both", expand=True)
    dpi = tk.IntVar(win, 203)
    mark = tk.BooleanVar(win, True)
    zoom = tk.IntVar(win, 1)
    info = tk.StringVar(win)
    mode = tk.StringVar(win, "zoom")
    controls = ttk.Frame(body)
    controls.pack(fill="x")
    tools = ttk.Frame(body)
    tools.pack(fill="x", pady=3)
    panels = ttk.Frame(body)
    panels.pack(fill="both", expand=True)
    width = min(580, max(240, (win.winfo_screenwidth()-110)//2))
    height = min(530, max(130, win.winfo_screenheight()-365))
    canvases = []
    for name in ("보정한 원본", "편집 초안 · 검수 전"):
        column = ttk.Frame(panels)
        column.pack(side="left", padx=4)
        ttk.Label(column, text=name, style="PanelTitle.TLabel").pack(pady=5)
        pane = tk.Canvas(column, width=width, height=height, bg="#e6ebf0", highlightthickness=0)
        pane.pack()
        canvases.append(pane)
    cache = {}
    center = [.5, .5]

    def redraw():
        drag.clear()
        apply_button.configure(state="disabled")
        undo_button.configure(state="normal" if len(history) > 1 else "disabled")
        d = dpi.get()
        for pane in canvases:
            pane.delete("all")
        if d not in cache:
            try:
                cache.clear()
                cache[d] = views(image, label, history[-1], base_dir, d)
            except Exception:
                info.set("비교 화면 생성 실패 · 원본과 도안 규격을 확인하세요.")
                return
        original, marked, page, skipped = cache[d]
        for pane, source in zip(canvases, (marked if mark.get() else original, page)):
            w, h = (max(1, round(n/zoom.get())) for n in source.size)
            x = max(0, min(source.width-w, round(center[0]*source.width-w/2)))
            y = max(0, min(source.height-h, round(center[1]*source.height-h/2)))
            detail = ImageOps.contain(source.crop((x,y,x+w,y+h)), (width,height), Image.Resampling.LANCZOS)
            pane.photo = ImageTk.PhotoImage(detail, master=win)
            pane.create_image(width//2,height//2,image=pane.photo)
            pane.crop = x,y,w,h
        if len(history) > 1:
            apply_button.configure(state="normal")
        n = sum(bool(e.get("ai_restored")) for e in history[-1])
        info.set(f"초안 {page.width} × {page.height} 도트   ·   미표시 {skipped}개(주황)   ·   복원 {n}개")

    def focus(event):
        pane = event.widget
        if dpi.get() not in cache:
            return
        x,y,w,h = pane.crop
        sw,sh = pane.photo.width(),pane.photo.height()
        a,b = (event.x-width//2)/sw+.5, (event.y-height//2)/sh+.5
        if 0<=a<=1 and 0<=b<=1:
            size = cache[dpi.get()][0].size
            center[:] = [(x+a*w)/size[0], (y+b*h)/size[1]]
            zoom.set(min(4,zoom.get()*2))
            redraw()

    original_pane = canvases[0]

    def point(event):
        sw, sh = original_pane.photo.width(), original_pane.photo.height()
        display = (width//2-sw//2, height//2-sh//2, sw, sh)
        return ai_restore.source_point((event.x, event.y), display, original_pane.crop,
                                       cache[dpi.get()][0].size, image.size)

    def begin(event):
        drag.clear()
        if mode.get() == "zoom":
            focus(event)
        elif dpi.get() in cache and point(event) is not None:
            drag.extend((event.x, event.y, point(event)))

    def motion(event):
        if drag:
            original_pane.delete("outline")
            original_pane.create_rectangle(*drag[:2], event.x, event.y, tags="outline",
                                           outline="#008777", width=2)

    def finish(event):
        if not drag:
            return
        start = drag[2]
        drag.clear()
        original_pane.delete("outline")
        end = point(event)
        if end is None:
            info.set("사진 안쪽에서 선택을 마치세요.")
            return
        try:
            if mode.get() == "measure":
                _, _, page, skipped = cache[dpi.get()]
                if skipped:
                    info.set("미표시 개체가 있어 잉크 측정을 보류했습니다.")
                    return
                a, b = ai_restore.ink_metrics(image, page, label, start, end)
                info.set(f"잉크 폭 × 높이 · 점유율    원본 {a[0]:.1f} × {a[1]:.1f} mm · {a[2]:.0%}"
                         f"    초안 {b[0]:.1f} × {b[1]:.1f} mm · {b[2]:.0%}")
                return
            changed = ai_restore.select(image, label, history[-1], mode.get(), start, end)
        except ValueError as error:
            info.set(str(error))
            return
        except Exception:
            info.set("복원 실패 · 원본과 로컬 바코드 엔진을 확인하세요.")
            return
        history.append(changed)
        cache.clear()
        redraw()

    def undo():
        if len(history) > 1:
            history.pop()
            cache.clear()
            redraw()

    def reset():
        retained = [item for item in history[-1] if not item.get("ai_restored")]
        if len(retained) != len(history[-1]):
            history.append(retained)
            cache.clear()
            redraw()

    def accept():
        result.append(history[-1])
        win.destroy()

    original_pane.bind("<Button-1>", begin)
    original_pane.bind("<B1-Motion>", motion)
    original_pane.bind("<ButtonRelease-1>", finish)
    canvases[1].bind("<Button-1>", focus)
    for key, title in (("zoom", "확대"), ("measure", "글자 비교"), ("image", "그림"), ("horizontal", "가로선"), ("vertical", "세로선")):
        ttk.Radiobutton(tools, text=title, variable=mode, value=key, command=redraw).pack(side="left")
    undo_button = ttk.Button(tools, text="한 단계 취소", command=undo)
    undo_button.pack(side="right")
    ttk.Button(tools, text="복원 초기화", command=reset).pack(side="right", padx=4)
    for d in (203,300):
        ttk.Radiobutton(controls,text=f"{d} dpi",variable=dpi,value=d,command=redraw).pack(side="left")
    ttk.Checkbutton(controls,text="누락 의심 표시",variable=mark,command=redraw).pack(side="left",padx=8)
    for factor, title in ((4,"4배"),(2,"2배"),(1,"전체")):
        ttk.Radiobutton(controls,text=title,variable=zoom,value=factor,command=redraw).pack(side="right")
    ttk.Label(body,textvariable=info,wraplength=width*2).pack(anchor="w",pady=4)
    ttk.Label(body,text="빨강은 누락 의심 영역입니다. 글자 비교·그림·선은 왼쪽 원본에서 여백을 포함해 드래그하세요. 문자와 코드는 그림으로 복사하지 마세요.",
              wraplength=width*2).pack(anchor="w")
    buttons = ttk.Frame(body)
    buttons.pack(fill="x", pady=4)
    apply_button = ttk.Button(buttons, text="연습 종료" if practice_mode else "초안에 반영", command=accept)
    apply_button.pack(side="right")
    ttk.Button(buttons, text="변경 취소·닫기", command=win.destroy).pack(side="right", padx=6)
    win.bind("<Escape>",lambda _:win.destroy())
    previous = parent.grab_current()
    win.grab_set()
    redraw()
    win.wait_window()
    if previous and previous.winfo_exists():
        previous.grab_set()
    return result[0] if result else None


def practice(app):
    from .ai_import import analyze
    from scripts.make_ai_demo import sample
    from .label_designer_app import _normalize_element
    image, fixture = sample()
    fixture["elements"] = [e for e in fixture["elements"] if e.get("text") != "CE"]
    label = dict(width_mm=100, height_mm=100)
    draft = analyze(image,label,mock_response=fixture)
    # Practice uses synthetic data and never writes to the current document.
    draw = ImageDraw.Draw(image)
    draw.line((image.width*.30, image.height*.92, image.width*.84, image.height*.92), fill="black", width=2)
    changed = show(app,image,label,[_normalize_element(e) for e in draft.elements],app.base_dir)
    if changed is not None:
        app.status_var.set("복원 연습 종료 · 연습 결과는 파일로 저장되지 않습니다.")
