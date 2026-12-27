"""Build operator kits; never copy arbitrary configuration, samples, client databases, or secrets."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile, ZIP_DEFLATED
import sys

SRC = Path(__file__).resolve().parents[1]
FILES = ("scripts/relay_service.py","scripts/relay_cost.py","scripts/relay_credits.py","scripts/relay_admin.py",
         "barcode_label_automation/__init__.py","barcode_label_automation/ai_geometry.py",
         "barcode_label_automation/ai_gemini.py","barcode_label_automation/ai_relay.py",
         "demo/assets/images/r4_demo.png")


def package(destination, pilot=None):
    kit = "ChaeumLAB_R65_Operator_Win64" if pilot else "ChaeumLAB_R65_Relay_Server"
    payload = {file:(SRC/file).read_bytes() for file in FILES}
    if sha256(payload[FILES[-1]]).hexdigest()!="ba0229996e682ba589fc1f3308743bbfdd706494807dd224d7388fafce185cd2":
        raise ValueError("sample mismatch")
    payload["scripts/__init__.py"] = b""
    files = {name:(SRC.parent/name).read_bytes() for name in ("R61.md","R63.md","R64.md","R65.md")}
    if pilot:
        files.update({"app/"+n:data for n,data in payload.items()})
        expected=(pilot/"developer/SHA256SUMS.txt").read_text(encoding="utf8")
        for row in expected.splitlines():
            digest, name=row.split("  ",1)
            path=Path(name)
            if not name.startswith("runtime/") or ".." in path.parts or path.is_absolute():
                continue
            if name.startswith("runtime/Lib/site-packages/") and not name.startswith(
                    ("runtime/Lib/site-packages/PIL/","runtime/Lib/site-packages/pillow-")):
                continue
            data=(pilot/path).read_bytes()
            if sha256(data).hexdigest()!=digest:
                raise ValueError("runtime mismatch")
            files[name]=data
        files["runtime/python312._pth"]=b".\nDLLs\nLib\nLib/site-packages\n../app\n"
        for command, action in (("API_Test", "interactive"), ("Model_Check", "model-check"),
                                ("HTTPS_Check", "https-check")):
            files[f"R65_{command}.cmd"]=(
                '@echo off\r\nsetlocal\r\nchcp 65001 >nul\r\npushd "%~dp0" || exit /b 2\r\n'
                f'"%~dp0runtime\\python.exe" -I -B -X utf8 -m scripts.relay_admin {action}\r\n'
                'set "rc=%errorlevel%"\r\npopd\r\npause\r\nexit /b %rc%\r\n').encode("ascii")
    else:
        files.update(payload)
        files["scripts/relay_pilot.py"]=(SRC/"scripts/relay_pilot.py").read_bytes()
        files["requirements.txt"]=b"Pillow>=12.0.0\ngunicorn==27.0.1\n"
    files["SHA256SUMS.txt"]="".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name,data in sorted(files.items())).encode()
    dest=destination/(kit+".zip")
    with ZipFile(dest,"x",ZIP_DEFLATED) as z:
        for name, data in sorted(files.items()):
            z.writestr(kit+"/"+name,data)
    with ZipFile(dest) as z:
        if len(z.namelist())!=len(files) or any(z.read(kit+"/"+n)!=data for n,data in files.items()):
            raise ValueError("kit verification failed")
    return dest


if __name__=="__main__":
    out=Path(sys.argv[1])
    out.mkdir(exist_ok=True,parents=True)
    print(package(out))
    if len(sys.argv)>2:
        print(package(out,Path(sys.argv[2])))
