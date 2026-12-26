"""R5.2 pilot entry point. Never accepts a print request or an API key as an argument."""
from pathlib import Path
import os
import sys
import ctypes
import json
import tempfile

APP = Path(__file__).resolve().parent
PORTABLE = APP.name == "app" and (APP.parent / "runtime" / "python312.dll").is_file()
ROOT = APP.parent if PORTABLE else APP
LIB = ROOT / "runtime"
SITE = LIB / "Lib"/"site-packages"
HANDLES = []


def configure():
    # No process-inherited credentials in OCR or barcode helper processes.
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_MODEL"):
        os.environ.pop(name, None)
    if not PORTABLE:
        os.chdir(ROOT)
        return
    os.environ["GEBOGI_TESSERACT_EXE"] = str(ROOT / "tools/ocr/tesseract.exe")
    os.environ["TCL_LIBRARY"] = str(LIB / "tcl/tcl8.6")
    os.environ["TK_LIBRARY"] = str(LIB / "tcl/tk8.6")
    os.environ["OMP_THREAD_LIMIT"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    if os.name == "nt":
        sys.frozen = True
        sys._MEIPASS = str(ROOT)
        for folder in (LIB, LIB / "DLLs", SITE/"pywin32_system32",SITE/"numpy.libs", SITE/"zxing_cpp.libs"):
            if folder.exists():
                HANDLES.append(os.add_dll_directory(str(folder)))
    os.chdir(ROOT)


def offline_check():
    """In-memory test only. No network, API, printer queue or customer files."""
    import tkinter as tk
    import ssl
    import cv2
    import openpyxl
    import numpy as np
    import win32print, pywintypes
    from PIL import ImageTk
    from barcode_label_automation import ai_connection, ai_bands, label_designer_app as h
    from barcode_label_automation.barcode_engine import render_barcode
    from barcode_label_automation.template_output import validate_rows
    from barcode_label_automation.font_assets import bundled_font_path
    def verify(value, tag):
        if not value:
            raise RuntimeError(tag)
    root = tk.Tk()
    root.withdraw()
    try:
        snap = ai_connection.test_sheet()
        thumb = ImageTk.PhotoImage(snap.resize((120,120)), master=root)
        verify(thumb.width()==120, "TK")
        verify(ssl.create_default_context().check_hostname,"TLS")
        verify(cv2.cvtColor(np.asarray(snap),cv2.COLOR_RGB2GRAY).shape==(1600,1600),"OpenCV")
        verify(bundled_font_path(install_dir=ROOT), "Font")
        verify(len(ai_bands.detect(snap.convert("L")))==7,"ZXing")
        z = render_barcode("code128","00012345")
        verify(z.width>8, "Zint")
        ocr=h._run_tesseract_stdout(snap, base_dir=ROOT, args=["--psm","11","tsv"],
                                   timeout_seconds=45)
        verify(ocr and "word_num" in ocr[0] and len(ocr[0].splitlines())>1, "OCR")
        trial = h.load_template_file(APP/"demo/R4_sample.cllabel")
        verify(validate_rows(trial,[{}],APP/"demo",dpi=300),"Review")
        verify(len(openpyxl.Workbook().sheetnames)==1,"Excel")
        verify(callable(win32print.OpenPrinter) and pywintypes.error,"Windows")
    finally:
        root.destroy()


def start():
    from barcode_label_automation import label_designer_app as host
    from barcode_label_automation.font_assets import register_bundled_font
    register_bundled_font(install_dir=ROOT)
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home())/"ChaeumLAB"/"LabelPilotR52"
    local.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=local):
        pass
    first = local / "R5_100mm.cllabel"
    if not first.exists():
        with first.open("x",encoding="utf-8") as stream:
            json.dump({"version":1,"label":{"width_mm":100,"height_mm":100},"elements":[]},stream)
    app=host.LabelDesignerApp(local, initial_template_path=first, print_on_open=False,
                              register_file_association=False)
    app.status_var.set("R5.2 내부 시험용    |    파일 → Gemini 연결 시험    |    기본값은 로컬 OCR")
    if "--gemini" in sys.argv:
        app.after(1100,app.gemini_test_dialog)
    elif "--demo" in sys.argv:
        app.after(1100,app.pairing_demo)
    app.mainloop()


def message(text, error=False):
    ctypes.windll.user32.MessageBoxW(None,text,"채움LAB R5.2  |  실행 점검",0x10 if error else 0x40)


if __name__ == "__main__":
    try:
        configure()
        if "--check" in sys.argv:
            offline_check()
            message("오프라인 점검 통과\n\n화면, 바코드 7개, Zint, OpenCV, OCR, 글꼴, 엑셀 및 인쇄 검수 차단을 확인했습니다.\n실제 Gemini 연결과 장비 인쇄는 별도입니다.")
        else:
            start()
    except Exception as exc:
        # No file paths, image contents, application data, or credentials in error reports.
        import traceback
        frame=traceback.extract_tb(exc.__traceback__)[-1]
        code=f"{type(exc).__name__} / {Path(frame.filename).name} / {frame.lineno}"
        if type(exc) is RuntimeError and str(exc) in ("Font","ZXing","OCR","TLS","Zint","Windows","Excel","TK","OpenCV","Review"):
            code+=" / "+str(exc)
        message("점검 중단\n"+code+"\n\nPython 환경과 실행에 필요한 구성 요소를 확인하세요.",True)
        sys.exit(3)
