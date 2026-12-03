from pathlib import Path
from hashlib import sha256
import os, subprocess, shutil
from openpyxl import Workbook
tmp=Path(os.environ['RUNNER_TEMP'])
app=Path(os.environ['ProgramFiles'])/'ChaeumLAB'/'QA Next'
data=Path(os.environ['LOCALAPPDATA'])/'ChaeumLAB'/'LabelPrintNext'
def run(label,cmd, *, expect_success=True):
    p=subprocess.run(cmd,capture_output=True,timeout=120)
    print('MIGRATE',label,p.returncode,flush=True)
    if expect_success:
        assert p.returncode==0,(label,p.stdout[-450:],p.stderr[-250:])
    elif p.returncode:
        print('MIGRATE message',p.stderr[-260:],flush=True)
def install(version):
    run(version,[tmp/version/'Setup.exe','/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',f'/DIR={app}'])
def hashes(paths):
    return [sha256(p.read_bytes()).hexdigest() for p in paths]
install('prior')
run('seed', [app/'프린터설정.exe','--smoke-test'])
assert (data/'config.ini').is_file(), data
cfg=data/'config.ini'
cfg.write_bytes(cfg.read_bytes()+b'\n; QA saved printer profile\n')
db=data/'barcode_db.xlsx'
w=Workbook()
w.active.append(['barcode','item_code','item_name','판매가'])
w.active.append(['00120','QA001','테스트',900])
w.save(db)
label=data/'templates'/'qa-user.cllabel'
shutil.copyfile(app/'templates'/'sample_direct_open.cllabel',label)
files=[cfg,db,label]
expected=hashes(files)
install('final')
run('open upgraded designer',[app/'라벨디자이너.exe','--ui-smoke-test'])
print('MIGRATE upgraded SHA256 equality', [x==y for x,y in zip(expected,hashes(files))],flush=True)
assert hashes(files)==expected
run('backup',[app/'라벨작업실행기.exe','Backup','--quiet'],expect_success=False)
archive=next((data/'out').glob('chaeumlab_customer_backup_*.zip'))
label.write_bytes(b'qa replacement')
run('restore',[app/'라벨작업실행기.exe','Restore','--quiet','--backup-zip',archive],expect_success=False)
print('MIGRATE restored SHA256 equality', [x==y for x,y in zip(expected,hashes(files))],flush=True)
assert hashes(files)==expected
