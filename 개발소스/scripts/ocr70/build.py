from pathlib import Path
import hashlib,sys,json,os,zipfile,shutil,tempfile,subprocess
src,out,font,license=map(Path,sys.argv[1:5])
second,notice=map(Path,sys.argv[5:7])
if out.exists() or out.with_suffix('.zip').exists(): raise ValueError('new output required')
with src.open('rb') as f:
    if hashlib.file_digest(f,'sha256').hexdigest()!='337f676873ecd85715e596b2923bb231b7898a7b4b0588b46d5c6ca0ab94199f':raise ValueError('R69 original required')
with zipfile.ZipFile(src) as z:
    for name in z.namelist():
        dest=out/Path(name).relative_to('ChaeumLAB_R69_Local_OCR')
        dest.parent.mkdir(exist_ok=True,parents=True)
        dest.write_bytes(z.read(name))
(out/'R69_files.json').unlink()
shutil.copyfile(font,out/'assets/fonts/LiberationSans-Regular.ttf')
shutil.copyfile(license,out/'licenses/LiberationSans-OFL.txt')
shutil.copyfile(second,out/'assets/fonts/DejaVuSans.ttf')
shutil.copyfile(notice,out/'licenses/DejaVuSans.txt')
for extra in ('LiberationSerif-Regular.ttf','LiberationSans-Bold.ttf'):
    shutil.copyfile(font.with_name(extra),out/'assets/fonts'/extra)
root=out/'app/barcode_label_automation'
shutil.copyfile(Path(__file__).with_name('glyph.py'),root/'glyph.py')
def write(p,s):
    compile(s,str(p),'exec')
    p.write_text(s,encoding='utf-8')
for p in [out/'app/customer_setup.py',root/'label_designer_app.py']:
    write(p,p.read_text(encoding='utf-8').replace('R69','R70').replace('R6.9','R7.0'))
shutil.copyfile(Path(__file__).with_name('rules.py'),root/'ocr_rules.py')
p=root/'label_designer_app.py'
s=p.read_text(encoding='utf8').replace('        def recognize(load_image: bool) -> None:',"""        ttk.Label(body,text="표 검사 선택사항 · 열/글자 수/시작 문자 (예: 2/10/0)").pack(anchor="w")
        rule_text=tk.StringVar(master=dialog)
        ttk.Entry(body,textvariable=rule_text).pack(fill="x",pady=5)
        def recognize(load_image: bool) -> None:
            from .ocr_rules import parse
            try:
                rule=parse(rule_text.get())
            except ValueError as exc:
                messagebox.showwarning("표 검사",str(exc),parent=dialog)
                return""").replace('            self.start_apply_design_template()\n\n        def review()', '            from .ocr_dialog import start_import\n            start_import(self,rule=rule)\n\n        def review()')
assert 'start_import(self,rule=rule)' in s
write(p,s)
p=root/'ocr_dialog.py'
write(p,p.read_text(encoding='utf8').replace('def start_import(app):','def start_import(app,rule=None):').replace('analyze(image, label, base_dir=base_dir)','analyze(image, label, base_dir=base_dir, rule=rule)'))
p=root/'ocr_import.py'
write(p,p.read_text(encoding='utf8').replace('def analyze(image, label, *, base_dir):','def analyze(image, label, *, base_dir, rule=None):').replace('    if grid is not None:', '    if rule and (grid is None or rule[0]>=len(grid.xs)):\n        raise ValueError("검사할 열을 찾을 수 없습니다. 표 경계와 열 번호를 확인하세요.")\n    if grid is not None:').replace('transcribe(grid, image, label, base_dir)','transcribe(grid, image, label, base_dir, rule=rule)'))
p=root/'ocr_table.py' 
s=p.read_text(encoding='utf8').replace('    similar = []','    similar = []\n    shape_count = 0')
s=s.replace('        if not (first or other):','''        shape = ""
        if double and cell.lines == 1:
            from .glyph import decode
            sample = first or other
            if not sample or (len(sample)<=42 and sample.count(" ")<=2
                    and (any("0"<=x<="9" or "A"<=x<="Z" for x in sample) or sample.isascii())):
                shape = decode(image.crop(cell.box))
        if shape and not other:
            other = shape
        if not (first or other):''')
