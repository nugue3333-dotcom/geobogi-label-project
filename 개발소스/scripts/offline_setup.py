"""ChaeumLAB v1.00 Windows x64 standalone installer.
Only embedded data is used. Reset nothing in the parent directory.
"""
import hashlib
import json
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import messagebox
import zlib


INDEX_SHA = "@@INDEX_SHA@@"
BLOCK = 1024 * 1024


def take(reader, file, length):
    while length > 0:
        block = reader.read(min(length, BLOCK))
        if not block:
            raise ValueError("설치 파일 일부가 누락되었습니다.")
        file.write(block)
        length -= len(block)


def install(source, target, progress):
    if target.exists():
        raise FileExistsError("기존 설치 폴더가 있어 중단했습니다. 기존 파일은 유지됩니다.\n" + str(target))
    raw = (source / "setup_index.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != INDEX_SHA:
        raise ValueError("설치 파일 목록이 손상되었습니다. 통합 설치 파일을 다시 받으세요.")
    index = json.loads(raw)
    files = index["files"]
    target.parent.mkdir(parents=True, exist_ok=True)
    required = sum(row[0] for row in files.values())
    if shutil.disk_usage(target.parent).free < required + 64 * BLOCK:
        raise OSError("설치 드라이브에 여유 공간이 부족합니다. 4 GB 이상 확보 후 다시 설치하세요.")
    with tempfile.TemporaryDirectory(dir=target.parent) as staging:
        dest = Path(staging) / "app"
        dest.mkdir()
        seen = set()

        def output(name):
            path = dest / name
            if not path.resolve().is_relative_to(dest.resolve()) or name in seen:
                raise ValueError("설치 경로 오류")
            path.parent.mkdir(exist_ok=True, parents=True)
            seen.add(name)
            progress(f"{len(seen)} / {len(files)}   {name}")
            return path.open("xb")

        with (source / "program.bin").open("rb") as data:
            for name, parts in index["apps"].items():
                with output(name) as f:
                    for start, size in parts:
                        data.seek(start)
                        take(data, f, size)
            start, size = index["font"]
            data.seek(start)
            with output("assets/fonts/NotoSansCJKkr-Regular.otf") as f:
                f.write(zlib.decompress(data.read(size)))
        for name, group in (("other.xz", "others"), ("ocr.xz", "ocr")):
            with lzma.open(source / name, "rb") as stream:
                for entry in index[group]:
                    with output(entry) as f:
                        take(stream, f, files[entry][0])
                if stream.read(1):
                    raise ValueError("설치 데이터 길이 오류")
        if seen != set(files):
            raise ValueError("필수 파일이 누락되었습니다.")
        for n, (name, (size, digest)) in enumerate(files.items(), 1):
            progress(f"설치 검증 {n} / {len(files)}   {name}")
            path = dest / name
            with path.open("rb") as f:
                if path.stat().st_size != size or hashlib.file_digest(f, "sha256").hexdigest() != digest:
                    raise ValueError("파일 검증 실패 · " + name + "\n통합 설치 파일을 다시 받으세요.")
        if target.exists():
            raise FileExistsError(target)
        dest.rename(target)


def main():
    root = tk.Tk()
    root.withdraw()
    title = "채움LAB v1.00 · Windows x64 통합 설치"
    path = Path(os.environ['LOCALAPPDATA']) / "Programs" / "ChaeumLAB" / "v1.00"
    if not messagebox.askokcancel(title, "프로그램과 OCR 자료를 함께 설치합니다.\n"
                                  f"{path}\n\n기존 버전과 작업 자료는 유지됩니다."):
        return
    root.title(title)
    status = tk.Label(root, width=68, height=5, text="설치 파일을 확인합니다.")
    status.pack()
    root.protocol("WM_DELETE_WINDOW", lambda: None)
    root.deiconify()
    root.update()

    def progress(name):
        status.configure(text="프로그램 및 언어 자료 설치 중\n" + name[-58:])
        root.update()

    try:
        install(Path(sys._MEIPASS), path, progress)
    except (lzma.LZMAError, EOFError, zlib.error):
        messagebox.showerror(title, "내장 자료가 손상되었습니다. 통합 설치 파일을 다시 받으세요.")
        sys.exit(1)
    except Exception as exc:
        messagebox.showerror(title, str(exc))
        sys.exit(1)
    root.withdraw()
    os.startfile(str(path))
    if messagebox.askyesno(title, "설치 완료. 라벨디자이너를 실행하시겠습니까?"):
        subprocess.Popen([str(path / "라벨디자이너.exe")], cwd=str(path),
                         env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))


if __name__ == "__main__":
    main()
