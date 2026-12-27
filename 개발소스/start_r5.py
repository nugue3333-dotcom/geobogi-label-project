"""R5.9 pilot entry point. Never accepts a print request or an API key as an argument."""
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
    if str(APP) not in sys.path:
        sys.path.insert(0, str(APP))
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


def local_dir():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home())/"ChaeumLAB"/"LabelPilotR59"


def report(status, stage, checks):
    """Never serialize exception messages, paths, document contents or credentials."""
    import time
    try:
        folder = local_dir()/"diagnostics"
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder,
                                        prefix="R59_",suffix=".json", delete=False) as stream:
            json.dump(dict(version="5.9", utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           windows=os.name=="nt", bits=ctypes.sizeof(ctypes.c_void_p)*8,
                           result=status, stage=stage, passed=checks),stream,indent=2)
        return "\n%LOCALAPPDATA%\\ChaeumLAB\\LabelPilotR59\\diagnostics\\\n" + Path(stream.name).name
    except OSError:
        return "\n진단 결과를 저장할 수 없습니다. 사용자 폴더 쓰기 권한을 확인하세요."


def roundtrip(directory):
    from barcode_label_automation import ai_hri, ai_hri_dialog, ai_review, label_designer_app as h
    from barcode_label_automation.template_output import validate_rows
    from PIL import Image
    image, row, elements = ai_hri_dialog.practice_data()
    with tempfile.TemporaryDirectory(dir=directory, prefix="한글 점검 ") as tmp:
        root = Path(tmp)
        path = root/"도안 시험.cllabel"
        for e in elements:
            if e.get("review_source"):
                e["review_image_path"] = "대조 사진.png"
        image.save(root/"대조 사진.png")
        path.write_text(json.dumps({"version":1,"label":{"width_mm":100,"height_mm":100},
                                    "elements":elements},ensure_ascii=False), encoding="utf8")
        doc = h.load_template_file(path)
        target = next(e for e in doc["elements"] if e["id"]==row["id"])
        with Image.open(root/target["review_image_path"]) as original:
            pair = ai_hri.comparison(original, target, doc["elements"])
        if not pair or pair[1]=="":return False
        return (pair[1]=="4006381333931" and target["text"]=="4O06381333931"
                and not any(ai_review.confirmed(e) for e in doc["elements"])
                and all(any("미확인" in issue.message for issue in validate_rows(doc,[{}],root,dpi=d))
                        for d in (203,300)))


def offline_checks():
    yield "Storage", "사용자 폴더 쓰기 권한을 확인하세요."
    folder=local_dir()
    folder.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder):
        pass
    yield "TK", "runtime 안의 Tcl/Tk와 화면 사용 환경을 확인하세요."
    import tkinter as tk
    from PIL import ImageTk
    root=tk.Tk()
    try:
        root.withdraw()
        from PIL import Image
        thumb=ImageTk.PhotoImage(Image.new("RGB",(120,120)),master=root)
        require(thumb.width()==120)
    finally:
        root.destroy()
    yield "Windows", "64비트 Windows 및 pywin32 구성 파일을 확인하세요."
    import win32print, pywintypes
    require(os.name=="nt" and ctypes.sizeof(ctypes.c_void_p)==8 and callable(win32print.OpenPrinter) and pywintypes.error)
    yield "TLS", "내장 Python의 SSL 구성 파일을 확인하세요."
    import ssl
    require(ssl.create_default_context().check_hostname)
    yield "OpenCV", "OpenCV와 합성 이미지가 포함된 전체 압축을 풀어 주세요."
    import cv2
    import numpy as np
    from barcode_label_automation import ai_connection
    snap=ai_connection.test_sheet()
    require(cv2.cvtColor(np.asarray(snap),cv2.COLOR_RGB2GRAY).shape==(1600,1600))
    yield "Font", "assets 안의 글꼴을 확인하세요."
    from barcode_label_automation.font_assets import bundled_font_path
    require(bundled_font_path(install_dir=ROOT))
    yield "ZXing", "바코드 판독 엔진과 합성 예제를 확인하세요."
    from barcode_label_automation import ai_bands
    require(len(ai_bands.detect(snap.convert("L")))==7)
    yield "Zint", "내장 Zint 실행 파일과 실행 권한을 확인하세요."
    from barcode_label_automation.barcode_engine import render_barcode
    require(render_barcode("code128","00012345").width>8)
    yield "OCR", "tools 안의 OCR 엔진과 한국어·영어 언어 파일을 확인하세요."
    from barcode_label_automation import label_designer_app as h
    ocr=h._run_tesseract_stdout(snap, base_dir=ROOT,args=["--psm","11","tsv"],timeout_seconds=45)
    require(ocr and "word_num" in ocr[0] and len(ocr[0].splitlines())>1)
    yield "Excel", "엑셀 모듈을 확인하세요."
    import openpyxl
    require(len(openpyxl.Workbook().sheetnames)==1)
    yield "Field", "실물 대조 모듈과 반복 코드 판독을 확인하세요."
    from barcode_label_automation.ai_field import self_check
    require(self_check(folder))
    yield "Device", "기종별 실측·위치 순서 대조·스캐너 검증 모듈을 확인하세요."
    from barcode_label_automation.ai_device import self_check as device_self_check
    require(device_self_check(folder))
    yield "Migration", "도안 이전·휴대용 재열기·엑셀 선행 0 검증 모듈을 확인하세요."
    from barcode_label_automation.ai_migration import self_check as migration_self_check
    require(migration_self_check(folder))
    yield "Review", "합성 도안 저장·재열기 및 미검수 출력 차단을 확인하세요."
    require(roundtrip(folder))


