"""R6.4 RC1 designer and per-user installer. No system registration or automatic printing."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXE = "ChaeumLAB_Designer.exe"
INDEX = "R64_files.json"
FOLDERS = ("app", "assets", "runtime", "licenses", "tools")
DLLS = []


def configure():
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_MODEL"):
        os.environ.pop(key, None)
    runtime = ROOT/"runtime"
    site = runtime/"Lib/site-packages"
    os.environ.update(TCL_LIBRARY=str(runtime/"tcl/tcl8.6"), TK_LIBRARY=str(runtime/"tcl/tk8.6"),
                      GEBOGI_TESSERACT_EXE=str(ROOT/"tools/ocr/tesseract.exe"),
                      OMP_THREAD_LIMIT="1", OPENBLAS_NUM_THREADS="1")
    sys.frozen = True
    sys._MEIPASS = str(ROOT)
    for folder in (runtime, runtime/"DLLs", site/"pywin32_system32", site/"numpy.libs", site/"zxing_cpp.libs"):
        if folder.is_dir():
            DLLS.append(os.add_dll_directory(str(folder)))
    sys.path.insert(0, str(ROOT/"app"))


def inventory(folder, *, source=False):
    files = {}
    def visit(path):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("연결된 폴더나 파일은 설치할 수 없습니다.")
        if path.is_dir():
            children = list(path.iterdir())
            if not children:
                raise ValueError("빈 폴더가 추가되었습니다.")
            for child in children:
                visit(child)
        elif path.is_file():
            with path.open("rb") as stream:
                files[path.relative_to(folder).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            raise ValueError("설치 파일을 찾지 못했습니다.")
    if not source and {p.name for p in folder.iterdir()} != {*FOLDERS, EXE, INDEX}:
        raise ValueError("설치 폴더에 추가 파일이 있거나 구성 요소가 빠졌습니다.")
    for name in (*FOLDERS, EXE):
        visit(folder/name)
    return files


def verify(folder, expected, *, source=False):
    if (folder.is_symlink() or (hasattr(folder, "is_junction") and folder.is_junction())
            or (folder/INDEX).is_symlink() or (folder/INDEX).read_bytes() != expected
            or inventory(folder, source=source) != json.loads(expected)):
        raise ValueError("파일이 변경되었습니다. 원본 압축 파일과 별도 저장한 도안을 확인하세요.")


def install(source, target):
    expected = (source/INDEX).read_bytes()
    verify(source, expected, source=True)
    if os.path.lexists(target):
        verify(target, expected)
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="R64_", dir=target.parent) as work:
        stage = Path(work)/"stage"
        stage.mkdir()
        for name in FOLDERS:
            shutil.copytree(source/name, stage/name, symlinks=True)
        for name in (EXE, INDEX):
            shutil.copyfile(source/name, stage/name)
        verify(stage, expected)
        if os.path.lexists(target):
            raise FileExistsError(target)
        stage.rename(target)
    return True


def remove(source, target):
    expected = (source/INDEX).read_bytes()
    verify(source, expected, source=True)
    verify(target, expected)
    # Refuse a locked running program before removing any component on Windows.
    if os.name == "nt":
        from ctypes import wintypes
        create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
        create.restype = wintypes.HANDLE
        create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        # Request DELETE access with no sharing. Never modify or truncate the executable.
        handle = create(str(target/EXE), 0x10000, 0, None, 3, 0, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))
    # Do not recursively delete new files that appeared after verification.
    for name in json.loads(expected):
        (target/name).unlink()
    (target/INDEX).unlink()
    for path in sorted(target.rglob("*"), reverse=True):
        if path.is_dir():
            path.rmdir()
    target.rmdir()


def shortcut(target, deleting=False):
    script = r"""
