"""Session-only Gemini credentials for the operator build."""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, field
from http.client import HTTPException
import json
from queue import Empty, SimpleQueue
from threading import Thread
from urllib import error, request

from . import ai_gemini as api


@dataclass(frozen=True)
class Session:
    key: str = field(repr=False)
    model: str = api.DEFAULT_MODEL

    def __post_init__(self):
        if self.model != api.DEFAULT_MODEL:
            raise api.GeminiUnavailable("지정된 Gemini 모델을 확인하세요.")
        if not isinstance(self.key, str):
            raise api.GeminiUnavailable("API 키를 입력하세요.")
        object.__setattr__(self, "key", api.key_for_call(self.key))


def check_model(session: Session) -> bool:
    """Read model metadata once. This does not test or start image generation."""
    req = request.Request(api.ENDPOINT + api.DEFAULT_MODEL, method="GET",
                          headers={"x-goog-api-key": session.key})
    try:
        with request.build_opener(api._NoRedirect).open(req, timeout=15) as response:
            if response.status != 200:
                raise api.GeminiUnavailable("Gemini 모델을 확인할 수 없습니다.")
            data = response.read(65_537)
    except error.HTTPError as exc:
        with exc:
            hint = {
                400: "API 키를 다시 확인하세요.",
                401: "API 키를 다시 확인하세요.",
                403: "API 키 권한과 프로젝트 설정을 확인하세요.",
                404: "이 모델을 사용할 수 없습니다.",
                429: "호출 한도를 확인하고 잠시 후 다시 시도하세요.",
            }.get(exc.code, "잠시 후 다시 시도하세요.")
            raise api.GeminiUnavailable(f"연결 실패 (HTTP {exc.code}) · {hint}") from None
    except (OSError, HTTPException, ValueError):
        raise api.GeminiUnavailable("Gemini 연결 실패 · 인터넷 연결을 확인하세요.") from None
    try:
        if len(data) > 65_536:
            raise ValueError
        model = json.loads(data)
        methods = model["supportedGenerationMethods"]
        if (model["name"] == "models/" + api.DEFAULT_MODEL
                and isinstance(methods, list) and "generateContent" in methods):
            return True
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    raise api.GeminiUnavailable("Gemini 모델의 콘텐츠 생성 지원 여부를 확인할 수 없습니다.")


def _check(session, results):
    # Keep Tk objects on the UI thread. A closed dialog cannot install a late result.
    try:
        verified = check_model(session)
    except api.GeminiUnavailable as exc:
        results.put(str(exc))
    except Exception:
        # Never forward an unexpected transport exception to Tk or stderr.
        results.put("연결 확인 중 오류가 발생했습니다. 다시 시도하세요.")
    else:
        results.put(None if verified is True else "모델을 확인할 수 없습니다.")


