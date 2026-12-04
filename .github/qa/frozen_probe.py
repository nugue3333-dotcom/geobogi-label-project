"""Capture the actual installed EXE's windows if the acceptance probe blocks."""
from pathlib import Path
import os, subprocess, json, time
import win32gui, win32process, win32con
from PIL import ImageGrab
tmp=Path(os.environ['RUNNER_TEMP'])
app=tmp/'Installed'
out=tmp/'qa'
out.mkdir(exist_ok=True)
p=subprocess.run([tmp/'setup'/'Setup.exe','/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',f'/DIR={app}'],timeout=150)
assert p.returncode==0
printer_names=[]
try:
    import win32print
    printer_names=[x[2] for x in win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL|win32print.PRINTER_ENUM_CONNECTIONS)]
except Exception as e:
    printer_names=[str(type(e).__name__)]
print('WINDOWS PRINTER QUEUES',json.dumps(printer_names,ensure_ascii=False),flush=True)
def windows():
    found=[]
    def visit(hwnd,_):
        if not win32gui.IsWindowVisible(hwnd):return
        _,pid=win32process.GetWindowThreadProcessId(hwnd)
        title=win32gui.GetWindowText(hwnd)
        children=[]
        win32gui.EnumChildWindows(hwnd,lambda h,_:children.append([win32gui.GetClassName(h),win32gui.GetWindowText(h)]),None)
        found.append({'hwnd':hwnd,'pid':pid,'title':title,'class':win32gui.GetClassName(hwnd),'children':children})
    win32gui.EnumWindows(visit,None)
    return found
with open(out/'frozen.stdout','wb') as stdout,open(out/'frozen.stderr','wb') as stderr:
    proc=subprocess.Popen([app/'라벨디자이너.exe','--workflow-smoke-test',out/'frozen'],stdout=stdout,stderr=stderr)
    for elapsed in range(0,61,5):
        if proc.poll() is not None:break
        time.sleep(5)
        records=windows()
        if elapsed in (10,25,50):
            ImageGrab.grab(all_screens=True).save(out/f'windows-{elapsed}.png')
            print('WINDOWS',elapsed,json.dumps(records,ensure_ascii=False),flush=True)
            (out/f'windows-{elapsed}.json').write_text(json.dumps(records,ensure_ascii=False),encoding='utf-8')
    if proc.poll() is None:
        print('FROZEN TIMEOUT: capture complete, terminating process tree',flush=True)
        subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],capture_output=True)
    else:
        print('FROZEN EXIT',proc.returncode,flush=True)
print('STDOUT',(out/'frozen.stdout').read_text(encoding='utf8',errors='replace')[-4000:],flush=True)
print('STDERR',(out/'frozen.stderr').read_text(encoding='utf8',errors='replace')[-4000:],flush=True)
for path in (out/'frozen').rglob('*.json'):
    print('FROZEN RESULT',path.name,path.read_text(encoding='utf8')[:5000],flush=True)
