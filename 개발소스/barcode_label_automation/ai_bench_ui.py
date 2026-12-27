"""Offline command proof and separate operator observations."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog
from PIL import ImageTk
from . import ai_bench as device


class DeviceWindow:
    def __init__(self, root):
        self.root = root
        self.profile = None
        root.title("채움LAB  |  기종별 열전사 시험")
        body = ttk.Frame(root, padding=12)
        body.pack(fill="both", expand=True)
        self.status = tk.StringVar(value="기종을 선택하세요. 프린터에 전송하지 않습니다.")
        header = ttk.Frame(body)
        header.pack(fill="x")
        self.menu = ttk.Combobox(header, width=35, state="readonly",
            values=[f"{p.brand.upper()}   {p.model}    ·    {p.dpi} dpi" for p in device.PROFILES])
        self.menu.pack(side="left")
        self.menu.bind("<<ComboboxSelected>>", self.change)
        self.export = ttk.Button(header, text="시험 도안 저장", command=self.project, state="disabled")
        self.export.pack(side="right")
        ttk.Label(body, text="100 × 100 mm  ·  간격 3 mm  ·  리본 사용  |  기종 변경 시 입력이 초기화됩니다.", padding=(0,8)).pack(anchor="w")
        area = ttk.Frame(body)
        area.pack(fill="both", expand=True)
        self.side = min(425, max(230, root.winfo_screenheight()-350), max(230, root.winfo_screenwidth()-530))
        self.canvas = tk.Canvas(area, width=self.side, height=self.side, bg="#eef2f6", highlightthickness=0)
        self.canvas.pack(side="left", padx=(0,12))
        form = ttk.LabelFrame(area, text="현장 실측 기록", padding=8)
        form.pack(side="left", fill="both", expand=True)
        self.fields = []
        for i, title in enumerate(("펌웨어 버전", "연결 방식", "스캐너 모델", "80 mm 선 실측(mm)",
                                   "열전사·갭 설정", "문자·잘림·정렬", "1매 출력·급지")):
            ttk.Label(form, text=title).grid(row=i,column=0,sticky="w",pady=3)
            value = tk.StringVar()
            options = ("USB","LAN","시리얼","기타") if i == 1 else ("미확인","정상","이상")
            widget = (ttk.Combobox(form, textvariable=value, state="readonly", values=options, width=18)
                      if i == 1 or i >= 4 else ttk.Entry(form, textvariable=value, width=21))
            widget.grid(row=i,column=1,sticky="ew",padx=5)
            self.fields.append(value)
        self.scans = []
        self.readers = []
        ttk.Label(form, text="시험지 스캔 후 Enter · 원문 저장 안 함").grid(
            row=7,column=0,columnspan=3,sticky="w",pady=6)
        for i, title in enumerate(device.KINDS):
            ttk.Label(form, text=title).grid(row=i+8,column=0,sticky="w",pady=3)
            status = tk.StringVar(value="미확인")
            raw = tk.StringVar()
            raw.trace_add("write", lambda *_, s=status:s.set("미확인"))
            entry = ttk.Entry(form, width=20, show="*", textvariable=raw)
            entry.grid(row=i+8,column=1,sticky="ew",padx=5)
            ttk.Label(form, textvariable=status).grid(row=i+8,column=2)
            entry.bind("<Return>", lambda _, n=i:self.scan(n))
            self.scans.append(status)
            self.readers.append((entry,raw))
        self.save = ttk.Button(form, text="현장 기록 저장", command=self.log, state="disabled")
        self.save.grid(row=11,column=0,columnspan=3,pady=(10,0),sticky="ew")
        ttk.Label(body,textvariable=self.status,wraplength=655,padding=(0,7)).pack(anchor="w")
        ttk.Label(body,text="실제 출력은 디자이너에서 프린터·해상도·리본을 확인한 뒤 진행하세요. 실물 승인은 별도입니다.",
                  wraplength=655).pack(anchor="w")

    def scan(self, n):
        raw = self.readers[n][1]
        text = raw.get()
        raw.set("")
        status = "일치" if text == device.VALUES[n] else ("불일치" if text else "미확인")
        self.scans[n].set(status)
        if n < 2 and status == "일치":
            self.readers[n+1][0].focus_set()
        return "break"

    def change(self, event=None):
        self.profile = None
        self.export.configure(state="disabled")
        self.save.configure(state="disabled")
        self.canvas.delete("all")
        for i, value in enumerate(self.fields):
            value.set("미확인" if i >= 4 else "")
        for _, raw in self.readers:
            raw.set("")
        if self.menu.current() < 0:
            return
        p = device.PROFILES[self.menu.current()]
        try:
            page = device.simulate(p, Path.cwd())
            pixels = page.width
            page.thumbnail((self.side, self.side))
            self.image = ImageTk.PhotoImage(page.convert("RGB"), master=self.root)
            self.canvas.create_image(self.side//2, self.side//2, image=self.image)
        except Exception:
            self.status.set("명령 재구성 또는 코드 검사 실패 · R5_Check.cmd로 구성을 확인하세요.")
            return
        self.profile = p
        self.export.configure(state="normal")
        self.save.configure(state="normal")
        self.status.set(f"{p.language.upper()} 모의 검사 통과 · {pixels} × {pixels} 도트 · 코드 3/3 · 최대 인쇄 폭 {p.width_mm:g} mm")

    def project(self):
        folder = filedialog.askdirectory(parent=self.root, title="시험 도안 저장 폴더")
        if folder:
            try:
                path = device.export_project(self.profile, Path(folder))
            except FileExistsError:
                self.status.set("같은 시험지가 있습니다. 다른 폴더를 선택하세요.")
            except Exception:
                self.status.set("시험지 저장 실패 · 폴더 권한을 확인하세요.")
            else:
                self.status.set(f"{path.name} 저장 완료")

    def log(self):
        if any(raw.get() for _,raw in self.readers):
            self.status.set("스캔 입력을 Enter로 마치거나 입력칸을 비우세요.")
            return
        values = [v.get() for v in self.fields]
        try:
            result = device.record(self.profile, *values[:4], values[4:], [v.get() for v in self.scans])
        except ValueError as ex:
            self.status.set(str(ex))
            return
        folder = filedialog.askdirectory(parent=self.root, title="현장 기록 보관 폴더")
        if folder:
            try:
                path = device.save_record(folder, result)
            except OSError:
                self.status.set("저장 실패 · 폴더 쓰기 권한을 확인하세요.")
                return
            self.status.set(f"{result['state']} · {path.name}")


def run():
    root = tk.Tk()
    DeviceWindow(root)
    root.mainloop()
