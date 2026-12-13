"""Run the real Tk OCR editor on synthetic input and installed assets. No printer access."""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from barcode_label_automation import label_designer_app as designer
from scripts.check_installed_sales import specimen


def widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from widgets(child)


def press(parent, text):
    button = next(w for w in widgets(parent) if isinstance(w, ttk.Button) and w.cget("text") == text)
    if button.instate(["disabled"]):
        raise AssertionError(f"Unexpected disabled button: {text}")
    button.invoke()


def exercise(installed: Path, capture=None) -> None:
    def fail(*args, **_kwargs):
        raise AssertionError(str(args))

    def snap(dialog, name):
        if capture:
            dialog.update_idletasks()
            capture(dialog, name)

    with TemporaryDirectory(prefix="Chaeum OCR ") as temporary, ExitStack() as stack:
        root = Path(temporary)
        shutil.copyfile(installed / "config.ini", root / "config.ini")
        # emulates the EXE path only, so QA cannot accidentally use a checkout
        # or PATH installation. The assets, worker and recognition are real.
        stack.enter_context(patch.object(designer, "executable_dir", return_value=installed))
        font = installed / "assets/fonts/NotoSansCJK-Regular.ttc"
        original = root / "상품 예제 001234.png"
        expected = "상품명 한글 001234"
        specimen(font, "kor+eng", expected).save(original)
        digest = hashlib.sha256(original.read_bytes()).digest()
        for name in ("showinfo", "showerror", "showwarning"):
            stack.enter_context(patch.object(designer.messagebox, name, fail))
        stack.enter_context(patch.object(designer.filedialog, "askopenfilename", return_value=str(original)))
        stack.enter_context(patch.object(designer.LabelDesignerApp, "_offer_start_dialog", lambda self: None))
        app = designer.LabelDesignerApp(root, register_file_association=False)
        stack.callback(app.destroy)
        app._dispatch_prepared_print = app._send_designer_print = fail
        errors = []

        def trap(_kind, error, _trace):
            errors.append(error)
            for w in app.winfo_children():
                if isinstance(w, tk.Toplevel) and w.title() == "도안 후보 확인":
                    w.destroy()

        app.report_callback_exception = trap
        app.update()
        if designer._resolve_tesseract_executable(root) != installed / "tools/ocr/tesseract.exe":
            raise AssertionError("Editor did not select its private engine")
        app.open_ocr_tools()
        dialog = app.grab_current()
        app.update()
        snap(dialog, "ocr-language")
        press(dialog, "이미지 선택 후 인식")
        if not app._active_background_job:
            raise AssertionError("Recognition did not start")
        busy = next(w for w in app.winfo_children() if isinstance(w, tk.Toplevel) and w.title() == "도안 분석")
        press(busy, "결과 적용 취소")
        deadline = time.monotonic() + 60
        while app._active_background_job and time.monotonic() < deadline and not errors:
            app.update()
            app.after(15)
        if errors:
            raise errors[0]
        if app._active_background_job or len(app.elements) != 1 or app.elements[0].get("printable") is not False:
            raise AssertionError("Cancelled analysis changed the document")
        app.open_ocr_tools()
        press(app.grab_current(), "현재 도안 인식")
        applied = []

        def handle_candidates():
            for window in app.winfo_children():
                if isinstance(window, tk.Toplevel) and window.title() == "도안 후보 확인":
                    panes = [p for p in widgets(window) if isinstance(p, designer.ReviewPicture)]
                    if len(panes) != 2 or any(
                            p.image is None or p.image.convert("L").getextrema()[0] >= 128 for p in panes):
                        raise AssertionError("Blank artwork source or recognition preview")
                    if app.elements[0].get("printable") is not False:
                        raise AssertionError("The comparison made the reference printable")
                    snap(window, "ocr-candidates")
                    press(window, "적용")
                    applied.append(True)
                    return
            if not errors and time.monotonic() < deadline:
                app.after(50, handle_candidates)

        deadline = time.monotonic() + 60
        app.after(50, handle_candidates)
        while time.monotonic() < deadline and not errors:
            app.update()
            app.after(15)
            review = app.grab_current()
            if review is not None and review.title() == "인식 값 전체 확인":
                break
        else:
            if errors:
                raise errors[0]
            raise AssertionError(f"Missing OCR review window: {app.status_var.get()}")
        if not applied or len(app.elements) != 1:
            raise AssertionError(f"Unexpected recognized items: {len(app.elements)}")
        item = app.elements[0]
        if item["text"] != expected or item.get("review_confirmed") is not False:
            raise AssertionError(f"Unsafe or incorrect recognized text: {item['text']!r}")
        app.update()
        picture = next(w for w in widgets(review) if isinstance(w, designer.ReviewPicture))
        if (not picture.detail.winfo_ismapped() or picture.image is None
                or not picture.region or picture.region != item.get("ocr_source_region")):
            raise AssertionError("The recognized line has no visible source comparison")
        snap(review, "ocr-review")
        press(review, "닫기")
        app.open_print_dialog()
        review = app.grab_current()
        if review is None or review.title() != "OCR · 인쇄 전 확인":
            raise AssertionError("Print bypassed the OCR review")
        entry = next(w for w in widgets(review) if isinstance(w, ttk.Entry))
        entry.delete(0, "end")
        entry.insert(0, "상품명 한글 000007")
        press(review, "전체 확인 후 인쇄 설정")
        printing = app.grab_current()
        if not printing or printing.title() != "인쇄" or not item.get("review_confirmed"):
            raise AssertionError("Cannot continue from OCR review to print settings")
        press(printing, "취소")
        saved = root / "확인한 라벨.cllabel"
        with patch.object(designer.filedialog, "asksaveasfilename", return_value=str(saved)):
            if not app.save_template_as():
                raise AssertionError("Cannot save reviewed text")
        restored, = designer.load_template_file(saved)["elements"]
        if restored["text"] != "상품명 한글 000007" or not restored.get("review_confirmed"):
            raise AssertionError("Correction or confirmation lost after reopen")
        if restored.get("ocr_source_region") != picture.region:
            raise AssertionError("The original line could not be located after reopen")
        if hashlib.sha256(original.read_bytes()).digest() != digest or list(root.rglob("designer_label_*")):
            raise AssertionError("Cancel wrote a print job or modified the input")
        if errors:
            raise errors[0]
        print("OCR_EDITOR_VERIFIED cancellation, recognition, source magnifier, review gate, correction, save and reopen", flush=True)


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve(strict=True))
