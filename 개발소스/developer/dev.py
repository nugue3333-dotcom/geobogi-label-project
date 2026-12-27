"""Offline helpers for the ChaeumLAB R5.9 development copy."""
from pathlib import Path
from collections import Counter
import sys
import os
import hashlib
import json
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PORTABLE = (ROOT / 'app/start_r5.py').is_file()
APP = ROOT / 'app' if PORTABLE else ROOT
BUNDLE = HERE / 'SHA256SUMS.txt'
OUT = ROOT / 'out'
sys.dont_write_bytecode = True
sys.path[:0] = [str(APP), str(HERE / 'test_deps')]
for env in ('GEMINI_API_KEY', 'GOOGLE_API_KEY', 'GEMINI_MODEL', 'PYTEST_ADDOPTS', 'PYTEST_PLUGINS'):
    os.environ.pop(env, None)
os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
os.environ['OMP_THREAD_LIMIT'] = '1'
os.environ['OPENBLAS_NUM_THREADS'] = '1'

def no_network(name, args):
    if name in {'socket.connect', 'socket.getaddrinfo', 'socket.sendto', 'urllib.Request'}:
        raise RuntimeError('Network disabled in offline development commands')
sys.addaudithook(no_network)

if os.name == 'nt':
    from start_r5 import configure
    configure()
os.chdir(APP)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def baseline():
    files = {}
    for line in BUNDLE.read_text(encoding='utf8').splitlines():
        h, name = line.split('  ', 1)
        p = (ROOT/name).resolve()
        require(p.is_relative_to(ROOT) and p == ROOT/name,'Unsafe file path')
        files[name] = h
    return files


def verify():
    manifest = baseline()
    changed = []
    for name, h in manifest.items():
        p = ROOT / name
        if not p.is_file() or sha(p) != h:
            changed.append(name)
    print(f'Original R5.9 files: {len(manifest)}, changed/missing: {len(changed)}')
    for name in changed:
        print('  ',name)
    print('This is a baseline comparison. Source edits are expected after starting development.')
    return 1 if changed else 0


def repro():
    """Compare two offline fixtures. Never accepts a user file or arbitrary API response."""
    from scripts.make_ai_demo import sample
    from barcode_label_automation import ai_connection, ai_vision, ai_bands, ai_import
    import copy
    image = ai_connection.test_sheet()
    gray = image.convert('L')
    hits = ai_bands.detect(gray)
    readings = [ai_vision._read(h.code, gray, 100, 100, h) for h in hits]
    readings.sort(key=lambda r: (r.box[1], r.box[0]))
    require(len(readings)==7, 'Synthetic fixture must yield seven local readings')
    _, raw = sample()
    wrong = copy.deepcopy(raw)
    for i, e in enumerate(e for e in wrong['elements'] if e.get('type')=='barcode'):
        e.update(x=2,y=10+12*i,width=11,height=5,text='000123',barcode_type='code128')
    summary = {'source':'synthetic only, not a saved Gemini reply','unit':'mm',
               'label':[100,100],'image_px':list(image.size),
               'local_boxes_xywh':[[round(x,3) for x in r.box] for r in readings],
               'cases':{}}
    cases={'aligned':raw,'disjoint':wrong}
    for unit,factor in [('normalized_1000',10),('px',16)]:
        fixture=copy.deepcopy(raw)
        fixture['coordinate_unit']=unit
        if unit=='px':
            fixture.update(image_width_px=image.width,image_height_px=image.height)
        for element in fixture['elements']:
            for axis in ('x','y','width','height'):
                element[axis]*=factor
        cases[unit]=fixture
    for name, fixture in cases.items():
        result = ai_import.analyze(image, {'width_mm':100,'height_mm':100},mock_response=fixture)
        symbols = [e for e in result.elements if e['type'] in ('barcode','qr')]
        statuses = Counter(e.get('ai_code_status','unclassified') for e in symbols)
        require(not any(e.get('review_confirmed') for e in symbols),'Review was auto-confirmed')
        totals={'ai':len(result.geometry['claims']),'local':len(readings),'paired':statuses['matched']+statuses['corrected'],
                'exact':statuses['matched'],'corrected':statuses['corrected'],
                'local_only':statuses['local_only'],'pending':sum(e.get('review_source')!='code_read' for e in symbols)}
        summary['cases'][name]={'counts':totals,'states':dict(statuses),'diagnostics':result.geometry}
        print(name, ' '.join('%s=%s' % item for item in totals.items()))
    OUT.mkdir(exist_ok=True)
    (OUT/'pairing.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf8')
    print('Synthetic geometry saved to out/pairing.json. No API call or printer I/O.')
    a=summary['cases']['aligned']['counts']
    b=summary['cases']['disjoint']['counts']
    require((a['ai'],a['paired'],a['exact'],a['corrected'])==(7,7,6,1),'Aligned control changed')
    require((b['ai'],b['paired'],b['pending'],b['local_only'])==(7,0,7,7),'Disjoint control changed')
    for key in ('normalized_1000','px'):
        require(summary['cases'][key]['counts']==a, 'Frame mismatch: '+key)
    return 0


