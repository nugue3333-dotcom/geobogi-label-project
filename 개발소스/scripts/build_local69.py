"""Build a new local-only designer from the unmodified R68 operator test ZIP."""
from pathlib import Path
import re, json, hashlib, zipfile, sys

src = Path(sys.argv[1])
out = Path(sys.argv[2])
with src.open("rb") as f:
    if hashlib.file_digest(f,"sha256").hexdigest() != "905eb82a942aef98a159ac527ef133518cdaae03a2a9d07deb3c18076e457e7b":
        raise ValueError("Expected the archived R6.8 OCR test package")
if out.exists() or out.with_suffix(".zip").exists():
    raise SystemExit("Use a new empty destination path")
with zipfile.ZipFile(src) as z:
    for rec in z.infolist():
        p = Path(rec.filename)
        if p.parts[0] != "R68" or ".." in p.parts:
            raise ValueError("R68 ZIP required")
        if rec.is_dir():
            continue
        dst = out / p.relative_to("R68")
        dst.parent.mkdir(parents=True,exist_ok=True)
        dst.write_bytes(z.read(rec))
root=out/'app'/'barcode_label_automation'
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
index = out/'R68_files.json'
if not all(digest(out/p)==v for p,v in json.loads(index.read_text()).items()):
    raise ValueError("Source file mismatch")
index.unlink()
def splice(s,start,end,body=''):
    i=s.index(start)
    j=s.index(end,i+len(start))
    return s[:i]+body+s[j:]
def read(name):
    return (root/(name+'.py')).read_text(encoding='utf8')
def put(name, s):
    compile(s,name,'exec')
    (root/(name+'.py')).write_text(s,encoding='utf8')
s=read('label_designer_app')
s=s.replace('R6.7 Operator · 운영자 전용','R6.9 · 로컬 OCR').replace('R6.7 Operator','R6.9')
s=splice(s,'                ("Gemini 키 연결...', '                ("인쇄(P)', '''                ("OCR 도안 인식...", self.open_ocr_tools),
''')
s=s.replace('                    ("AI 사진 도안 변환...", self.start_ai_import),\n','')
s=splice(s,'    def _configure_photo_ai','    def review_layout')
s=splice(s,'        def import_photo()', '        def layout()')
s=splice(s,'        ttk.Button(body, text="AI 사진', '        ttk.Button(body, text="현재 도안 인식"', '''        ttk.Button(body, text="이미지 선택 후 인식", command=lambda: recognize(True), style="Primary.TButton").pack(fill="x", pady=3)
''')
s=splice(s,'        ttk.Label(body, text="러시아어·영어 혼합 도안','                  wraplength=420', '''        ttk.Label(body, text="이미지를 이 PC에서만 처리합니다. 한글과 영어가 섞이면 한국어를 선택하세요.\\n표는 칸별로 읽고 서로 다른 결과는 원본과 비교합니다.",
''')
s=splice(s,'    def start_apply_design_template(self)', '    def _confirm_artwork_candidates', '''    def start_apply_design_template(self) -> None:
        from .ocr_dialog import start_import
        start_import(self)

''')
s=splice(s,'                if job.get("release_credit"):', '                self.status_var.set(f"{title} 결과 적용을 취소')
s=splice(s,'            "1. 용지 규격을 확인하고 파일 → AI','            "3. 인식 값 전체 확인', '''            "1. 용지 규격을 확인하고 파일 → OCR 도안 인식 → 이미지 선택 후 인식을 누르세요.\\n"
            "2. 보정 결과를 확인한 후 인식 시작을 누르세요. 표에서 판독이 다르면 원본과 비교하세요.\\n"
''')
s=s.replace('return "채움랩 라벨 디자이너"', 'return "채움LAB R6.9 · 로컬 OCR"')
s=s.replace('candidates.sort(key=lambda e: not (e.get("ai_hri_conflict") and not ai_review.confirmed(e)))','candidates.sort(key=lambda e: (ai_review.confirmed(e), not e.get("ai_hri_conflict"), not e.get("ai_low_confidence")))')
put('label_designer_app',s)
roles=read('ai_gemini').split('ROLES = ',1)[1].split('MIN_ELEMENT_MM',1)[0].rstrip()
s=read('ai_review').replace('from .ai_gemini import ROLES, PARTS','ROLES = '+roles).replace('AI 추정','최초 후보')
s=s.replace('def describe(e, candidates=()):','''def ambiguous_id(value):
    # Advisory only. Do not infer that a letter must be a digit.
    return bool(re.fullmatch(r"[A-Z0-9]{8,24}",value) and re.search("[A-Z]",value)
                and re.search("[O0I1]",value) and (re.search("[0-9]",value) or value[0] in "OI"))


def describe(e, candidates=()):''')
s=s.replace('        notes.append("낮은 신뢰도")','''        notes.append("낮은 신뢰도")
        if ambiguous_id(str(e.get("text",""))):
            notes.append("0과 O, 1과 I를 원본과 대조하세요.")''')
