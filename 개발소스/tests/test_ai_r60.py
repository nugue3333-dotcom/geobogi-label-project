"""RC1 installer, customer separation, and portable migration. Never print or use a live API."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
from zipfile import ZipFile

from PIL import Image
import pytest

from barcode_label_automation import portable_project as project
from scripts import customer_setup as installer
from scripts.stage_customer import stage, customer_module

SOURCE = Path(__file__).resolve().parents[1]


def kit(root):
    root.mkdir()
    for name in installer.FOLDERS:
        (root/name).mkdir()
        (root/name/"sample").write_text(name, encoding="utf8")
    (root/installer.EXE).write_bytes(b"test file")
    (root/installer.INDEX).write_text(json.dumps(installer.inventory(root, source=True)), encoding="utf8")
    return root


def test_install_repeat_remove_keeps_documents(tmp_path):
    src = kit(tmp_path/"압축 풀기")
    target = tmp_path/"프로그램"/"RC1"
    data = tmp_path/"도안.cllabel"
    data.write_bytes(b"original")
    assert installer.install(src, target)
    assert not installer.install(src, target)
    installer.remove(src, target)
    assert data.read_bytes() == b"original" and not target.exists()


@pytest.mark.parametrize("change", ["modified", "extra", "missing", "extra_dir"])
def test_never_overwrite_or_delete_changed_install(tmp_path, change):
    source = kit(tmp_path/"source")
    dest = tmp_path/"설치"
    installer.install(source, dest)
    managed = dest/"app/sample"
    if change == "modified":
        managed.write_bytes(b"changed")
    if change == "missing":
        managed.unlink()
    if change == "extra":
        (dest/"assets/도안.cllabel").write_bytes(b"mine")
    if change == "extra_dir":
        (dest/"runtime/empty").mkdir()
    before = {p:p.read_bytes() for p in dest.rglob("*") if p.is_file()}
    for action in (installer.install, installer.remove):
        with pytest.raises((OSError, ValueError)):
            action(source, dest)
        assert {p:p.read_bytes() for p in dest.rglob("*") if p.is_file()} == before


def test_reject_bad_source_and_incomplete_stage(tmp_path, monkeypatch):
    src = kit(tmp_path/"kit")
    dest = tmp_path/"program"
    (src/"app/sample").write_bytes(b"bad")
    with pytest.raises(ValueError):
        installer.install(src, dest)
    (src/"app/sample").write_bytes(b"app")
    def interrupted(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(shutil, "copytree", interrupted)
    with pytest.raises(OSError):
        installer.install(src, dest)
    assert not dest.exists() and list(tmp_path.iterdir()) == [src]


def test_separation_and_offline_fallback(tmp_path):
    out = tmp_path/"app"
    stage(SOURCE, out)
    assert not (out/"scripts").exists()
    package = out/"barcode_label_automation"
    assert not any((package/(n+".py")).exists() for n in ("ai_connection","ai_bench","ai_field","ai_device","ai_migration"))
    host = (package/"label_designer_app.py").read_text(encoding="utf-8")
    assert "현재 도안 백업" in host and "백업에서 새 도안 복원" in host
    assert "시험본 사용 안내" in host and "매뉴얼을 찾을 수 없음" not in host
    assert "self.hri_demo" not in host and "self.pairing_demo" not in host
    with pytest.raises(ValueError):
        customer_module("ai_import", "unexpected")
    script = """
from PIL import Image
import os,sys
sys.path.insert(0, os.getcwd())
from barcode_label_automation import ai_import, ai_gemini, ai_relay, label_designer_app, ai_ui
assert label_designer_app.LabelDesignerApp._relay_mode
assert not hasattr(ai_gemini,'call_gemini')
def block(event, args):
    if event.startswith('socket.') or event=='urllib.Request':
        raise AssertionError(event)
sys.addaudithook(block)
im=Image.new('RGB',(150,150),'white')
for conn in (None, object()):
    result=ai_import.analyze(im,dict(width_mm=100,height_mm=100),allow_cloud=True,
        local_ocr=lambda *_:[dict(id="t1",type="text",text="001234",x=2,y=2,width=10,height=3)],connection=conn)
    assert result.source=='로컬 OCR'
from io import BytesIO
from types import SimpleNamespace
import json
import secrets
calls = []
class Reply(BytesIO):
    status = 200
def reply(req, timeout):
    headers = {k.lower():v for k,v in req.header_items()}
    assert headers['x-image-consent']=='yes' and 'x-goog-api-key' not in headers
    calls.append(req.full_url)
    if len(calls)>1:
        raise TimeoutError()
    return Reply(json.dumps(dict(version=1,label=dict(width_mm=100,height_mm=100),
        elements=[dict(type='text',text='L001',x=3,y=4,width=21,height=5,role='model',part='value',confidence=.98)])).encode())
ai_relay.request.build_opener=lambda *_: SimpleNamespace(open=reply)
client=ai_relay.Relay('https://lab.example','clt_'+secrets.token_urlsafe(32))
def run(approved):
    return ai_import.analyze(im,dict(width_mm=100,height_mm=100),allow_cloud=approved,connection=client,
            local_ocr=lambda *_:[dict(id='t1',type='text',text='001234',x=2,y=2,width=10,height=3)])