def run_group(group):
    import pytest
    tests = {
        'ai': [str(Path('tests')/name) for name in ('test_ai_connection_r5.py', 'test_ai_hri.py', 'test_ai_integration.py', 'test_ai_layout.py', 'test_ai_r52.py', 'test_ai_r54.py', 'test_ai_r55.py', 'test_ai_r56.py', 'test_ai_r57.py', 'test_ai_r58.py', 'test_ai_bench.py', 'test_ai_r59.py', 'test_ai_r62.py', 'test_ai_render.py', 'test_ai_repeated.py', 'test_ai_synthetic.py', 'test_ai_vision.py',)],
        'designer':['tests/test_label_designer_app.py','-k',
            'ocr or recognition or normalize_template or async_ocr or design_template_import or design_template_coordinates or output_issues or multi_selection_group or design_template_analysis or design_template_barcode_label'],
        'manager':['tests/test_label_manager_app.py','-k',
            'quantity or dynamic or duplicate or selected or queue or readiness'],
        'desktop':['tests/test_ai_r57.py','tests/test_ai_r58.py','tests/test_ai_bench.py','tests/test_ai_r59.py','tests/test_ai_r62.py'],
        'focus':['tests/test_ai_r62.py','tests/test_ai_r59.py','tests/test_ai_bench.py','tests/test_ai_r58.py','tests/test_ai_r57.py','tests/test_ai_r56.py','tests/test_ai_r55.py','tests/test_ai_r54.py','tests/test_ai_hri.py','tests/test_ai_r52.py','tests/test_ai_connection_r5.py','tests/test_ai_vision.py','tests/test_ai_repeated.py']
    }
    require(tests[group], 'No tests found')
    return pytest.main(['-q','-p','no:cacheprovider','--tb=short','--disable-warnings',*tests[group]])


def all_tests():
    flags = ['-I'] if os.name=='nt' else []
    for group in ('ai','designer','manager'):
        print('Checking',group,flush=True)
        result=subprocess.run([sys.executable,*flags,'-B','-X','utf8',str(HERE/'dev.py'),group],cwd=ROOT)
        if result.returncode:
            return result.returncode
    return 0


def package():
    """Repack the existing internal Windows build without changing its launcher."""
    from zipfile import ZipFile, ZIP_DEFLATED
    from datetime import datetime
    import re
    files = baseline()
    for p in (APP/'barcode_label_automation').rglob('*.py'):
        files.setdefault(p.relative_to(ROOT).as_posix(),None)
    for p in (APP/'tests').glob('test_ai*.py'):
        files.setdefault(p.relative_to(ROOT).as_posix(),None)
    listing={}
    for name, old in sorted(files.items()):
        path=ROOT/name
        require(path.is_file() and path.resolve()==path,'Missing or linked file: '+name)
        new=sha(path)
        if old!=new:
            require(name.startswith('app/') and name.endswith('.py'),'Only app Python edits are packaged: '+name)
            data=path.read_bytes()
            require(not re.search(rb'(?:AIza[\w-]{35}|AQ\.[\w.-]{35,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)',data),'Possible credential in '+name)
            compile(data,name,'exec')
        listing[name]=new
    OUT.mkdir(exist_ok=True)
    path=OUT/('ChaeumLAB_R59_dev_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.zip')
    root='ChaeumLAB_R59_dev/'
    with ZipFile(path,'x',compression=ZIP_DEFLATED,compresslevel=5) as z:
        for name in listing:
            z.write(ROOT/name,root+name)
        z.writestr(root+'developer/SHA256SUMS.txt',''.join(h+'  '+name+'\n' for name,h in listing.items()))
    with ZipFile(path) as z:
        require(z.testzip() is None,'ZIP check failed')
        for name,h in listing.items():
            require(hashlib.sha256(z.read(root+name)).hexdigest()==h,'Content changed during packaging')
    print('Internal test package:',path.name,sha(path))
    return 0


def main():
    action=sys.argv[1] if len(sys.argv)==2 else 'help'
    if action=="desktop":
        if os.name != "nt":
            print("Run desktop verification on 64-bit Windows.")
            return 2
        return run_group("desktop")
    if action in ("field", "device", "migration"):
        import tkinter as tk
        from tkinter import filedialog
        from scripts.check_ai_samples import check_device, check_field, check_migration
        titles = {
            "field": "원본·재촬영 각 30장과 counts.txt가 있는 폴더 선택",
            "device": "원본·재촬영 30쌍 및 device_profile.json이 있는 폴더 선택",
            "migration": "이전 도안 슬롯(slots/)과 migration_plan.json이 있는 폴더 선택",
        }
        window=tk.Tk()
        window.withdraw()
        try:
            selected=filedialog.askdirectory(parent=window,title=titles[action],mustexist=True)
        finally:
            window.destroy()
        if not selected:
            return 2
        if action=="migration":
            return check_migration(Path(selected))
        return check_device(Path(selected)) if action=="device" else check_field(Path(selected))
    if action in ('ai','manager','designer','focus'):
        return run_group(action)
    if action in ('verify','pack') and not PORTABLE:
        print('This command needs the complete R5.9 portable test bundle.')
        return 2
    if action=='verify':return verify()
    if action=='repro':return repro()
    if action=='test':return all_tests()
    if action=='pack':
        code = all_tests()
        return code or package()
    print('DEV.cmd verify | repro | focus | desktop | field | device | migration | test | pack')
    return 0 if action=='help' else 2

if __name__=='__main__':
    raise SystemExit(main())
