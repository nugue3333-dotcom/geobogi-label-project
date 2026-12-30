"""Per-user side-by-side setup for the v1.00 release."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import messagebox
import zipfile


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def install(source, target, progress):
    if target.exists():
        raise FileExistsError("기존 폴더가 있어 설치를 중단했습니다. " + str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as staging:
        dest=Path(staging)/"app"
        dest.mkdir()
        index=json.loads((source/"setup_index.json").read_text("utf-8"))
        for asset in index:
            path=source/asset["name"]
            if not path.is_file():
                path=Path(sys.executable).parent/asset["name"]
            if not path.is_file():
                raise FileNotFoundError(asset["name"]+" 파일을 설치 파일 옆에 두세요.")
            if sha(path)!=asset["sha256"]:
                raise ValueError("설치 자료 검증 실패 · "+asset["name"])
            with zipfile.ZipFile(path) as z:
                for item in z.infolist():
                    if item.is_dir():
                        continue
                    name=item.filename.removeprefix(asset['prefix'])
                    f=dest/name
                    if not f.resolve().is_relative_to(dest.resolve()) or f.exists():
                        raise ValueError(name)
                    f.parent.mkdir(exist_ok=True,parents=True)
                    progress(name)
                    with z.open(item) as src,f.open("xb") as out:
                        shutil.copyfileobj(src,out,1024*1024)
        info=json.loads((dest/"release_manifest.json").read_text("utf-8-sig"))
        for record in info['files']:
            progress(record["path"])
            if sha(dest/record["path"])!=record["sha256"]:
                raise ValueError("파일 검증 실패 · "+record["path"])
        if target.exists():
            raise FileExistsError(target)
        dest.rename(target)


def main():
    root=tk.Tk()
    root.withdraw()
    title="채움LAB v1.00 · Windows x64 설치"
    path=Path(os.environ['LOCALAPPDATA'])/"Programs"/"ChaeumLAB"/"v1.00"
    if not messagebox.askokcancel(title,f"다음 폴더에 설치합니다. 기존 버전은 유지합니다.\n{path}\n\n사용 전에 한 장을 시험 출력하고 스캔하세요.\n도안 원본을 보관하고 인쇄 전 코드를 대조하세요."):
        return
    root.title(title)
    status=tk.Label(root,width=68,height=5,text="설치 파일을 확인합니다.")
    status.pack()
    root.protocol("WM_DELETE_WINDOW",lambda:None)
    root.deiconify()
    root.update()
    def progress(name):
        status.configure(text="설치 및 파일 확인 중\n"+name[-55:])
        root.update()
    try:
        install(Path(sys._MEIPASS),path,progress)
    except Exception as exc:
        messagebox.showerror(title,str(exc))
        sys.exit(1)
    root.withdraw()
    os.startfile(str(path))
    if messagebox.askyesno(title,"설치 완료. 라벨디자이너를 실행하시겠습니까?"):
        subprocess.Popen([str(path/"라벨디자이너.exe")],cwd=str(path),
                         env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1"))


if __name__=="__main__":
    main()
