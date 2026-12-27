"""R5.7 private field workbench. No API, device discovery or printing."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, simpledialog, ttk

from PIL import ImageOps, ImageTk

from . import ai_field as field


class Workbench:
    def __init__(self, root):
        self.root = root
        self.folder = None
        self.rows = []
        self.busy = False
        root.title("채움LAB R5.7   ·   실물 라벨 사진 대조")
        area = ttk.Frame(root, padding=14)
        area.pack(fill="both", expand=True)
        head = ttk.Frame(area)
        head.pack(fill="x")
        ttk.Button(head, text="작업 폴더 선택", command=self.choose).pack(side="left")
        self.location = tk.StringVar(value="새 폴더 또는 기존 검사 폴더를 선택하세요.")
        ttk.Label(head, textvariable=self.location).pack(side="left", padx=10)
        ttk.Label(area, text="번호 선택 → 원본과 출력 재촬영 등록 → 직접 센 기준 수 입력 → 전체 대조",
                  padding=(0, 10)).pack(anchor="w")
        pane = ttk.Frame(area)
        pane.pack(fill="both", expand=True)
        columns = ("번호", "기준 수", "원본", "재촬영", "사진 대조 결과")
        self.table = ttk.Treeview(pane, columns=columns, show="headings", selectmode="browse",
                                  height=max(6, min(18, (root.winfo_screenheight()-380)//28)))
        for name, width in zip(columns, (58, 76, 126, 126, 230)):
            self.table.heading(name, text=name)
            self.table.column(name, anchor="center", width=width, minwidth=50)
        self.table.tag_configure("ok", foreground="#126444")
        self.table.tag_configure("problem", foreground="#a22f1f")
        scroll = ttk.Scrollbar(pane, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", lambda _: self.preview())
        actions = ttk.Frame(area)
        actions.pack(fill="x", pady=9)
        self.buttons = []
        for title, fn in (("원본 등록", lambda: self.add("original")),
                          ("재촬영 등록", lambda: self.add("rescan")),
                          ("기준 수 입력", self.count), ("사진 보기", self.preview),
                          ("전체 대조", self.check), ("CSV 저장", self.export)):
            button = ttk.Button(actions, text=title, command=fn, state="disabled")
            button.pack(side="left", padx=(0, 5))
            self.buttons.append(button)
        self.status = tk.StringVar(value="폴더를 열면 30개 번호가 표시됩니다.")
        ttk.Label(area, textvariable=self.status, wraplength=620).pack(anchor="w")
        ttk.Label(area, text="파일은 이 PC에 저장됩니다. 판독 일치 후에도 인쇄 위치·문자·현장 스캐너는 따로 확인하세요.",
                  wraplength=620, padding=(0, 6)).pack(anchor="w")

    def number(self):
        selected = self.table.selection()
        return int(selected[0]) if selected else 1

    def choose(self):
        if self.busy:
            return
        name = filedialog.askdirectory(parent=self.root, title="비공개 작업 폴더 선택", mustexist=True)
        if name:
            self.open_folder(Path(name))

    def open_folder(self, folder):
        try:
            field.load_counts(folder)
            for name in field.SIDES:
                (folder/name).mkdir(exist_ok=True)
        except (OSError, ValueError):
            self.status.set("폴더를 열지 못했습니다. 쓰기 권한과 counts.txt 형식(30줄)을 확인하세요.")
            return
        self.folder = folder
        self.location.set("작업 폴더   " + folder.name[:38])
        self.refresh(1)

    def refresh(self, selected):
        self.rows = []
        for button in self.buttons:
            button.configure(state="normal")
        self.buttons[-1].configure(state="disabled")
        self.table.delete(*self.table.get_children())
        try:
            counts = field.load_counts(self.folder)
            for i, value in enumerate(counts, 1):
                files = [len(field.candidates(self.folder/s, i)) for s in field.SIDES]
                sides = ["등록" if n == 1 else ("중복" if n else "누락") for n in files]
                self.table.insert("", "end", iid=str(i), values=(f"{i:02d}", value or "—", *sides, "검사 전"))
        except (OSError, ValueError):
            self.status.set("폴더 또는 기준 수를 다시 확인하세요.")
            for button in self.buttons:
                button.configure(state="disabled")
            return
        self.table.selection_set(str(selected))
        self.table.see(str(selected))
        self.status.set("입력한 번호부터 검사할 수 있습니다. 사진 등록 시 흑백 사본만 추가하고 기존 파일은 유지합니다.")

    def add(self, side):
        if self.busy:
            return
        n = self.number()
        name = filedialog.askopenfilename(parent=self.root, title=f"{n:02d}번 사진 선택",
                                          filetypes=[("사진", "*.jpg *.jpeg *.png *.tif *.tiff *.bmp")])
        if not name:
            return
        try:
            field.register(self.folder, side, n, Path(name))
        except FileExistsError:
            self.status.set("이미 등록된 번호입니다. 교체하려면 기존 사진을 폴더 밖으로 옮긴 후 다시 등록하세요.")
            return
        except field.ERRORS:
            self.status.set("등록 실패 · 이미지 한 장과 폴더 쓰기 권한을 확인하세요.")
            return
        self.refresh(n)

    def count(self):
        n = self.number()
        value = simpledialog.askinteger("기준 수", f"{n:02d}번 원본에서 직접 센 코드 수를 입력하세요. 반복 코드도 각각 셉니다.",
                                        parent=self.root, minvalue=1)
        if value is not None:
            try:
                field.set_count(self.folder, n, value)
            except (OSError, ValueError):
                self.status.set("기준 수를 저장하지 못했습니다. 파일 권한과 형식을 확인하세요.")
                return
            self.refresh(n)

    def preview(self):
        if self.busy or not self.folder:
            return
        n = self.number()
        win = tk.Toplevel(self.root)
        win.title(f"{n:02d}번 사진 확인")
        size = (max(100, min(540, (win.winfo_screenwidth()-100)//2)),
                max(120, min(620, win.winfo_screenheight()-200)))
        for i, (side, label) in enumerate(zip(field.SIDES, ("원본", "출력 재촬영"))):
            ttk.Label(win, text=label).grid(row=0, column=i, pady=6)
            panel = ttk.Label(win, text="한 장을 등록하세요.")
            panel.grid(row=1, column=i, padx=8, pady=8)
            try:
                paths = field.candidates(self.folder/side, n)
                if len(paths) == 1:
                    image = ImageOps.contain(field._gray(paths[0]), size)
                    panel.photo = ImageTk.PhotoImage(image, master=win)
                    panel.configure(image=panel.photo)
            except field.ERRORS:
                panel.configure(text="읽기 실패")
        win.bind("<Escape>", lambda _: win.destroy())

    def check(self):
        if self.busy:
            return
        self.refresh(self.number())
        if not self.table.get_children() or self.buttons[0].instate(["disabled"]):
            return
        self.busy = True
        self.status.set("사진 판독 중…")
        for button in self.buttons:
            button.configure(state="disabled")
        folder = self.folder

        def work():
            return field.compare(folder, field.load_counts(folder))

        pool = ThreadPoolExecutor(max_workers=1)
        task = pool.submit(work)
        pool.shutdown(wait=False)

        def poll():
            if not task.done():
                self.root.after(80, poll)
                return
            self.busy = False
            for button in self.buttons[:-1]:
                button.configure(state="normal")
            try:
                rows = task.result()
            except Exception:
                self.status.set("검사 중단 · 폴더, 사진과 기준 수를 확인하세요.")
                return
            self.rows = rows
            for r in rows:
                tag = "ok" if r.matched else "problem"
                self.table.item(str(r.number), values=(f"{r.number:02d}", r.expected or "—",
                                                      r.original, r.rescan, r.reason), tags=(tag,))
            ok = sum(r.matched for r in rows)
            self.status.set(f"사진 판독 일치 {ok}/30쌍    ·    확인 필요 {30-ok}쌍    ·    파일을 바꾼 뒤에는 다시 대조하세요.")
            self.buttons[-1].configure(state="normal")

        poll()

    def export(self):
        if not self.rows:
            return
        name = filedialog.asksaveasfilename(parent=self.root, defaultextension=".csv",
                                             initialfile=datetime.now().strftime("R57_%Y%m%d_%H%M%S.csv"),
                                             filetypes=[("CSV", "*.csv")])
        if name:
            try:
                path = Path(name)
                if path.suffix.lower() != ".csv":
                    raise ValueError
                field.write_csv(path, self.rows)
            except (ValueError, OSError):
                self.status.set("저장 실패 · 새 CSV 파일 이름과 쓰기 권한을 확인하세요.")
                return
            self.status.set("결과를 저장했습니다. 사진, 경로, 코드 원문은 포함되지 않습니다.")


def run():
    root = tk.Tk()
    Workbench(root)
    root.mainloop()
