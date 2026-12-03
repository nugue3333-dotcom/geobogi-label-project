"""Offline probes on the exact installer distributed for this version."""
import os
import re
import shutil
from pathlib import Path
import subprocess
import sys
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont

tmp = Path(os.environ['RUNNER_TEMP'])
app = tmp / 'Chaeum Audit'
app.mkdir(exist_ok=True)
out = tmp / 'qa'
out.mkdir(exist_ok=True)
failures = []
def check(label, passed, detail=''):
    print('INSTALL', label, 'PASS' if passed else 'FAIL', str(detail)[:750], flush=True)
    if not passed:
        failures.append(label)

def command(label, cmd, cwd=app, timeout=55):
    try:
        p = subprocess.run(list(map(str,cmd)), cwd=cwd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        check(label,False,'timeout')
        return ''
    text = (p.stdout+p.stderr).decode('utf-8',errors='replace')
    check(label,p.returncode == 0, f'exit={p.returncode} '+text[-375:])
    return text

setup = ['Setup.exe','/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',f'/DIR={app}']
command('clean install', [tmp/'final'/'Setup.exe', *setup[1:]],timeout=120)
check('six application executables', len([p for p in app.glob('*.exe') if not p.name.startswith('unins')])==6)
for item in ('config.ini','templates/default_label.json','barcode_db.xlsx','print_queue.xlsx','labels.xlsx','release_manifest.json','docs/고객용_매뉴얼/채움랩_라벨디자이너_고객용_매뉴얼.pdf','한눈에_사용안내.pdf'):
    check('installed '+item,(app/item).is_file())
for exe in ('라벨디자이너','라벨출력관리','프린터설정'):
    command(exe+' UI', [app/(exe+'.exe'),'--ui-smoke-test'])
command('clean engine dry run', [app/'라벨출력엔진.exe','--config',app/'config.ini','--dry-run'])
command('clean job runner dry run', [app/'라벨작업실행기.exe','DryRun','--quiet','--install-dir',app])
command('customer preflight', [app/'고객환경점검.exe','--base-dir',app,'--no-support-package','--report-path',out/'preflight.txt'])
for exe in ('라벨디자이너','라벨출력관리'):
    command(exe+' workflow', [app/(exe+'.exe'),'--workflow-smoke-test',out/exe],timeout=80)
for f in out.rglob('*.json'):
    print('WORKFLOW',f.name,f.read_text(encoding='utf-8')[-1200:],flush=True)
book=Workbook()
book.active.append(['item_code','item_name','barcode','lot_no','qty','print_qty'])
book.active.append(['QA001','Test','001234567890','LOT',1,1])
db=out/'qa.xlsx'
book.save(db)
command('engine dry run with workbook', [app/'라벨출력엔진.exe','--config',app/'config.ini','--excel',db,'--dry-run'])
font=ImageFont.truetype(str(app/'assets/fonts/NotoSansCJK-Regular.ttc'),42)
engine=app/'tools/ocr/tesseract.exe'
for lang,content in [('kor+eng','한국어 제품명 ABC'),('eng','LABEL PRINT'),('rus+eng','Русский текст ABC'),('jpn','日本語 商品'),('chi_sim','简体中文'),('chi_tra','繁體中文')]:
    img=Image.new('RGB',(520,100),'white')
    ImageDraw.Draw(img).text((20,10),content,font=font,fill='black')
    sample=out/(lang+'.png')
    img.save(sample)
    p=subprocess.run([engine,sample,'stdout','--tessdata-dir',engine.parent/'tessdata','-l',lang,'--psm','7'],capture_output=True,timeout=25)
    actual=p.stdout.decode('utf-8').strip()
    check('OCR '+lang, p.returncode==0 and (lang=='rus+eng' or ''.join(actual.split())==''.join(content.split())),repr(content)+' => '+repr(actual))
cfg=app/'config.ini'
cfg.write_bytes(cfg.read_bytes()+b'\n; QA-user-setting=true\n')
old=cfg.read_bytes()
log=out/'reinstall.log'
del font
command('reinstall', [tmp/'final'/'Setup.exe', *setup[1:],f'/LOG={log}'],timeout=120)
if log.exists():
    data=log.read_bytes()
    message=data.decode('utf-16' if data.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig',errors='replace')
    print('REINSTALL DETAIL',message[-3000:],flush=True)

check('preserve config on reinstall',cfg.read_bytes()==old)
if (out/'preflight.txt').exists():
    for l in (out/'preflight.txt').read_text(encoding='utf-8-sig',errors='replace').splitlines():
        if 'FAIL' in l or '실패' in l or '누락' in l: print('PREFLIGHT',l[:340])
print('INSTALL-END',len(failures))
sys.exit(bool(failures))
