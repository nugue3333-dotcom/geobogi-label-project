"""Explicit import decisions and manual corrections for older BTW documents."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk, simpledialog

from PIL import ImageTk
from . import btw_edit
from .artist_picture import decode_picture


def _choose(app):
    name = filedialog.askopenfilename(parent=app, title="원본 BTW 선택", filetypes=[("BarTender", "*.btw")])
    return Path(name) if name else None


def _when_ready(app, action):
    # Do not discard an import if the user is still dragging or editing a property.
    if app.drag_state or app.grab_current() not in (None, app) or app._active_background_job is not None:
        app.after(150, lambda: _when_ready(app, action))
    else:
        action()


def import_original(app, path=None):
    from .btw_automation import import_objects
    path = path or _choose(app)
    if not path or not messagebox.askyesno(
            "신뢰하는 BTW만 열기", f"{path.name}\n\n설치된 BarTender로 임시 사본을 엽니다. "
            "문서 스크립트 실행이나 외부 데이터베이스 접속이 발생할 수 있습니다.\n"
            "원본 출처를 신뢰하며 현재 값을 가져오시겠습니까?", parent=app, default="no"):
        return

    def apply(result):
        draft, warnings = result
        if messagebox.askokcancel("BarTender 개체 확인", "\n".join(warnings), parent=app):
            app._start_document_tab(draft=draft)
            app.status_var.set("가져온 개체의 종류와 위치를 확인하고 Ctrl+S로 사본을 저장하세요.")

    app._start_background_job("BarTender 개체 가져오기", lambda: import_objects(path),
                              lambda result: _when_ready(app, lambda: apply(result)))


def offer(app, path, image):
    from .btw_fields import read_draft, saved_fields

    def work():
        draft = read_draft(path, image)
        return draft, saved_fields(path) if draft else []

    def apply(result):
        draft, suggestions = result
        if not draft:
            return choose_preview(app, path, image)
        before = app._active_document_tab
        app._start_document_tab(draft=draft)
        if app._active_document_tab == before:
            return
        app._btw_suggestions = suggestions
        symbols = sum(e["type"] == "barcode" for e in app.elements)
        objects = len(app.elements) - symbols
        app.status_var.set(f"BTW 원본 개체 {objects}개 · 그림에서 판독한 바코드 {symbols}개 · 원본 대조 필수")
        messagebox.showinfo("부분 복원 · 인쇄 전 확인",
            f"원본에서 가져온 개체 {objects}개, 저장된 그림에서 판독한 바코드 {symbols}개입니다.\n"
            "문자 OCR은 사용하지 않았습니다. DB와 스크립트는 연결되지 않습니다.\n"
            "누락된 개체나 잘못된 값이 있을 수 있습니다. 원본과 크기, 배치, 코드 값을 대조하세요.\n\n"
            "파일 → 가져오기 → BTW 원본 대조 및 영역 추가에서 확인하세요.", parent=app)

    app._start_background_job("BTW 저장 개체 및 바코드 확인", work,
                              lambda result: _when_ready(app, lambda: apply(result)))


def open_preview(app):
    path = _choose(app)
    if path:
        image = btw_edit.preview(path)
        if image is None:
            messagebox.showwarning("BTW", "확인할 수 있는 저장 그림이 없습니다.", parent=app)
        else:
            choose_preview(app, path, image)


def choose_preview(app, path, image):
    from .label_designer_app import OCR_LANGUAGE_OPTIONS
    width, height = image.info["btw_size_hint"]
    dialog = tk.Toplevel(app)
    dialog.title("BTW 편집용 사본")
    dialog.transient(app)
    frame = ttk.Frame(dialog, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=f"{path.name}   ·   추정 크기 {width:g} × {height:g} mm", wraplength=480).pack(anchor="w")
    ttk.Label(frame, text="저장된 그림에서 문자와 바코드를 찾아 새 탭에 만듭니다.\n"
              "원본 그림은 대조용으로 사본에 포함됩니다. DB·스크립트는 연결되지 않습니다.\n"
              "인식이 누락되거나 값과 배치가 다를 수 있습니다. 인쇄 전 원본과 대조하세요.",
              wraplength=500, justify="left").pack(anchor="w", pady=10)
    shown = image.copy()
    shown.thumbnail((500, max(120, min(340, dialog.winfo_screenheight()-420))))
    frame.preview = ImageTk.PhotoImage(shown, master=frame)
    ttk.Label(frame, image=frame.preview).pack(pady=3)
    options = {"자동 (혼합)": "auto", **OCR_LANGUAGE_OPTIONS}
    row = ttk.Frame(frame)
    row.pack(fill="x")
    ttk.Label(row, text="문자 인식 언어").pack(side="left")
    language = ttk.Combobox(row, values=list(options), state="readonly", width=26)
    language.current(0)
    language.pack(side="left", padx=10)

    def start():
        selected = options[language.get()]
        dialog.destroy()
        start_copy(app, path, image, selected)

    def original():
        dialog.destroy()
        import_original(app, path)

    def reference():
        dialog.destroy()
        app._start_document_tab(reference=path, reference_only=True)

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=(15, 0))
    for text, command in (("편집용 사본 만들기", start), ("BarTender로 읽기", original),
                          ("그림만 열기", reference), ("취소", dialog.destroy)):
        ttk.Button(buttons, text=text, command=command).pack(side="left", padx=2)
    dialog.bind("<Escape>", lambda _: dialog.destroy())
    dialog.grab_set()


def start_copy(app, path, image, language):
    from .btw_fields import saved_fields
    base = app.base_dir

    def work():
        return btw_edit.convert(image, base, language), saved_fields(path)

    def apply(result):
        draft, fields = result
        before = app._active_document_tab
        app._start_document_tab(draft=draft)
        if app._active_document_tab == before:
            return
        app._btw_suggestions = fields
        count = sum(bool(e.get("review_source")) for e in app.elements)
        app.status_var.set(f"BTW 편집 후보 {count}개 · 파일 → 가져오기 → BTW 원본 대조 및 영역 추가 · Ctrl+S 사본 저장")
        if not any(e["type"] == "text" for e in app.elements):
            messagebox.showinfo("문자 확인 필요", "자동으로 읽은 문자가 없습니다. OCR 파일 설치를 확인하거나 "
                                "그림에서 영역을 지정해 문자를 추가하세요.", parent=app)
            add_region(app)

    app._start_background_job("BTW 편집용 변환", work, lambda result: _when_ready(app, lambda: apply(result)))


def make_item(kind, value, box, size, label):
    from . import label_designer_app as ui
    if not value.strip() or len(value) > 4096 or "{{" in value or "}}" in value or "\0" in value:
        raise ValueError("표시할 고정값을 입력하세요. 데이터 연결은 개체 속성에서 설정하세요.")
    if not (0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1]):
        raise ValueError("그림 위에서 추가할 영역을 드래그하세요.")
    mm = ui._pixel_box_to_label_mm(box, size, label)
    el = ui._element(kind, value, *mm, font_size=max(4, min(100, round(mm[3]*2.2))),
                     barcode_type="unconfirmed" if kind == "barcode" else None)
    el.update(review_source="btw", review_confirmed=False, ocr_source_region=btw_edit.region(box, size))
    return el


def add_region(app):
    from .btw_fields import saved_fields
    label = app.template["label"]
    proof = label.get("btw_proof")
    if not proof:
        messagebox.showinfo("BTW 대조", "저장된 그림으로 변환한 편집용 사본에서 사용합니다.", parent=app)
        return
    image = decode_picture(proof)
    dialog = tk.Toplevel(app)
    dialog.title("BTW 원본 대조 및 영역 추가")
    dialog.transient(app)
    width = min(980, int(dialog.winfo_screenwidth()*.84))
    height = min(620, max(160, dialog.winfo_screenheight()-330))
    scale = min(width/image.width, height/image.height)
    size = tuple(max(1, round(i*scale)) for i in image.size)
    ttk.Label(dialog, text="추가할 영역을 드래그한 뒤 고정값을 입력하거나 저장값 후보를 선택하세요.").pack(pady=6)
    canvas = tk.Canvas(dialog, width=size[0], height=size[1], highlightthickness=0)
    canvas.pack()
    canvas.picture = ImageTk.PhotoImage(image.resize(size), master=canvas)
    canvas.create_image(0, 0, anchor="nw", image=canvas.picture)
    codes = [e for e in app.elements if e.get("type") in ("barcode","qr") and e.get("printable",True)]
    known = [e["ocr_source_region"] for e in codes if e.get("ocr_source_region")]
    possible = [r for r in btw_edit.stripe_boxes(image)
                if not any(btw_edit._overlap(r,k)>.35 for k in known)]
    for regions, color in ((possible, "#d95312"), (known, "#00756a")):
        for rect in regions:
            canvas.create_rectangle(*(v*n for v,n in zip(rect,size*2)),outline=color,width=2)
    ttk.Label(dialog, text=f"코드 개체 {len(codes)}개 · 녹색은 판독 위치, 주황은 미판독 추정 위치입니다. 표시 밖의 2D 코드도 확인하세요.").pack()

    def confirm():
        count = simpledialog.askinteger("원본 개수 대조", "원본에서 확인한 전체 바코드 개수를 입력하세요. 2D 포함",parent=dialog,minvalue=0)
        if count is None:
            return
        if count != len(codes):
            messagebox.showwarning("개수 불일치", "누락 또는 중복을 수정하세요. 인쇄는 보류됩니다.",parent=dialog)
            return
        if messagebox.askyesno("원본 비교", "주황 표시와 중복을 검토하고 원본의 모든 코드 위치, 종류, 값, 용지 크기를 대조했습니까?",default="no",parent=dialog):
            label["btw_checked"] = btw_edit.review_key(label, app.elements)
            app.status_var.set("대조 기록 완료 · 인식값 검수 후 사본을 저장하세요.")
            dialog.destroy()

    area = canvas.create_rectangle(0, 0, 0, 0, outline="#0061c3", width=2)
    canvas.bind("<Button-1>", lambda e: canvas.coords(area, e.x, e.y, e.x, e.y))
    canvas.bind("<B1-Motion>", lambda e: canvas.coords(area, *canvas.coords(area)[:2],
                max(0, min(size[0], e.x)), max(0, min(size[1], e.y))))
    field = ttk.Combobox(dialog, width=65)
    field.pack(padx=12, pady=8, fill="x")

    def refresh():
        field.configure(values=[f["text"] for f in app.__dict__.get("_btw_suggestions") or []])

    def reload():
        source = _choose(dialog)
        if not source:
            return
        other = btw_edit.preview(source)
        if other is None or decode_picture(btw_edit.proof(other)) != decode_picture(proof):
            messagebox.showerror("원본 확인", "대조 그림이 같은 BTW를 선택하세요.", parent=dialog)
            return
        app._btw_suggestions = saved_fields(source)
        refresh()
        messagebox.showinfo("저장값 후보", f"후보 {len(app._btw_suggestions)}개를 읽었습니다. 목록에서 선택하세요.", parent=dialog)

    def append(kind):
        try:
            el = make_item(kind, field.get(), tuple(map(int, canvas.coords(area))), size, label)
        except ValueError as exc:
            messagebox.showerror("영역 추가", str(exc), parent=dialog)
            return
        app.elements.append(el)
        app.selected_id = el["id"]
        app.selected_ids = {el["id"]}
        app.load_selected_properties()
        app.redraw()
        dialog.destroy()
        app.status_var.set("추가한 개체를 두 번 클릭해 종류와 값을 확인하세요.")

    refresh()
    row = ttk.Frame(dialog)
    row.pack(pady=(0, 10))
    for text, command in (("BTW 저장값 불러오기", reload), ("문자 추가", lambda: append("text")),
                          ("바코드 추가", lambda: append("barcode")), ("원본 대조 완료", confirm), ("닫기", dialog.destroy)):
        ttk.Button(row, text=text, command=command).pack(side="left", padx=3)
    dialog.bind("<Escape>", lambda _: dialog.destroy())
    dialog.grab_set()


def auxiliary(app, path):
    kind = path.suffix.lower()
    instructions = {".btin":"통합 작업 파일입니다. 작업을 자동으로 실행하지 않습니다.",
                    ".xlsx":"엑셀 자료입니다. 편집 사본을 저장한 뒤 데이터베이스 메뉴에서 연결하세요.",
                    ".accdb":"Access 자료입니다. 자동으로 데이터베이스에 연결하지 않습니다."}
    if kind in instructions:
        messagebox.showinfo("보조 자료", instructions[kind], parent=app)
        return True
    if kind not in {".xml", ".dtd", ".txt", ".dat", ".csv"}:
        return False
    with path.open("rb") as stream:
        data = stream.read(65536)
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        text = data.decode("cp949","replace")
    dialog = tk.Toplevel(app)
    dialog.title(path.name + " · 읽기 전용 · 앞 64 KiB")
    view = tk.Text(dialog, wrap="word", width=80, height=25)
    view.pack(fill="both", expand=True)
    view.insert("1.0", text.replace("\0", " "))
    view.configure(state="disabled")
    return True
