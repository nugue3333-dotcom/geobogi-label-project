"""On-device second pass for ruled tables. No automatic substitutions."""
import re
import string
import numpy as np
from PIL import Image, ImageOps
from .ocr_table import clean


def retry(image, cell, text, base):
    from . import label_designer_app as host
    gray = image.crop(cell.box).convert("L")
    mask = np.asarray(gray) < 165
    for i, j in ((0,1),(-1,-2)):
        if mask[i].sum() <= 5 and not mask[j].any():
            mask[i] = False
    rows = np.flatnonzero(mask.any(axis=1))
    if not rows.size:
        return ""
    bands = np.split(rows, np.where(np.diff(rows)>2)[0]+1)
    block = len(bands)!=cell.lines or any(len(b)<4 for b in bands)
    lang = host._OCR_LANGUAGE.get()
    if lang not in ("kor+eng","eng"):
        return ""
    allowed = ""
    if re.fullmatch("[0-9]+",text):
        lang,allowed = "eng",string.digits
    elif re.fullmatch(r"[가-힣\s]+",text):
        lang = "kor"
    elif text.isascii() and re.search("[A-Za-z]",text):
        lang = "eng"
        chars = string.ascii_letters+string.digits+" ,./()+#&-_:"
        if re.search("[0-9]",text) and set(text)<=set(chars+"\n$|"):
            allowed = chars
    result = []
    for band in ([rows] if block else bands):
        cols = np.flatnonzero(mask[band].any(axis=0))
        piece = gray.crop(tuple(map(int,(cols[0],band[0],cols[-1]+1,band[-1]+1))))
        piece = ImageOps.expand(piece.resize((piece.width*2,piece.height*2),Image.Resampling.LANCZOS),14,255)
        args = ["--psm","6" if block else "7"]
        if allowed:
            args.extend(["-c","tessedit_char_whitelist="+allowed])
        token = host._OCR_LANGUAGE.set(lang)
        try:
            raw = host._run_tesseract_stdout(piece,base_dir=base,args=args,timeout_seconds=6,prepared_input=True)
        finally:
            host._OCR_LANGUAGE.reset(token)
        line = clean(raw[0]) if raw else ""
        if not line:
            return ""
        result.append(line)
    return clean("\n".join(result))