def require(value):
    if not value:
        raise RuntimeError("check failed")


def run_check():
    done=[]
    stage, hint="Start", "압축을 모두 풀어 주세요."
    try:
        for current, advice in offline_checks():
            if stage!="Start":
                done.append(stage)
            stage,hint=current,advice
        require(stage=="Review")
        done.append(stage)
    except Exception:
        message(f"점검 중단 [{stage}]\n{hint}"+report("failed",stage,done),True)
        return 3
    message("오프라인 점검 통과 · 한글 경로 저장·기종 실측·도안 이전 및 검수 차단 확인\n실제 API와 인쇄는 별도입니다."+report("passed","Complete",done))
    return 0


def start():
    from barcode_label_automation import label_designer_app as host
    from barcode_label_automation.font_assets import register_bundled_font
    register_bundled_font(install_dir=ROOT)
    local = local_dir()
    local.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=local):
        pass
    first = local / "R5_100mm.cllabel"
    if not first.exists():
        with first.open("x",encoding="utf-8") as stream:
            json.dump({"version":1,"label":{"width_mm":100,"height_mm":100},"elements":[]},stream)
    relay = "--relay" in sys.argv or (ROOT/"relay_origin.txt").exists()
    designer = host.LabelDesignerApp
    if relay:
        from barcode_label_automation.ai_relay import relay_designer
        designer = relay_designer(designer, ROOT)
    app=designer(local, initial_template_path=first, print_on_open=False,
                              register_file_association=False)
    app.status_var.set("R5.9 내부 시험용    |    파일 → Gemini 연결 시험    |    기본값은 로컬 OCR")
    if relay:
        app.status_var.set("채움LAB 중계 모드  |  외부 전송은 매번 동의 필요  |  기본값 로컬 OCR")
        app.after(1000, app.gemini_test_dialog)
    elif "--gemini" in sys.argv:
        app.after(1100,app.gemini_test_dialog)
    elif "--hri-demo" in sys.argv:
        app.after(1100,app.hri_demo)
    elif "--compare" in sys.argv:
        from barcode_label_automation.ai_proof import practice
        app.after(1100,lambda:practice(app))
    elif "--demo" in sys.argv:
        app.after(1100,app.pairing_demo)
    app.mainloop()


def message(text, error=False):
    ctypes.windll.user32.MessageBoxW(None,text,"채움LAB R5.9  |  실행 점검",0x10 if error else 0x40)


if __name__ == "__main__":
    try:
        configure()
        if "--check" in sys.argv:
            sys.exit(run_check())
        if "--bench" in sys.argv:
            from barcode_label_automation.ai_bench_ui import run
            run()
        elif "--migration" in sys.argv:
            from barcode_label_automation.ai_migration_ui import run
            run()
        elif "--field" in sys.argv or "--device" in sys.argv:
            from barcode_label_automation.ai_field_ui import run
            run()
        else:
            start()
    except Exception:
        message("실행 중단 [Startup]\n새 폴더에 압축 전체를 풀고 R5_Check.cmd를 실행하세요."
                +report("failed","Startup",[]),True)
        sys.exit(3)
