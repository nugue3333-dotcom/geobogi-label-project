"""Test reinstallation after the clients that used the installed files close."""
import os
import subprocess
from pathlib import Path
from openpyxl import Workbook
from hashlib import sha256
import shutil
root=Path(os.environ['RUNNER_TEMP'])
target=root/'ClosedClients'
setup=root/'final'/'Setup.exe'
target.mkdir()
def install(stage):
    process=subprocess.run([setup,'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',f'/DIR={target}',f'/LOG={root/stage}.log'],cwd=target,timeout=100)
    print('CLOSED',stage,process.returncode,flush=True)
    assert not process.returncode
def run(cmd):
    p=subprocess.run(cmd,cwd=target,timeout=60,capture_output=True)
    print('CLOSED',Path(cmd[0]).name,p.returncode,flush=True)
    assert not p.returncode
install('before')
for name in ('라벨디자이너','프린터설정','라벨출력관리'):
    run([target/(name+'.exe'),'--ui-smoke-test'])
# Open the installed font only in a separate process that exits before Setup starts.
import sys
run([sys.executable,'-c',"from PIL import ImageFont,ImageDraw,Image; f=ImageFont.truetype('assets/fonts/NotoSansCJK-Regular.ttc',42); img=Image.new('RGB',(600,100),'white'); ImageDraw.Draw(img).text((10,10),'한국어 테스트 ABC',font=f,fill='black');img.save('audit.png')"])
run([target/'tools/ocr/tesseract.exe',target/'audit.png','stdout','--tessdata-dir',target/'tools/ocr/tessdata','-l','kor+eng','--psm','7'])
cfg=target/'config.ini'
cfg.write_bytes(cfg.read_bytes()+b'\n; audit saved printer setting\n')
data=target/'barcode_db.xlsx'
w=Workbook();w.active.append(['barcode','item_name']);w.active.append(['00120','QA']);w.save(data)
label=target/'templates'/'customer.cllabel'
shutil.copyfile(target/'templates'/'sample_direct_open.cllabel',label)
files=[cfg,data,label]
before=[sha256(f.read_bytes()).hexdigest() for f in files]
install('after')
matching=[sha256(f.read_bytes()).hexdigest()==digest for f,digest in zip(files,before)]
print('CLOSED preserved',matching,flush=True)
assert all(matching)
