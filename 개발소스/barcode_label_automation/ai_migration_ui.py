"""R6.2 offline template migration, Excel reconnection and serial-resume workbench UI.

No external API calls, printer discovery, or raw customer data export.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import ai_migration as mig

GATE_TO_KO = {"pending": "미실행", "passed": "통과", "failed": "불합격"}
KO_TO_GATE = {v: k for k, v in GATE_TO_KO.items()}
LABEL_TO_CAT = {v: k for k, v in mig.CATEGORY_LABELS.items()}


def edit_slot_dialog(parent: tk.Misc, folder: Path, slot: int) -> mig.MigrationSlotConfig | None:
    plan = mig.load_plan(folder)
    current = plan.slots[slot - 1]
    tpl_path, _ = mig.slot_files(folder, slot)

    win = tk.Toplevel(parent)
    win.title(f"{slot:02d}번 이전 도안 분류·시트·번호·실물 확인")
    win.transient(parent)
    win.grab_set()
    frame = ttk.Frame(win, padding=14)
    frame.pack(fill="both", expand=True)

    ttk.Label(
        frame,
        text="발행 이력은 프로젝트 이동 시 복사되지 않습니다. 순번 규칙이 있는 도안은 기존 마지막 발행 번호와 재개 번호를 대조한 뒤 기록하고, 실물 판정은 첫 장·반복 출력과 스캐너 확인 후에만 기록하세요.",
        wraplength=460,
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))

    cat_var = tk.StringVar(master=win, value=mig.CATEGORY_LABELS[current.category])
    sheet_var = tk.StringVar(master=win, value=current.sheet_name)
    ser_var = tk.StringVar(master=win, value=GATE_TO_KO.get(current.serial_status, "미실행"))
    phys_var = tk.StringVar(master=win, value=GATE_TO_KO.get(current.physical_status, "미실행"))

    ttk.Label(frame, text="도안 분류").grid(row=1, column=0, sticky="w", padx=(0, 10), pady=3)
    ttk.Combobox(
        frame, textvariable=cat_var, values=tuple(mig.CATEGORY_LABELS.values()),
        state="readonly", width=26,
    ).grid(row=1, column=1, sticky="ew", pady=3)

    ttk.Label(frame, text="엑셀 시트 이름(비우면 첫 시트)").grid(row=2, column=0, sticky="w", padx=(0, 10), pady=3)
    ttk.Entry(frame, textvariable=sheet_var, width=28).grid(row=2, column=1, sticky="ew", pady=3)

    ttk.Label(frame, text="재개 일련번호 중복 대조").grid(row=3, column=0, sticky="w", padx=(0, 10), pady=3)
    ttk.Combobox(
        frame, textvariable=ser_var, values=("미실행", "통과", "불합격"),
        state="readonly", width=26,
    ).grid(row=3, column=1, sticky="ew", pady=3)

    ttk.Label(frame, text="실물 출력·스캔 현장 판정").grid(row=4, column=0, sticky="w", padx=(0, 10), pady=3)
    ttk.Combobox(
        frame, textvariable=phys_var, values=("미실행", "통과", "불합격"),
        state="readonly", width=26,
    ).grid(row=4, column=1, sticky="ew", pady=3)

    saved: list[mig.MigrationSlotConfig] = []

    def on_save() -> None:
        new_ser = KO_TO_GATE[ser_var.get()]
        new_phys = KO_TO_GATE[phys_var.get()]
        if (new_phys != "pending" or new_ser != "pending") and tpl_path is None:
            messagebox.showwarning("도안 등록 필요", "도안을 먼저 등록한 뒤 번호·실물 판정을 기록하세요.", parent=win)
            return
        try:
            cfg = mig.update_slot_config(
                folder,
                slot,
                category=LABEL_TO_CAT[cat_var.get()],
                sheet_name=sheet_var.get(),
                serial_status=new_ser,
                physical_status=new_phys,
                record_token=(new_phys != "pending" or new_ser != "pending"),
            )
        except (ValueError, OSError) as exc:
            messagebox.showwarning("슬롯 설정 확인", str(exc), parent=win)
            return
        saved.append(cfg)
        win.destroy()

    btns = ttk.Frame(frame)
    btns.grid(row=5, column=0, columnspan=2, sticky="e", pady=(12, 0))
    ttk.Button(btns, text="슬롯 설정 저장", command=on_save).pack(side="left", padx=(0, 6))
    ttk.Button(btns, text="설정 취소", command=win.destroy).pack(side="left")

    win.wait_window()
    return saved[0] if saved else None


class MigrationWorkbench:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.folder: Path | None = None
        self.plan: mig.MigrationPlan | None = None
        self.evaluations: list[mig.SlotEvaluation] = []
        self.busy = False

        root.title("채움LAB R6.2   ·   고객 도안 이전·재열기·DB 재연결 검증")
        area = ttk.Frame(root, padding=14)
        area.pack(fill="both", expand=True)

        head = ttk.Frame(area)
        head.pack(fill="x")
        ttk.Button(head, text="이전 작업 폴더 선택", command=self.choose).pack(side="left")
        self.location = tk.StringVar(value="비공개 이전 검증 폴더를 선택하세요.")
        ttk.Label(head, textvariable=self.location).pack(side="left", padx=10)

        self.plan_var = tk.StringVar(value="이전 계획: 폴더 선택 대기 (최소 3건 이상 목표와 실제 통과 수를 구분 기록)")
        ttk.Label(area, textvariable=self.plan_var, wraplength=820, padding=(0, 6, 0, 6)).pack(anchor="w")

        pane = ttk.Frame(area)
        pane.pack(fill="both", expand=True)
        columns = ("슬롯", "분류", "도안", "엑셀 DB", "검증 행", "소프트웨어 이전 검증", "재개 번호", "실물 출력·스캔", "최종 판정")
        self.table = ttk.Treeview(pane, columns=columns, show="headings", selectmode="browse", height=12)
        for name, width in zip(columns, (50, 128, 66, 68, 62, 182, 86, 102, 140)):
            self.table.heading(name, text=name)
            self.table.column(name, anchor="center", width=width, minwidth=46)
        self.table.tag_configure("ok", foreground="#126444")
        self.table.tag_configure("pending", foreground="#7a5200")
        self.table.tag_configure("problem", foreground="#a22f1f")
        scroll = ttk.Scrollbar(pane, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)

        bar = ttk.Frame(area)
        bar.pack(fill="x", pady=9)
        self.buttons: list[ttk.Button] = []
        for title, fn in (
            ("계획 수량 설정", self.change_planned),
            ("도안 등록", self.add_template),
            ("엑셀 DB 등록", self.add_excel),
            ("슬롯·실물 판정", self.configure_slot),
            ("이전 전체 검증", self.check_all),
            ("이전 대조표(.md) 저장", self.export_markdown),
            ("요약 CSV 저장", self.export_csv),
        ):
            btn = ttk.Button(bar, text=title, command=fn, state="disabled")
            btn.pack(side="left", padx=(0, 5))
            self.buttons.append(btn)

        self.status = tk.StringVar(value="작업 폴더를 열면 12개 이전 슬롯(기본 계획 3건)이 표시됩니다.")
        ttk.Label(area, textvariable=self.status, wraplength=820).pack(anchor="w")
        ttk.Label(
            area,
            text="다른 PC 격리 재열기(.clproject v1·v2), 발행 이력 비침범, 엑셀 선행 0 텍스트 서식, 203·300dpi 바코드 해독을 오프라인으로 검증합니다.",
            wraplength=820, padding=(0, 6),
        ).pack(anchor="w")

    def selected_slot(self) -> int:
        sel = self.table.selection()
        return int(sel[0]) if sel else 1

    def choose(self) -> None:
        if self.busy:
            return
        name = filedialog.askdirectory(parent=self.root, title="비공개 이전 검증 폴더 선택", mustexist=True)
        if name:
            self.open_folder(Path(name))

    def open_folder(self, folder: Path) -> None:
        try:
            self.plan = mig.load_plan(folder)
            (folder / mig.SLOTS_DIR).mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError):
            self.status.set("폴더를 열지 못했습니다. 쓰기 권한과 migration_plan.json 형식을 확인하세요.")
            return
        self.folder = folder
        self.location.set("작업 폴더   " + folder.name[:38])
        self.refresh(1)

    def refresh(self, slot: int = 1) -> None:
        if not self.folder:
            return
        self.evaluations = []
        for b in self.buttons[:-2]:
            b.configure(state="normal")
        self.buttons[-2].configure(state="disabled")
        self.buttons[-1].configure(state="disabled")
        self.table.delete(*self.table.get_children())
        try:
            self.plan = mig.load_plan(self.folder)
            self.plan_var.set(
                f"검토 목표 도안 수: {self.plan.planned_count}건 (최소 {mig.MIN_PLANNED}건 기준) · "
                "도안 및 엑셀 DB 등록 후 [이전 전체 검증]을 실행하세요."
            )
            for cfg in self.plan.slots:
                tpl, xls = mig.slot_files(self.folder, cfg.slot)
                self.table.insert(
                    "", "end", iid=str(cfg.slot),
                    values=(
                        f"{cfg.slot:02d}",
                        mig.CATEGORY_LABELS[cfg.category],
                        "등록" if tpl else "미등록",
                        "등록" if xls else "—",
                        "—",
                        "검증 전",
                        GATE_TO_KO.get(cfg.serial_status, "미실행"),
                        GATE_TO_KO.get(cfg.physical_status, "미실행"),
                        "검증 대기",
                    ),
                )
        except (OSError, ValueError):
            self.status.set("이전 계획 설정을 다시 확인하세요.")
            for b in self.buttons:
                b.configure(state="disabled")
            return
        self.table.selection_set(str(slot))
        self.table.see(str(slot))
        self.status.set("슬롯에 도안(.cllabel/.clproject)과 연결할 엑셀(.xlsx)을 등록할 수 있습니다.")

    def change_planned(self) -> None:
        if self.busy or not self.folder or not self.plan:
            return
        val = simpledialog.askinteger(
            "검토 목표 도안 수",
            f"이전 검토 목표 도안 수를 입력하세요 ({mig.MIN_PLANNED}~{mig.MAX_SLOTS}건):",
            parent=self.root,
            initialvalue=self.plan.planned_count,
            minvalue=mig.MIN_PLANNED,
            maxvalue=mig.MAX_SLOTS,
        )
        if val is not None:
            try:
                self.plan = mig.set_planned_count(self.folder, val)
            except (ValueError, OSError):
                self.status.set("목표 도안 수를 저장하지 못했습니다.")
                return
            self.refresh(self.selected_slot())

    def add_template(self) -> None:
        if self.busy or not self.folder:
            return
        s = self.selected_slot()
        name = filedialog.askopenfilename(
            parent=self.root,
            title=f"{s:02d}번 이전 도안 선택",
            filetypes=[("채움LAB 도안/프로젝트", "*.clproject *.gbproject *.cllabel *.gblabel *.json")],
        )
        if not name:
            return
        try:
            mig.register_slot_template(self.folder, s, Path(name))
        except FileExistsError:
            self.status.set("이미 도안이 등록된 슬롯입니다. 기존 슬롯 파일을 이동한 뒤 다시 등록하세요.")
            return
        except Exception:
            self.status.set("도안 등록 실패 · 파일 형식, 연결 이미지 자산 및 폴더 권한을 확인하세요.")
            return
        self.refresh(s)

    def add_excel(self) -> None:
        if self.busy or not self.folder:
            return
        s = self.selected_slot()
        name = filedialog.askopenfilename(
            parent=self.root,
            title=f"{s:02d}번 재연결 엑셀(.xlsx) 선택",
            filetypes=[("Excel 통합 문서", "*.xlsx")],
        )
        if not name:
            return
        try:
            mig.register_slot_excel(self.folder, s, Path(name))
        except FileExistsError:
            self.status.set("이미 엑셀 파일이 등록된 슬롯입니다.")
            return
        except (ValueError, OSError):
            self.status.set("엑셀 등록 실패 · .xlsx 파일과 쓰기 권한을 확인하세요.")
            return
        self.refresh(s)

    def configure_slot(self) -> None:
        if self.busy or not self.folder:
            return
        s = self.selected_slot()
        updated = edit_slot_dialog(self.root, self.folder, s)
        if updated is not None:
            self.refresh(s)

    def check_all(self) -> None:
        if self.busy or not self.folder:
            return
        self.busy = True
        self.status.set("다른 PC 격리 재열기 및 203·300dpi 바코드 역판독 검증 중…")
        for b in self.buttons:
            b.configure(state="disabled")
        folder = self.folder

        def work():
            return mig.evaluate_plan(folder)

        pool = ThreadPoolExecutor(max_workers=1)
        task = pool.submit(work)
        pool.shutdown(wait=False)

        def poll() -> None:
            if not task.done():
                self.root.after(80, poll)
                return
            self.busy = False
            for b in self.buttons[:-2]:
                b.configure(state="normal")
            try:
                plan, evals = task.result()
            except Exception:
                self.status.set("이전 검증 중단 · 도안 및 엑셀 파일을 확인하세요.")
                return
            self.plan = plan
            self.evaluations = evals
            for ev in evals:
                tpl_str = "등록" if ev.has_template else "미등록"
                xls_str = "등록" if ev.has_excel else "—"
                if ev.fully_accepted:
                    tag = "ok"
                elif ev.software_passed:
                    tag = "pending"
                elif not ev.has_template:
                    tag = ""
                else:
                    tag = "problem"
                ser_str = (
                    GATE_TO_KO.get(ev.serial_status, "미실행")
                    if ev.has_serial_rules
                    else ("해당 없음" if ev.has_template else "—")
                )
                self.table.item(
                    str(ev.slot),
                    values=(
                        f"{ev.slot:02d}",
                        mig.CATEGORY_LABELS[ev.category],
                        tpl_str,
                        xls_str,
                        ev.checked_rows if ev.has_template else "—",
                        ev.software_reason,
                        ser_str,
                        GATE_TO_KO.get(ev.physical_status, "미실행"),
                        ev.final_verdict,
                    ),
                    tags=(tag,) if tag else (),
                )
            sw_ok = sum(1 for e in evals if e.software_passed)
            full_ok = sum(1 for e in evals if e.fully_accepted)
            self.plan_var.set(
                f"검토 목표: {plan.planned_count}건   ·   소프트웨어 이전 적합: {sw_ok}건   ·   "
                f"번호·실물 확인 완료: {full_ok}건"
            )
            self.status.set(
                f"이전 검증 완료 · 목표 {plan.planned_count}건 중 소프트웨어 적합 {sw_ok}건, 최종 완료 {full_ok}건"
            )
            self.buttons[-2].configure(state="normal")
            self.buttons[-1].configure(state="normal")

        poll()

    def export_markdown(self) -> None:
        if not self.plan or not self.evaluations:
            return
        name = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".md",
            initialfile=datetime.now().strftime("R62_MigrationChecklist_%Y%m%d_%H%M%S.md"),
            filetypes=[("Markdown", "*.md")],
        )
        if name:
            try:
                path = Path(name)
                if path.suffix.lower() != ".md":
                    raise ValueError
                mig.write_migration_markdown(path, self.plan, self.evaluations)
            except (ValueError, OSError):
                self.status.set("저장 실패 · 새 .md 파일 이름과 쓰기 권한을 확인하세요.")
                return
            self.status.set("이전 대조표(.md)를 저장했습니다. 고객 파일 경로·원문 데이터는 포함되지 않습니다.")

    def export_csv(self) -> None:
        if not self.plan or not self.evaluations:
            return
        name = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".csv",
            initialfile=datetime.now().strftime("R62_MigrationSummary_%Y%m%d_%H%M%S.csv"),
            filetypes=[("CSV", "*.csv")],
        )
        if name:
            try:
                path = Path(name)
                if path.suffix.lower() != ".csv":
                    raise ValueError
                mig.write_migration_csv(path, self.plan, self.evaluations)
            except (ValueError, OSError):
                self.status.set("저장 실패 · 새 .csv 파일 이름과 쓰기 권한을 확인하세요.")
                return
            self.status.set("이전 요약 CSV를 저장했습니다. 고객 파일 경로·원문 데이터는 포함되지 않습니다.")


def run() -> None:
    root = tk.Tk()
    MigrationWorkbench(root)
    root.mainloop()
