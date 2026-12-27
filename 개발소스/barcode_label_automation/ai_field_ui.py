"""R5.8 private field & device measurement workbench. No API, discovery or printing."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, simpledialog, ttk

from PIL import ImageOps, ImageTk

from . import ai_device as dev
from . import ai_device_ui as dev_ui
from . import ai_field as field


class Workbench:
    def __init__(self, root):
        self.root = root
        self.folder = None
        self.rows = []
        self.profile = None
        self.evaluations = []
        self.busy = False
        root.title("채움LAB R5.8   ·   실물 라벨 사진 대조 및 기종별 실측")
        area = ttk.Frame(root, padding=14)
        area.pack(fill="both", expand=True)
        head = ttk.Frame(area)
        head.pack(fill="x")
        ttk.Button(head, text="작업 폴더 선택", command=self.choose).pack(side="left")
        self.location = tk.StringVar(value="새 폴더 또는 기존 검사 폴더를 선택하세요.")
        ttk.Label(head, textvariable=self.location).pack(side="left", padx=10)

        self.device_var = tk.StringVar(value=dev_ui.profile_summary(None))
        ttk.Label(area, textvariable=self.device_var, wraplength=720, padding=(0, 6, 0, 0)).pack(anchor="w")
        ttk.Label(
            area,
            text="번호 선택 → 원본·재촬영 등록 및 기준 수 입력 → 전체 대조 → 기종 조건 설정 및 치수·스캐너 실측 기록",
            padding=(0, 6, 0, 8),
        ).pack(anchor="w")

        pane = ttk.Frame(area)
        pane.pack(fill="both", expand=True)
        columns = ("번호", "기준 수", "원본", "재촬영", "사진 대조 결과", "기종 실측")
        self.table = ttk.Treeview(pane, columns=columns, show="headings", selectmode="browse",
                                  height=max(6, min(18, (root.winfo_screenheight()-410)//28)))
        for name, width in zip(columns, (56, 74, 114, 114, 210, 150)):
            self.table.heading(name, text=name)
            self.table.column(name, anchor="center", width=width, minwidth=50)
        self.table.tag_configure("ok", foreground="#126444")
        self.table.tag_configure("pending", foreground="#7a5200")
        self.table.tag_configure("problem", foreground="#a22f1f")
        scroll = ttk.Scrollbar(pane, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", lambda _: self.preview())

        actions = ttk.Frame(area)
        actions.pack(fill="x", pady=(9, 4))
        self.buttons = []
        for title, fn in (("원본 등록", lambda: self.add("original")),
                          ("재촬영 등록", lambda: self.add("rescan")),
                          ("기준 수 입력", self.count), ("사진 보기", self.preview),
                          ("전체 대조", self.check), ("CSV 저장", self.export)):
            button = ttk.Button(actions, text=title, command=fn, state="disabled")
            button.pack(side="left", padx=(0, 5))
            self.buttons.append(button)

        device_bar = ttk.Frame(area)
        device_bar.pack(fill="x", pady=(0, 8))
        self.device_buttons = []
        for title, fn in (("기종 조건 설정", self.edit_profile),
                          ("실측·스캐너 기록", self.edit_measurement),
                          ("기종 검수표 저장", self.export_acceptance)):
            button = ttk.Button(device_bar, text=title, command=fn, state="disabled")
            button.pack(side="left", padx=(0, 5))
            self.device_buttons.append(button)

        self.status = tk.StringVar(value="폴더를 열면 30개 번호가 표시됩니다.")
        ttk.Label(area, textvariable=self.status, wraplength=720).pack(anchor="w")
        ttk.Label(
            area,
            text="파일은 이 PC에 저장됩니다. 사진 판독과 기종 실측(치수·스캐너·표기)은 별도 게이트이며 자동 승인되지 않습니다.",
            wraplength=720, padding=(0, 6),
        ).pack(anchor="w")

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
            dev.load_profile(folder)
            dev.load_measurements(folder)
            for name in field.SIDES:
                (folder/name).mkdir(exist_ok=True)
        except (OSError, ValueError):
            self.status.set("폴더를 열지 못했습니다. 쓰기 권한, counts.txt(30줄) 및 기종 설정 파일을 확인하세요.")
            return
        self.folder = folder
        self.location.set("작업 폴더   " + folder.name[:38])
        self.refresh(1)

    def refresh(self, selected):
        self.rows = []
        self.evaluations = []
        for button in self.buttons:
            button.configure(state="normal")
        self.buttons[-1].configure(state="disabled")
        for button in self.device_buttons[:-1]:
            button.configure(state="normal")
        self.device_buttons[-1].configure(state="disabled")
        self.table.delete(*self.table.get_children())
        try:
            counts = field.load_counts(self.folder)
            self.profile = dev.load_profile(self.folder)
            measurements = dev.load_measurements(self.folder)
            self.device_var.set(dev_ui.profile_summary(self.profile))
            for i, value in enumerate(counts, 1):
                files = [len(field.candidates(self.folder/s, i)) for s in field.SIDES]
                sides = ["등록" if n == 1 else ("중복" if n else "누락") for n in files]
                m = measurements[i - 1]
                if self.profile is None:
                    m_text = "기종 조건 필요"
                elif dev._has_recorded_data(m):
                    m_text = "대조 대기"
                else:
                    m_text = "실측 대기"
                self.table.insert("", "end", iid=str(i), values=(f"{i:02d}", value or "—", *sides, "검사 전", m_text))
        except (OSError, ValueError):
            self.status.set("폴더, 기준 수 또는 기종 실측 파일을 다시 확인하세요.")
            for button in self.buttons + self.device_buttons:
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

    def _apply_evaluations(self):
        if not self.rows or not self.folder:
            return
        self.profile, self.evaluations = dev.evaluate_all(self.folder, self.rows)
        self.device_var.set(dev_ui.profile_summary(self.profile))
        for r, ev in zip(self.rows, self.evaluations):
            if self.profile is None:
                tag = "ok" if r.matched else "problem"
            elif ev.accepted:
                tag = "ok"
            elif r.matched and ev.verdict == "실측 대기":
                tag = "pending"
            else:
                tag = "problem"
            self.table.item(
                str(r.number),
                values=(f"{r.number:02d}", r.expected or "—", r.original, r.rescan, r.reason, ev.verdict),
                tags=(tag,),
            )
        ok = sum(r.matched for r in self.rows)
        if self.profile is None:
            self.status.set(f"사진 판독 일치 {ok}/30쌍    ·    확인 필요 {30-ok}쌍    ·    파일을 바꾼 뒤에는 다시 대조하세요.")
            self.device_buttons[-1].configure(state="disabled")
        else:
            dev_ok = sum(ev.accepted for ev in self.evaluations)
            self.status.set(
                f"사진 판독 일치 {ok}/30쌍    ·    기종 실측 적합 {dev_ok}/30쌍    ·    파일을 바꾼 뒤에는 다시 대조하세요."
            )
            self.device_buttons[-1].configure(state="normal")

    def check(self):
        if self.busy:
            return
        self.refresh(self.number())
        if not self.table.get_children() or self.buttons[0].instate(["disabled"]):
            return
        self.busy = True
        self.status.set("사진 판독 중…")
        for button in self.buttons + self.device_buttons:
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
            for button in self.buttons[:-1] + self.device_buttons[:-1]:
                button.configure(state="normal")
            try:
                rows = task.result()
                self.rows = rows
                self._apply_evaluations()
            except Exception:
                self.rows = []
                self.evaluations = []
                self.status.set("검사 중단 · 폴더, 사진, 기준 수 및 기종 설정을 확인하세요.")
                return
            self.buttons[-1].configure(state="normal")

        poll()

    def edit_profile(self):
        if self.busy or not self.folder:
            return
        saved = dev_ui.edit_profile_dialog(self.root, self.folder)
        if saved is not None:
            self.profile = saved
            self.device_var.set(dev_ui.profile_summary(saved))
            if self.rows:
                self._apply_evaluations()
            else:
                self.refresh(self.number())

    def edit_measurement(self):
        if self.busy or not self.folder:
            return
        n = self.number()
        try:
            prof = dev.load_profile(self.folder)
        except (OSError, ValueError):
            self.status.set("기종 조건 파일을 먼저 확인하세요.")
            return
        saved = dev_ui.edit_measurement_dialog(self.root, self.folder, n, prof)
        if saved is not None:
            if self.rows:
                self._apply_evaluations()
            else:
                self.refresh(n)

    def export(self):
        if not self.rows:
            return
        name = filedialog.asksaveasfilename(parent=self.root, defaultextension=".csv",
                                             initialfile=datetime.now().strftime("R58_%Y%m%d_%H%M%S.csv"),
                                             filetypes=[("CSV", "*.csv")])
        if name:
            try:
                path = Path(name)
                if path.suffix.lower() != ".csv":
                    raise ValueError
                reviews = [ev.verdict for ev in self.evaluations] if (self.profile and self.evaluations) else None
                field.write_csv(path, self.rows, reviews=reviews)
            except (ValueError, OSError):
                self.status.set("저장 실패 · 새 CSV 파일 이름과 쓰기 권한을 확인하세요.")
                return
            self.status.set("결과를 저장했습니다. 사진, 경로, 코드 원문은 포함되지 않습니다.")

    def export_acceptance(self):
        if not self.rows or not self.profile or not self.evaluations:
            return
        name = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".md",
            initialfile=datetime.now().strftime("R58_DeviceRecord_%Y%m%d_%H%M%S.md"),
            filetypes=[("Markdown", "*.md")],
        )
        if name:
            try:
                path = Path(name)
                if path.suffix.lower() != ".md":
                    raise ValueError
                dev.write_acceptance_markdown(path, self.profile, self.rows, self.evaluations)
            except (ValueError, OSError):
                self.status.set("검수표 저장 실패 · 새 .md 파일 이름과 쓰기 권한을 확인하세요.")
                return
            self.status.set("기종 검수표를 저장했습니다. 공개 승인 문서가 아니며 원문·경로·해시는 제외됩니다.")


def run():
    root = tk.Tk()
    Workbench(root)
    root.mainloop()