def configure(app, parent=None) -> Session | None:
    import tkinter as tk
    from tkinter import ttk

    owner = parent if parent is not None else app
    prior_grab = owner.grab_current()
    prior_focus = owner.focus_get() or owner
    current = vars(app).get("_gemini_session")
    dialog = tk.Toplevel(owner)
    dialog.title("Gemini API 키 설정")
    if owner.winfo_viewable():
        dialog.transient(owner)
    body = ttk.Frame(dialog, padding=18)
    body.pack(fill="both", expand=True)
    body.columnconfigure(0, weight=1)
    body.rowconfigure(4, weight=1)
    ttk.Label(body, text="Gemini API 키", style="Title.TLabel").grid(row=0, column=0, sticky="w")
    ttk.Label(body, text="키는 프로그램을 종료하면 지워집니다.\n"
              "연결 확인 시 Google에 모델 정보만 요청하며 사진은 보내지 않습니다.",
              justify="left").grid(row=1, column=0, sticky="w", pady=(6, 12))
    entry = ttk.Entry(body, width=48, show="*", exportselection=False)
    entry.grid(row=2, column=0, sticky="ew")
    visible = tk.BooleanVar(master=dialog, value=False)
    tools = ttk.Frame(body)
    tools.grid(row=3, column=0, sticky="ew", pady=(6, 12))
    message = tk.StringVar(master=dialog, value=(
        "연결됨 · 키를 바꾸려면 새 키를 입력하세요." if current else "API 키를 입력하거나 붙여넣으세요."))
    notice = ttk.Label(body, textvariable=message, justify="left")
    notice.grid(row=4, column=0, sticky="nw")
    actions = ttk.Frame(body)
    actions.grid(row=5, column=0, sticky="ew", pady=(16, 0))
    timer = None

    def mask():
        visible.set(False)
        entry.configure(show="*")

    def clear():
        mask()
        entry.delete(0, "end")
        entry.focus_set()
        message.set("기존 연결을 유지합니다." if current else "API 키를 입력하거나 붙여넣으세요.")

    def paste(event=None):
        if entry.instate(["!disabled"]):
            try:
                value = dialog.clipboard_get().strip()
            except tk.TclError:
                value = ""
            if value:
                clear()
                entry.insert(0, value)
                message.set("키를 붙여넣었습니다. 연결 확인을 누르세요.")
            else:
                message.set("클립보드에 붙여넣을 텍스트가 없습니다.")
        return "break"

    def close():
        if timer is not None:
            dialog.after_cancel(timer)
        entry.state(["!disabled"])
        entry.delete(0, "end")
        dialog.destroy()

    def disconnect():
        vars(app).pop("_gemini_session", None)
        app.status_var.set("Gemini 연결 해제 · 로컬 OCR만 사용합니다.")
        close()

    def connect():
        nonlocal timer
        if timer is not None:
            return
        mask()
        try:
            candidate = Session(entry.get())
        except api.GeminiUnavailable as exc:
            message.set(str(exc) if entry.get().strip() else "API 키를 입력하세요.")
            entry.focus_set()
            return
        results = SimpleQueue()
        controls = [entry, show, insert, erase, submit]
        if current:
            controls.append(remove)

        def poll():
            nonlocal timer
            try:
                failure = results.get_nowait()
            except Empty:
                timer = dialog.after(50, poll)
                return
            timer = None
            if failure is None:
                app._gemini_session = candidate
                app.status_var.set(f"Gemini 연결 성공 · {candidate.model} · 사진 전송 없음")
                close()
                return
            for widget in controls:
                widget.state(["!disabled"])
            message.set(failure)
            entry.focus_set()

        for widget in controls:
            widget.state(["disabled"])
        message.set("Gemini 모델 확인 중…")
        Thread(target=_check, args=(candidate, results), daemon=True).start()
        timer = dialog.after(50, poll)

    show = ttk.Checkbutton(tools, text="키 표시", variable=visible,
                           command=lambda: entry.configure(show="" if visible.get() else "*"))
    show.pack(side="left")
    erase = ttk.Button(tools, text="지우기", command=clear)
    erase.pack(side="right")
    insert = ttk.Button(tools, text="붙여넣기", command=paste)
    insert.pack(side="right", padx=6)
    remove = ttk.Button(actions, text="연결 해제", command=disconnect,
                        state="normal" if current else "disabled")
    remove.pack(side="left")
    submit = ttk.Button(actions, text="연결 확인", command=connect, style="Primary.TButton")
    submit.pack(side="right")
    ttk.Button(actions, text="취소", command=close).pack(side="right", padx=6)
    entry.bind("<<Paste>>", paste)
    entry.bind("<<Copy>>", lambda _: "break")
    entry.bind("<<Cut>>", lambda _: "break")
    entry.bind("<Return>", lambda _: connect())
    # This toplevel bindtag runs after each widget's native shortcuts and
    # before the designer's bind_all shortcuts. Keep Tk's Tab traversal.
    dialog.bind("<Control-KeyPress>", lambda _: "break")
    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.bind("<Escape>", lambda _: close())
    dialog.update_idletasks()
    notice.configure(wraplength=entry.winfo_reqwidth())
    dialog.update_idletasks()
    dialog.minsize(dialog.winfo_reqwidth(), dialog.winfo_reqheight() + notice.winfo_reqheight())
    try:
        dialog.grab_set()
        entry.focus_set()
        owner.wait_window(dialog)
    finally:
        with suppress(tk.TclError):
            if prior_grab is not None and prior_grab.winfo_exists():
                prior_grab.grab_set()
            if prior_focus.winfo_exists():
                prior_focus.focus_set()
    return vars(app).get("_gemini_session")