assert run(False).source=='로컬 OCR' and not calls
answer=run(True)
assert answer.source=='Gemini' and answer.elements[0]['review_confirmed'] is False
assert run(True).source=='로컬 OCR' and calls==['https://lab.example/v1/label']*2
"""
    subprocess.run([sys.executable,"-B","-X","utf8","-c",script], cwd=out, check=True,
                   env=dict(os.environ, GEMINI_API_KEY="must-be-ignored"), timeout=60)


@pytest.mark.parametrize("extension", [".clproject",".gbproject"])
def test_migrate_new_and_legacy(tmp_path, extension):
    original = tmp_path/"원본.png"
    Image.new("RGB",(60,60),"white").save(original)
    doc = {"version":1,"label":{"width_mm":100,"height_mm":100},
           "elements":[dict(type="text", text="001234", group_id="s1", review_confirmed=False,
                            review_image_path=original.name), dict(type="barcode", group_id="s1", text="001234")],
           "data_source":{"path":"never-copy.xlsx"}}
    backup = tmp_path/("도안"+extension)
    project.export_portable_project(doc,tmp_path,backup)
    with ZipFile(backup) as z:
        entries = {key:z.read(key) for key in z.namelist()}
    assert b"never-copy" not in entries["label.gblabel"]
    dest = tmp_path/"복원"
    ledger = dest/"out/value_jobs/ledger.json"
    ledger.parent.mkdir(parents=True)
    ledger.write_bytes(b"unchanged")
    first,_ = project.import_portable_project(backup, dest)
    table = json.loads(first.read_bytes())
    e, b = table["elements"]
    assert table["label"]==doc["label"] and e["review_confirmed"] is False
    assert e["group_id"]==b["group_id"]=="s1" and e["text"]==b["text"]=="001234"
    assert (dest/e["review_image_path"]).read_bytes()==original.read_bytes()
    old = json.loads(entries["project.json"])
    old.pop("label_sha256")
    legacy = tmp_path/("구버전"+extension)
    with ZipFile(legacy,"w") as z:
        for key,raw in entries.items():
            z.writestr(key, json.dumps(old) if key=="project.json" else raw)
    second,_ = project.import_portable_project(legacy, dest)
    assert first != second and first.is_file() and ledger.read_bytes()==b"unchanged"
    with ZipFile(backup,"w") as z:
        for key,raw in entries.items():
            z.writestr(key,raw.replace(b"001234",b"001235") if key=="label.gblabel" else raw)
    with pytest.raises(ValueError, match="손상"):
        project.import_portable_project(backup, dest)
    assert len(list(first.parent.parent.iterdir()))==2


@pytest.mark.skipif(sys.platform != "win32", reason="Windows x64 Tk and native launchers")
@pytest.mark.parametrize("operator", [False, True])
def test_native_launch_install_remove(tmp_path, monkeypatch, operator):
    # Use the runner's Python 3.12 and Tcl in place of the private offline redistributable.
    monkeypatch.syspath_prepend(str(SOURCE/"scripts"))
    from build_customer import launchers
    source = tmp_path/"source"
    source.mkdir()
    if operator:
        from build_operator import INDEX, stage_operator
        monkeypatch.setattr(installer, "INDEX", INDEX)
        stage_operator(SOURCE, source/"app")
    else:
        stage(SOURCE, source/"app")
    for name in ("tools","licenses","assets"):
        (source/name).mkdir()
        (source/name/"fixture.txt").write_bytes(b"CI")
    runtime = source/"runtime"
    runtime.mkdir()
    prefix = Path(sys.base_prefix)
    for name in ("python312.dll","python3.dll"):
        shutil.copyfile(prefix/name, runtime/name)
    for dll in prefix.glob("vcruntime*.dll"):
        shutil.copyfile(dll, runtime/dll.name)
    # Like the redistributable ZIP, materialize only paths containing a payload file.
    for file in (prefix/"tcl").rglob("*"):
        if file.is_file() and file.suffix.lower() != ".lib":
            dest = runtime/file.relative_to(prefix)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file,dest)
    paths = ["../app",str(prefix/"Lib"),str(prefix/"DLLs"),str(prefix/"Lib/site-packages"),"import site"]
    (runtime/"python312._pth").write_text("\n".join(paths)+"\n",encoding="utf-8")
    launchers(source, operator=operator)
    (source/installer.INDEX).write_text(json.dumps(installer.inventory(source,source=True)),encoding="utf8")
    dest = tmp_path/"한글 설치"/"RC1"
    assert installer.install(source, dest)
    for exe in (source/"Setup.exe", dest/installer.EXE):
        subprocess.run([str(exe),"--self-test"],check=True,timeout=60)
        assert subprocess.run([str(exe),"--gemini"],timeout=15).returncode==2
    installer.remove(source, dest)
    assert not dest.exists()