put('ai_review',s)
put('ai_vision',read('ai_vision').replace('both Gemini and ZXing','local recognition').replace('AI와 달라','최초 후보와 달라'))
put('ai_compare',read('ai_compare').replace('from .ai_import import','from .ocr_import import'))
put('ai_geometry',read('ai_geometry').replace('전송 이미지','원본 이미지').replace('전송 픽셀','원본 픽셀'))
s=read('ai_ui')
s='"""On-device OCR. All UI runs on the Tk main thread."""\n'+s.split('\n',1)[1]
s=s.replace('import os\n','').replace('from .ai_import import','from .ocr_import import').replace('from .operator_table import','from .ocr_table import')
s=s.replace('사진 도안 변환','OCR 도안 인식').replace('분석할 이미지  ·  이 영역만 전송','인식할 영역  ·  이 PC에서 처리')
s=splice(s,'    consent = tk.BooleanVar', '    points, choice')
s=splice(s,'    connection = app.', '    def update_buttons')
s=splice(s,'        cloud.configure','    def refresh','\n')
s=s.replace('        consent.set(False)\n','')
s=splice(s,'    def choose(online):','    panes[0].bind','''    def choose():
        if prepared is not None:
            choice.append(prepared)
            dialog.destroy()

''')
s=splice(s,'    detail = ("외부 전송','    refresh("auto")','''    buttons = ttk.Frame(body)
    buttons.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(4, 0))
    ttk.Button(buttons, text="취소", command=dialog.destroy).pack(side="left")
    local = ttk.Button(buttons, text="인식 시작", command=choose, style="Primary.TButton")
    local.pack(side="right")
    ttk.Label(buttons, text="표는 칸 수에 따라 시간이 걸릴 수 있습니다.").pack(side="right",padx=10)
''')
s=splice(s,'    billed = draft.source', '    dialog.bind("<Escape>"','''    ttk.Button(body, text="초안 적용", command=accept, style="Primary.TButton").pack(side="right")
''')
s=splice(s,'    image, approved = selection','    def install(draft):','''    image = selection
    base_dir = Path(app.base_dir)

    def worker():
        token = host._OCR_LANGUAGE.set(language)
        try:
            return analyze(image, label, base_dir=base_dir)
        finally:
            host._OCR_LANGUAGE.reset(token)

    def apply(draft):
        if signature != app._current_payload_signature():
            app.status_var.set("인식 중 문서가 변경되어 적용을 중단했습니다.")
            return
        from .table_retry import review
        if not review(app, image, draft.elements):
            app.status_var.set("비교를 취소했습니다. 도안은 변경되지 않았습니다.")
            return
        draft.elements = [host._normalize_element(e) for e in draft.elements]
        if _confirm(app, image, label, draft) and install(draft):
            app.status_var.set("로컬 OCR 적용 · 인식 값과 배치를 각각 확인하세요.")

''')
s=s[:s.index('    app._start_background_job("사진 도안 분석"')]+'''    app._start_background_job("로컬 OCR 인식", worker, apply)
'''
put('ocr_dialog',s)
s=read('ai_import')
s='"""Create editable drafts locally. Keep previous document metadata for round trips."""\n'+s[s.index('from __future__'):]
s=s.replace('from . import ai_gemini as gemini\n','').replace('from .ai_relay import Relay\n','').replace('from . import ai_geometry as geometry\n','').replace('import re\n','')
s=splice(s,'def _one_of','def _crosscheck_hri')
s=splice(s,'def analyze(', '    if not elements:\n        raise ValueError("도안 후보가', '''def analyze(image, label, *, base_dir):
    from . import ocr_table, ai_local
    w, h = _number(label["width_mm"]), _number(label["height_mm"])
    if min(w, h)<1 or max(w, h)>300:
        raise ValueError("도안 인식 규격은 1~300 mm입니다.")
    source = "로컬 OCR"
    notices, trace = [], {}
    grid = ocr_table.detect(image)
    if grid is not None:
        elements, notices = ocr_table.transcribe(grid, image, label, base_dir)
    else:
        elements = ai_local.recognize(image, label, base_dir=base_dir)
        if any(e.get("type") in WORDS for e in elements):
            notices.append("띄어쓰기·줄바꿈·앞자리 0을 확인하세요.")
    elements, messages = reconcile(image, elements, w, h, trace=trace)
    notices.extend(messages)
''')
put('ocr_import',s)
s=read('operator_table').replace('import json\n','').replace('from . import ai_gemini as api\n','')
s=splice(s,'def specification(', 'def clean(')
s=splice(s,'def parse(', 'def read_cell(')
s=s[:s.index('def transcribe(')]+'''def transcribe(grid, image, label, base_dir):
    from .table_retry import retry
    from .ai_review import ambiguous_id
    from .label_designer_app import _OCR_LANGUAGE
    values, compare, caution, missing, notes = {}, {}, set(), [], []
    total = 0
    similar = []
    double = _OCR_LANGUAGE.get() in ("kor+eng","eng")
    missed_margin = False
    for cell in grid.cells:
        name = cell.name
        first = read_cell(image, cell, base_dir)
        if not name.startswith("r"):
            if first:
                values[name] = first
            else:
                missed_margin = True
            continue
        total += 1
        other = retry(image, cell, first, base_dir) if double else ""
        if not (first or other):
            missing.append(name)
            continue
        values[name] = first or other
        if ambiguous_id(first) or ambiguous_id(other):
            caution.add(name)
            similar.append(name)
        if other and other != first:
            compare[name] = (name, cell.box, other, not first)
        if (len(first.splitlines()) != cell.lines or (double and not other)
                or name in compare or edge_only(image, cell)):
            caution.add(name)
    if missing:
        raise ValueError(f"표 {total}칸 중 {len(missing)}칸 미판독 · " + ", ".join(missing[:8])
                         + " (r행, c열). 원본이나 네 모서리를 확인하세요. 적용을 중단했습니다.")
    recovered = sum(v[3] for v in compare.values())
    notes.append(f"표 {len(grid.ys)-1}행 × {len(grid.xs)-1}열 · 문자 {total}칸 · 빈칸과 병합을 대조하세요.")
    if double:
        notes.append(f"두 결과 차이 {len(compare)-recovered}칸 · 재판독으로 찾은 후보 {recovered}칸 · 일치한 값도 확인하세요.")
    if similar:
        notes.append(f"0/O, 1/I 혼동 가능 {len(similar)}칸 · " + ", ".join(similar[:8]) + " · 개별 확인하세요.")
    if missed_margin:
        notes.append("표 바깥에 읽지 못한 문구가 있습니다.")
    notes.append("모델명·숫자·줄바꿈을 확인하세요. 로고와 색상은 자동 복원하지 않습니다.")
    items = render(grid, image, label, values, caution)
    words = (e for e in items if e["type"] in ("text","multiline_text"))
    for cell in grid.cells:
        if cell.name in values:
            e = next(words)
            if cell.name in compare:
                e["_retry"] = compare[cell.name]
    return items, notes


def edge_only(image, cell):
    import numpy as np
    ink = np.asarray(image.crop(cell.box).convert("L")) < 190
    return min(ink.shape)>=10 and ink.any() and not ink[1:-1,1:-1].any()
'''
put('ocr_table',s)
s=read('table_retry').replace('from .operator_table import','from .ocr_table import').replace('R6.8 로컬 OCR · 서로 다른 결과 검수','로컬 OCR · 원본 대조')
s=s.replace('    done = False','    done = False\n    pending = []')
s=s.replace('    def show():','''    def show():''').replace('e,(name,rect,value)=rows[index]','e,(name,rect,value,required)=rows[index]')
s=splice(s,'        heading.configure(', '        pic=image.crop', '''        reason = "첫 판독 실패 · B를 확인하거나 취소하세요." if required else "원본의 숫자·기호와 줄바꿈을 확인하세요."
        heading.configure(text=f"{index+1} / {len(rows)}     {name} (r행 c열)   {reason}")
        first.configure(state="disabled" if required else "normal")
        skip.configure(state="disabled" if any(data[3] for _,data in rows[index:]) else "normal")
''')
s=s.replace("zip(boxes,(e['text'],value))","zip(boxes,('미판독' if required else e['text'],value))")
s=splice(s,'    def finish():', '    show()\n    win.grab_set()', '''    def finish():
        nonlocal done
        if any(data[3] for _,data in rows[index:]):
            return
        for e, value in pending:
            e.update(text=value, type="multiline_text" if "\\n" in value else "text", review_confirmed=False)
        done=True
        win.destroy()

    def choose(second):
        nonlocal index
        e,(_,_,value,required)=rows[index]
        if second:
            pending.append((e, value))
        elif required:
            return
        index+=1
        if index==len(rows):
            finish()
        else:
            show()

    first = ttk.Button(body,text="A 유지",command=lambda:choose(False))
    first.grid(row=2,column=0)
    ttk.Button(body,text="B 사용",command=lambda:choose(True)).grid(row=2,column=1)
    skip=ttk.Button(win,text="남은 칸은 A 유지하고 미리보기",command=finish)
    skip.pack(pady=6)
    ttk.Button(win,text="인식 취소",command=win.destroy).pack(pady=6)
    win.bind("<Escape>",lambda _:win.destroy())
''')
s=s.replace('        box.grid(row=1,column=col', '        box.tag_configure("difference",background="#FFE3A4", foreground="#263548")\n        box.grid(row=1,column=col')
s=s.replace('        for box,s in zip(boxes,', """        original = e["text"]
        diff = next((n for n,(x,y) in enumerate(zip(original, value)) if x!=y),
                    min(len(original), len(value)))
        for box,s in zip(boxes,""")