s=s.replace('        if other and other != first:\n            compare[name] = (name, cell.box, other, not first)','''        if shape and shape != first:
            shape_count += 1
        if (other and other != first) or (shape and shape != first):
            compare[name] = (name, cell.box, other, not first, shape)
''')
s=s.replace('    if similar:', '''    if shape_count:
        notes.append(f"글자 모양 대조로 추가 확인한 칸 {shape_count}개 · 원본을 기준으로 선택하세요.")
    if similar:''')
s=s.replace('def transcribe(grid, image, label, base_dir):','def transcribe(grid, image, label, base_dir, rule=None):\n    from .ocr_rules import mismatches\n    failed = []')
s=s.replace('        values[name] = first or other','        values[name] = first or other\n        if mismatches(rule,name,values[name]):\n            failed.append(name)\n            caution.add(name)')
s=s.replace('    if shape_count:', '    if rule:\n        notes.insert(0,f"표 {rule[0]}열 · 최초 후보 규격 불일치 {len(failed)}칸 (머리글 포함) " + ", ".join(failed[:10]) + " · 빈칸과 병합은 별도 확인하세요.")\n    if shape_count:')
s=s.replace('두 결과 차이' ,'판독 결과 차이')
write(p,s)
p=root/'table_retry.py'
s=p.read_text(encoding='utf8').replace('name,rect,value,required)=','name,rect,value,required,shape)=').replace('_,_,value,required)=','_,_,value,required,shape)=')
s=s.replace('        first.configure(state=', '''        if shape and shape not in (e['text'],value):
            third.configure(text="C 사용 · 글자 모양 대조    "+shape)
            third.pack(pady=5,before=skip)
        else:
            third.pack_forget()
        if shape and shape in (e['text'],value):
            hit = "B" if shape == value else "A"
            heading.configure(text=f"{index+1} / {len(rows)}    {name}   글자 모양 대조 후보 {hit}   ·   원본을 확인하세요.")
        first.configure(state=''')
s=s.replace('            pending.append((e, value))','            pending.append((e, shape if second==2 else value))')
s=s.replace('    skip=ttk.Button','    third=ttk.Button(win,text="C 사용",command=lambda:choose(2))\n    skip=ttk.Button')
write(p,s)
p=out/'먼저읽기.txt'
p.write_text(p.read_text(encoding='utf-8-sig').replace('3. 표 이미지는','   표 검사 예시 2/10/0은 2열에서 길이 10, 첫 글자 0을 검사합니다. 빈칸이면 규칙을 적용하지 않습니다.\n   첫 후보의 불일치 경고용입니다. 머리글도 포함하며 값을 수정하거나 승인하지 않습니다.\n3. 표 이미지는').replace('R6.9','R7.0').replace('4. 원본과 비교해 A 유지 또는 B 사용.', '4. A 기본, B 확대 판독입니다. 한 줄 영문 대문자·숫자 등은 글자 모양 대조도 시도합니다.\n   다른 후보가 추가되면 C 사용 버튼에 값이 표시됩니다. 원본 대조 후 선택합니다.'),encoding='utf-8-sig')
def splice(s,a,b,body):
    return s[:s.index(a)]+body+s[s.index(b,s.index(a)):]
import os, shutil, tempfile, subprocess
EXE="ChaeumLAB_Designer.exe"
def launchers(target):
    version = "7.0"
    edition = "LocalOCR"
    title = f"R{version} {edition}"
    src = Path(__file__).resolve().parent.parent/"developer/winbuild"
    if not src.exists():
        src = Path(__file__).resolve().parents[2]/"developer/winbuild"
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