def review(app, image, items):
    """Review doubtful cells first. Leave all values unconfirmed for the normal output checks."""
    import tkinter as tk
    from tkinter import ttk, messagebox
    from concurrent.futures import ThreadPoolExecutor
    from PIL import ImageTk
    from . import label_designer_app as host
    from .multilingual import available
    from .ocr_rules import mismatches
    from .ocr_table import read_cell

    rows = [(e, e["_retry"]) for e in items if "_retry" in e]
    if not rows:
        return True
    rows.sort(key=lambda row: row[0].get("ocr_min_confidence", 100))
    win = tk.Toplevel(app)
    win.title("표 OCR · 빈칸과 병합 위치도 원본에서 확인하세요")
    win.transient(app)
    index = 0
    done = False
    pending = {}
    pool = ThreadPoolExecutor(max_workers=1)
    heading = ttk.Label(win, padding=8)
    heading.pack()
    preview = ttk.Label(win)
    preview.pack()
    controls = ttk.Frame(win, padding=6)
    controls.pack()
    engine = host._resolve_tesseract_executable(app.base_dir)
    folder = host._tesseract_data_dir(engine, app.base_dir) if engine else None
    options = available(folder) if engine else {}
    pick = ttk.Combobox(controls, values=tuple(options), state="readonly", width=28)
    pick.pack(side="left")
    status = ttk.Label(win, wraplength=610)
    status.pack()
    editor = tk.Text(win, width=62, height=5, font=("Malgun Gothic", 11))
    editor.pack(padx=10, pady=6)
    choices = ttk.Frame(win)
    choices.pack()
    selected_lang = ""

    def replace(value, language):
        nonlocal selected_lang
        selected_lang = language
        editor.delete("1.0", "end")
        editor.insert("1.0", value)
        status.configure(text="원본과 비교하고 필요한 부분은 위아래 줄까지 직접 수정하세요.")

    def show():
        entry, (cell, first, other, shape, lang, rule) = rows[index]
        issue = "재확인" if entry.get("ocr_min_confidence") == 0 else "원본 대조"
        heading.configure(text=f"{index+1} / {len(rows)}    {cell.name}    {issue}    {lang}")
        pic = image.crop(cell.box)
        scale = min(3, 610/pic.width, 115/pic.height)
        preview.photo = ImageTk.PhotoImage(pic.resize((max(1,int(pic.width*scale)),
                    max(1,int(pic.height*scale))), Image.Resampling.LANCZOS), master=win)
        preview.configure(image=preview.photo)
        pick.set(next((k for k, v in options.items() if v == lang), ""))
        replace(first or other or shape, lang)
        if not first:
            status.configure(text="첫 판독 실패 · 후보를 확인하거나 직접 입력하세요.")
        elif mismatches(rule, cell.name, first):
            status.configure(text="지정한 열의 길이 또는 시작 문자와 다릅니다.")
        for child in choices.winfo_children():
            child.destroy()
        for title, value in (("A 기본", first), ("B 확대", other), ("C 모양", shape)):
            if not value:
                continue
            short = value.replace("\n", " / ")
            ttk.Button(choices, text=title+"  "+short[:14]+("…" if len(short)>14 else ""),
                       command=lambda text=value: replace(text, lang)).pack(side="left", padx=3)
        skip.configure(state="normal" if all(data[1] for _, data in rows[index:]) else "disabled")

    def reread():
        language = options.get(pick.get())
        if not language:
            return
        cell = rows[index][1][0]
        base = app.base_dir

        def worker():
            token = host._OCR_LANGUAGE.set(language)
            try:
                return read_cell(image, cell, base)
            finally:
                host._OCR_LANGUAGE.reset(token)

        future = pool.submit(worker)
        at = index
        old = editor.get("1.0", "end-1c")
        repeat.configure(state="disabled")
        status.configure(text="선택한 언어로 다시 읽고 있습니다.")

        def poll():
            if not future.done():
                win.after(80, poll)
                return
            repeat.configure(state="normal")
            if at != index or old != editor.get("1.0", "end-1c") or language != options.get(pick.get()):
                return
            try:
                value = future.result()
            except Exception as exc:
                status.configure(text="재판독 오류 · " + str(exc)[:120])
                return
            if value:
                replace(value, language)
            else:
                status.configure(text="재판독 실패 · 기존 내용을 유지합니다.")
        win.after(80, poll)

    def finish():
        nonlocal done
        if any(not data[1] for _, data in rows[index:]):
            return
        failures = []
        if index < len(rows):
            pending.pop(index, None)
        for i, (_, (cell, first, _, _, _, rule)) in enumerate(rows):
            if mismatches(rule, cell.name, pending.get(i, (first,))[0]):
                failures.append(cell.name)
        if failures and not messagebox.askokcancel(
                "표 규격 확인", f"열 규격 불일치 {len(failures)}칸 (머리글 포함) · "
                + ", ".join(failures[:10]) + "\n원본과 비교해 미리보기를 진행하시겠습니까?", parent=win):
            return
        for i, (entry, _) in enumerate(rows):
            entry.pop("_retry")
            if i in pending:
                text, lang = pending[i]
                entry.update(text=text, type="multiline_text" if "\n" in text else "text",
                             review_confirmed=False, ocr_language=lang,
                             font_name=host._OCR_CJK_FONTS.get(lang, host.DEFAULT_FONT_NAME))
        done = True
        win.destroy()

    def take():
        nonlocal index
        value = clean(editor.get("1.0", "end-1c"))
        if not value:
            status.configure(text="값을 직접 입력하거나 다른 언어로 다시 읽으세요.")
            return
        pending[index] = (value, selected_lang)
        if index + 1 == len(rows):
            index += 1
            finish()
            index -= 1
        else:
            index += 1
            show()

    repeat = ttk.Button(controls, text="이 칸만 다시 읽기", command=reread)
    repeat.pack(side="left", padx=6)
    buttons = ttk.Frame(win, padding=8)
    buttons.pack()
    ttk.Button(buttons, text="현재 값 사용 · 다음", command=take).pack(side="left")
    skip = ttk.Button(buttons, text="현재 칸부터 A 유지 · 미리보기", command=finish)
    skip.pack(side="left", padx=5)
    ttk.Button(buttons, text="인식 취소", command=win.destroy).pack(side="left")
    win.bind("<Escape>", lambda _: win.destroy())
    show()
    win.grab_set()
    try:
        app.wait_window(win)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return done