s=s.replace('            box.configure(state="disabled")', """            if not required and diff<len(s):
                box.tag_add("difference", f"1.0 + {diff} chars", f"1.0 + {diff+1} chars")
                box.see(f"1.0 + {diff} chars")
            box.configure(state="disabled")""")
put('table_retry',s)
for name in ('ai_ui','ai_import','operator_table','ai_gemini','ai_outbox','ai_relay','operator_key'):
    (root/(name+'.py')).unlink()
s=read('../customer_setup')
s=splice(s,'    for key in ("GEMINI_', '    runtime = ROOT')
s=splice(s,'    from barcode_label_automation import ai_ui','    register_bundled_font')
s=splice(s,'    app.status_var.set(', '    if smoke:', '''    app.status_var.set("R6.9 로컬 OCR   |   파일 → OCR 도안 인식 → 이미지 선택 후 인식")
''')
s=s.replace("R6.8 Operator","R6.9 Local OCR").replace("R68-Operator","R69-Local").replace("R68_","R69_").replace("무료 · 로컬 OCR R6.8을 선택하세요. 운영자 전용입니다.","파일 → OCR 도안 인식을 선택하세요. 내부 시험용입니다.")
put('../customer_setup',s)
(out/'먼저읽기.txt').write_text("""채움LAB R6.9 로컬 OCR | Windows x64 내부 시험판
1. 새 폴더에 전부 압축 해제 후 Setup.exe 실행. 기존 버전은 그대로 유지됩니다.
   설치하지 않는 경우 같은 폴더의 ChaeumLAB_Designer.exe를 실행하세요.
2. 제목 표시줄에 R6.9가 있는지 확인합니다. 파일 → OCR 도안 인식 → 이미지 선택 후 인식.
   한글과 영어가 섞이면 한국어를 선택하세요. 기본 포함 언어는 한국어와 영어입니다.
3. 표 이미지는 원본 사용, 기울어진 사진은 네 모서리를 지정한 후 인식 시작.
   격자 표는 한 칸씩 읽습니다. 칸 수에 따라 수 분 걸릴 수 있습니다.
4. 원본과 비교해 A 유지 또는 B 사용. A가 비어 있으면 B를 대조하거나 취소합니다.
   두 값이 모두 틀린 경우 도안 적용 후 인식 값 전체 확인에서 수정합니다.
5. 초안 적용 후 개별 확인 표시를 먼저 검수하고, 전체 값과 배치를 각각 확인합니다.
   누락이나 잘못된 코드가 있으면 출력하지 마세요. 실제 장비 검증 전 양산용으로 사용하지 마세요.
6. 사진 인식은 이 PC에서 처리합니다. 참고 이미지와 검수용 사본이 PC에 남습니다.
""",encoding="utf-8-sig")
import os, shutil, tempfile, subprocess
EXE="ChaeumLAB_Designer.exe"
def launchers(target):
    version = "6.9"
    edition = "LocalOCR"
    title = f"R{version} {edition}"
    src = Path(__file__).resolve().parent.parent/"developer/winbuild"
    if not src.exists():
        src = Path(__file__).resolve().parent/"developer/winbuild"
    zig = [os.environ["ZIG"]] if "ZIG" in os.environ else [sys.executable, "-m", "ziglang"]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copyfile(src/"brand.ico", work/"brand.ico")
        manifest = (src/"r5.manifest").read_text(encoding="utf-8").replace("5.9", version).replace("LabelPilot", "Designer"+edition)
        (work/"r5.manifest").write_text(manifest, encoding="utf-8")
        launcher = (src/"launcher.c").read_text(encoding="utf-8").replace("start_r5.py", "customer_setup.py").replace("R5.9", title)
        launcher = splice(launcher, '    if(!wcscmp(args,L"--check"))', "    return rc;", '''    if(!wcscmp(args,L"--self-test")) argv[argc++]=L"--self-test";
    else if(*args) return 2;
    int rc=run(argc,argv);
    if(rc && rc!=3 && argc==6) return failure(L"RELEASE_TITLE 실행 파일을 확인하세요.");
''').replace('RELEASE_TITLE', title)
        if "customer_setup.py" not in launcher or "--gemini" in launcher:
            raise ValueError("Unexpected launcher")
        (work/"launcher.c").write_text(launcher, encoding="utf-8")
        for name, description in ((EXE, "Designer"), ("Setup.exe", "Setup")):
            rc = (src/"launcher.rc").read_text(encoding="utf-8").replace("5,9,0,0", version.replace(".", ",")+",0,1").replace(
                "5.9.0.0", version+".0.1").replace("5.9", version).replace(f"Label Designer - R{version} Internal Test",
                description+" - "+title).replace("ChaeumLAB_R5_9.exe", name)
            (work/"launcher.rc").write_text(rc, encoding="utf-8")
            subprocess.run([*zig, "rc", "/fo", "launcher.res", "--", "launcher.rc"], cwd=work, check=True)
            subprocess.run([*zig, "cc", "-target", "x86_64-windows-gnu", "-municode", "-Wl,--subsystem,windows",
                            "-O2", "-s", "launcher.c", "launcher.res", "-o", str(target/name)], cwd=work, check=True)
launchers(out.resolve())

sys.path.insert(0,str(out.resolve()/'app'))
import customer_setup as setup
files=setup.inventory(out,source=True)
(out/setup.INDEX).write_text(json.dumps(files,ensure_ascii=False,sort_keys=True,indent=2),encoding="utf8")
setup.verify(out,(out/setup.INDEX).read_bytes(),source=True)
print(len(files),'verified')
with zipfile.ZipFile(out.with_suffix('.zip'),'x',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as archive:
    for f in sorted(out.rglob('*')):
        if f.is_file():
            archive.write(f, f.relative_to(out.parent))
