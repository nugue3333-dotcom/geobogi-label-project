"""Label Artist-II position editor. Also runs as an isolated pilot beside v1.00."""
from __future__ import annotations

import math
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

if __package__:
    from .label_artist import CODE_TYPES, PX_MM, read_label, save_copy
else:
    from label_artist import CODE_TYPES, PX_MM, read_label, save_copy


class ArtistEditor(ttk.Frame):
    def __init__(self, parent, on_import=None):
        super().__init__(parent, padding=16)
        self.parent, self.on_import = parent, on_import
        self.source = self.label = None
        self.codes = {}
        self.undo = []
        self.selected = None
        self.saved = None
        self.drag = None
        self.pack(fill="both", expand=True)
        parent.title("채움랩  |  Label Artist-II 도안 이전 · 시험판")
        parent.minsize(740, 530)
        parent.protocol("WM_DELETE_WINDOW", self.close)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        top = ttk.Frame(self)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Button(top, text="도안 열기…", command=self.choose).pack(side="left")
        self.caption = tk.StringVar(self, "Label Artist-II 파일(.lafx)을 선택하세요.")
        ttk.Label(top, textvariable=self.caption, width=1).pack(side="left", fill="x", expand=True, padx=12)
        self.undo_button = ttk.Button(top, text="이동 취소", command=self.revert)
        self.undo_button.pack(side="right")
        self.info = tk.StringVar(self, "문자·바코드 위치 조정   /   원본을 유지하고 새 파일로 저장합니다.")
        ttk.Label(self, textvariable=self.info).grid(row=1, column=0, columnspan=2, sticky="w", pady=10)
        self.canvas = tk.Canvas(self, bg="#e7eef6", highlightthickness=0, width=510, height=285)
        self.canvas.grid(row=2, column=0, sticky="nsew", padx=(0, 14))
        self.canvas.bind("<Configure>", self.draw)
        self.canvas.bind("<Button-1>", self.pick)
        self.canvas.bind("<ButtonRelease-1>", self.drop)
        side = ttk.Frame(self)
        side.grid(row=2, column=1, sticky="ns")
        ttk.Label(side, text="개체 선택").pack(anchor="w")
        self.objects = ttk.Combobox(side, state="readonly", width=26)
        self.objects.pack(pady=(3, 7), fill="x")
        self.objects.bind("<<ComboboxSelected>>", self.select)
        self.detail = tk.StringVar(self)
        ttk.Label(side, textvariable=self.detail, wraplength=214, width=28).pack(anchor="w")
        row = ttk.Frame(side)
        row.pack(fill="x", pady=(8, 5))
        self.fields = []
        for axis in ("X", "Y"):
            ttk.Label(row, text=axis).pack(side="left")
            entry = ttk.Entry(row, width=8)
            entry.pack(side="left", padx=(3, 7))
            entry.bind("<Return>", self.apply)
            self.fields.append(entry)
        self.apply_button = ttk.Button(side, text="위치 적용 (mm)", command=self.apply)
        self.apply_button.pack(fill="x")
        ttk.Label(side, text="채움랩 변환용 바코드 종류").pack(anchor="w", pady=(12, 3))
        self.code = ttk.Combobox(side, values=list(CODE_TYPES), state="readonly", width=23)
        self.code.pack(fill="x")
        self.code.bind("<<ComboboxSelected>>", self.set_code)
        self.status = tk.StringVar(self, "그림은 개체의 위치와 크기를 보여 줍니다. 실제 인쇄 모양은 원본 프로그램에서 확인하세요.")
        ttk.Label(self, textvariable=self.status, wraplength=700).grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 5))
        ttk.Label(self, text="LAFX 복사본에는 위치만 반영됩니다. 채움랩 도안은 바코드 종류와 값을 확인하고 엑셀을 다시 연결하세요.",
                  foreground="#805318", wraplength=700).grid(row=4, column=0, columnspan=2, sticky="w", pady=(0, 12))
        actions = ttk.Frame(self)
        actions.grid(row=5, column=0, columnspan=2, sticky="ew")
        self.native = ttk.Button(actions, text="LAFX 복사본 저장…", command=lambda: self.save(True))
        self.native.pack(side="left")
        self.convert = ttk.Button(actions, text="채움랩 도안 저장…", command=lambda: self.save(False))
        self.convert.pack(side="right")
        self.refresh()
        # Prevent the parent designer's global shortcuts (especially Print)
        # from acting on a different document while this editor has focus.
        parent.bind("<Control-KeyPress>", lambda _: "break")
        parent.bind("<Control-o>", lambda _: self.choose() or "break")
        parent.bind("<Control-z>", lambda _: self.revert() or "break")
        parent.bind("<Control-s>", lambda _: self.save(True) or "break")

    def discard(self):
        return not self.label or self.label == self.saved or messagebox.askyesno(
            "이동 내용 확인", "LAFX 복사본에 저장하지 않은 위치 변경을 버릴까요?", parent=self.parent)

    def close(self):
        if self.discard():
            self.parent.destroy()

    def choose(self):
        filename = filedialog.askopenfilename(parent=self.parent, title="Label Artist-II 도안 열기",
                                              filetypes=[("Label Artist-II", "*.lafx")])
        if filename:
            self.load(Path(filename))

    def load(self, path):
        try:
            candidate = read_label(path)
        except (ValueError, OSError) as exc:
            messagebox.showerror("도안을 열 수 없습니다", str(exc), parent=self.parent)
            return
        if not self.discard():
            return
        self.source = path
        self.label = self.saved = candidate
        self.selected = candidate.items[0].name
        self.drag = None
        self.codes.clear()
        self.undo.clear()
        self.caption.set(path.name)
        self.info.set(f"{candidate.width:g} × {candidate.height:g} mm   ·   {candidate.dpi} dpi   ·   "
                      f"{candidate.printer}   ·   개체 {len(candidate.items)}개")
        self.objects.configure(values=[item.name for item in candidate.items])
        self.status.set("개체를 끌거나 X·Y를 입력하고 위치 적용을 누르세요. 실제 위치는 원본 격자에 맞춰 표시됩니다.")
        self.refresh()

    def select(self, event):
        self.selected = self.objects.get()
        self.refresh()

    def set_code(self, event):
        self.codes[self.selected] = CODE_TYPES[self.code.get()]

    def item(self):
        return next(obj for obj in self.label.items if obj.name == self.selected)

    def refresh(self):
        for button in (self.native, self.convert, self.apply_button):
            button.configure(state="normal" if self.label else "disabled")
        self.undo_button.configure(state="normal" if self.undo else "disabled")
        self.code.configure(state="disabled")
        if self.label:
            obj = self.item()
            x, y, width, height = obj.geometry()
            self.objects.set(obj.name)
            text = obj.value if len(obj.value) < 21 else obj.value[:20] + "…"
            self.detail.set(f"{width:g} × {height:g} mm\n저장된 값  {text}\n연결 필드  {obj.field or '없음'}")
            for entry, value in zip(self.fields, (x, y)):
                entry.delete(0, "end")
                entry.insert(0, f"{value:.2f}")
            self.code.set("")
            if obj.kind == "barcode":
                self.code.configure(state="readonly")
                self.code.set(next((k for k, v in CODE_TYPES.items() if v == self.codes.get(obj.name)), "원본에서 확인 후 선택"))
        self.draw()

    def draw(self, event=None):
        c = self.canvas
        c.delete("all")
        cw, ch = c.winfo_width(), c.winfo_height()
        if not self.label or min(cw, ch) < 80:
            c.create_text(cw / 2, ch / 2, text="도안 열기에서 .lafx 파일을 선택하세요.", fill="#39516b")
            return
        scale = min((cw - 52) / self.label.width, (ch - 56) / self.label.height)
        self.factor = scale * PX_MM
        x0, y0 = (cw - scale * self.label.width) / 2, (ch - scale * self.label.height) / 2
        c.create_rectangle(x0, y0, cw - x0, ch - y0, fill="white", outline="#94a9c1")
        c.create_text(x0, y0 - 12, text="개체 배치도   ·   mm", anchor="w", fill="#365272")
        for index, obj in enumerate(self.label.items):
            x, y, w, h = obj.geometry()
            box = x0 + x * scale, y0 + y * scale, x0 + (x + w) * scale, y0 + (y + h) * scale
            active = obj.name == self.selected
            tag = f"obj{index}"
            c.create_rectangle(*box, fill="#d7edff" if active else "#edf2f7",
                               outline="#006fc6" if active else "#677d96", width=2, tags=tag)
            title = "바코드" if obj.kind == "barcode" else obj.value[:12]
            if not obj.printable:
                title = "인쇄 제외"
            elif obj.locked:
                title = "잠금 · " + title
            if w * scale > 20 and h * scale > 14:
                c.create_text((box[0] + box[2])/2, (box[1] + box[3])/2,
                              text=title[:max(1, int(w * scale / 14))], tags=tag, fill="#153956")

    def pick(self, event):
        self.drag = None
        tags = self.canvas.gettags("current")
        if tags and tags[0].startswith("obj"):
            self.selected = self.label.items[int(tags[0][3:])].name
            self.drag = event.x, event.y
            self.refresh()

    def drop(self, event):
        if self.drag:
            x, y = self.drag
            self.drag = None
            self.move(round((event.x - x) / self.factor), round((event.y - y) / self.factor))

    def apply(self, event=None):
        if not self.label:
            return
        try:
            vals = [float(e.get()) for e in self.fields]
            if not all(math.isfinite(v) and 0 <= v <= 1000 for v in vals):
                raise ValueError
        except ValueError:
            self.status.set("X·Y에는 0 이상의 숫자를 mm 단위로 입력하세요.")
            return
        x, y = self.item().rect[:2]
        self.move(round(vals[0] / PX_MM) - x, round(vals[1] / PX_MM) - y)

    def move(self, dx, dy):
        try:
            candidate = self.label.moved(self.selected, dx, dy)
        except ValueError as exc:
            self.status.set(str(exc))
            self.refresh()
            return
        if candidate != self.label:
            self.undo.append((self.label, self.selected))
            self.undo = self.undo[-min(30, 8_000_000 // len(candidate.data)):]
            self.label = candidate
        self.refresh()
        x, y, _, _ = self.item().geometry()
        self.status.set(f"{self.selected}   ·   적용 위치 X {x:.2f} mm, Y {y:.2f} mm   ·   원본 격자 간격 {PX_MM:.3f} mm")

    def revert(self):
        if self.undo:
            self.label, self.selected = self.undo.pop()
            self.status.set("마지막 이동을 취소했습니다.")
            self.refresh()

    def save(self, native):
        if not self.label:
            return
        current = tuple(f"{v:.2f}" for v in self.item().geometry()[:2])
        if tuple(e.get() for e in self.fields) != current:
            self.status.set("입력한 좌표를 먼저 ‘위치 적용’으로 확인한 뒤 저장하세요.")
            return
        if not native:
            for obj in self.label.items:
                if obj.kind == "barcode" and obj.name not in self.codes:
                    self.selected = obj.name
                    self.refresh()
                    self.status.set(f"{obj.name}의 바코드 종류를 선택한 후 채움랩 도안으로 저장하세요.")
                    return
        suffix = ".lafx" if native else ".cllabel"
        dest = filedialog.asksaveasfilename(parent=self.parent, title="새 복사본 저장",
            initialdir=str(self.source.parent), initialfile=self.source.stem + "_편집" + suffix,
            defaultextension=suffix, filetypes=[("도안", "*" + suffix)], confirmoverwrite=False)
        if not dest:
            return
        try:
            save_copy(self.label, Path(dest), codes=None if native else self.codes)
        except FileExistsError:
            messagebox.showwarning("파일 보호", "이미 있는 파일입니다. 새 이름으로 저장하세요.", parent=self.parent)
            return
        except (ValueError, OSError) as exc:
            messagebox.showerror("복사본 저장 실패", str(exc), parent=self.parent)
            return
        if native:
            self.saved = self.label
        self.status.set(f"저장 및 대조 완료   ·   {Path(dest).name}")
        if not native and self.on_import and messagebox.askyesno(
                "채움랩 도안 저장 완료", "새 탭에서 열까요? 인쇄 전에 인식 값 전체 확인과 데이터 재연결이 필요합니다.",
                parent=self.parent) and self.discard():
            self.parent.destroy()
            self.on_import(Path(dest))


def run():
    root = tk.Tk()
    ArtistEditor(root)
    root.mainloop()


if __name__ == "__main__":
    run()