$ErrorActionPreference='Stop'
$file=Join-Path ([Environment]::GetFolderPath('Programs')) 'ChaeumLAB R6.4 RC1.lnk'
$link=(New-Object -ComObject WScript.Shell).CreateShortcut($file)
if ((Test-Path -LiteralPath $file) -and $link.TargetPath -ne $env:CL_TARGET) { exit 1 }
if ($env:CL_ACTION -eq 'remove') {
    if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
} else {
    $link.TargetPath=$env:CL_TARGET
    $link.WorkingDirectory=Split-Path $env:CL_TARGET
    $link.Arguments=''
    $link.Save()
}
"""
    shell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                                env=dict(os.environ, CL_TARGET=str(target/EXE),
                                         CL_ACTION="remove" if deleting else "add"),
                                timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def setup(local):
    import tkinter as tk
    from tkinter import messagebox
    target = local/"Programs/ChaeumLAB/Designer-R64-RC1"
    window = tk.Tk()
    window.withdraw()
    title = "채움LAB 라벨디자이너 R6.4 RC1"
    try:
        if os.path.lexists(target):
            answer = messagebox.askyesnocancel(title, "이미 설치되어 있습니다.\n\n예   실행 파일 확인 후 열기\n아니요   설치본 제거\n취소   종료", parent=window)
            if answer is None:
                return
            if not answer:
                if messagebox.askokcancel(title, "디자이너를 종료한 뒤 제거하세요. 저장한 사용자 도안은 유지됩니다.\n"+str(target), parent=window):
                    remove(ROOT, target)
                    ok = shortcut(target, True)
                    messagebox.showinfo(title, "프로그램 제거 완료" + ("" if ok else " · 시작 메뉴 바로가기를 확인하세요."), parent=window)
                return
        elif not messagebox.askokcancel(title, "현재 Windows 계정에 시험본을 설치합니다.\n"+str(target)+
                                       "\n\n기본 인식은 로컬 OCR입니다. 이전 버전과 별도로 설치됩니다.\n설치 파일 확인과 복사에 잠시 시간이 걸립니다.", parent=window):
            return
        install(ROOT, target)
        ok = shortcut(target)
        note = "시작 메뉴에 바로가기를 만들었습니다." if ok else "바로가기를 만들지 못했습니다. 아래 경로에서 직접 실행할 수 있습니다."
        if messagebox.askyesno(title, note+"\n"+str(target/EXE)+"\n\n지금 디자이너를 열까요?", parent=window):
            subprocess.Popen([str(target/EXE)], cwd=target)
    finally:
        window.destroy()


def designer(local, smoke=False):
    from barcode_label_automation import label_designer_app as host
    from barcode_label_automation.font_assets import register_bundled_font
    from barcode_label_automation import ai_ui, ai_import, ai_relay, ai_outbox
    register_bundled_font(install_dir=ROOT)
    folder = local/"ChaeumLAB/Designer-R64-RC1"
    (folder/"templates").mkdir(parents=True, exist_ok=True)
    first = folder/"templates/라벨_100mm.cllabel"
    if not first.exists():
        with first.open("x", encoding="utf-8") as stream:
            json.dump(dict(version=1, label=dict(width_mm=100, height_mm=100), elements=[]), stream)
    app = host.LabelDesignerApp(folder, initial_template_path=first, print_on_open=False,
                                register_file_association=False)
    app.status_var.set("R6.4 RC1   |   파일 → AI 사진 도안 변환   |   기본 인식은 로컬 OCR입니다.")
    if smoke:
        app.update_idletasks()
        app.destroy()
    else:
        app.mainloop()


if __name__ == "__main__":
    try:
        configure()
        local = Path(os.environ["LOCALAPPDATA"])
        if not local.is_absolute():
            raise ValueError("사용자 폴더 확인 필요")
        if "--self-test" in sys.argv:
            with tempfile.TemporaryDirectory(prefix="R64_") as folder:
                designer(Path(folder), True)
        elif Path(sys.executable).name.casefold() == "setup.exe":
            setup(local)
        else:
            designer(local)
    except Exception as exc:
        if "--self-test" in sys.argv and sys.stderr is not None:
            import traceback
            traceback.print_exc()
        elif "--self-test" not in sys.argv:
            ctypes.windll.user32.MessageBoxW(None, "작업 중단 · "+type(exc).__name__+
                "\n디자이너를 닫고 새 폴더에 전체 압축을 푼 뒤 다시 실행하세요. 설치 폴더의 추가·변경 파일도 확인하세요.",
                "채움LAB R6.4 RC1", 0x10)
        sys.exit(3)
