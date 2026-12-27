"""Explicit, temporary developer connection for an internal Windows pilot."""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import monotonic

from PIL import Image
from . import ai_gemini as api
from .ai_import import parse_draft
from .ai_vision import reconcile
from . import ai_geometry

SAMPLE = Path(__file__).resolve().parents[1] / "demo" / "assets" / "images" / "r4_demo.png"
SAMPLE_SHA256 = "ba0229996e682ba589fc1f3308743bbfdd706494807dd224d7388fafce185cd2"


@dataclass(frozen=True)
class Session:
    key: str = field(repr=False)
    model: str = api.DEFAULT_MODEL

    def __post_init__(self):
        object.__setattr__(self, "key", api.key_for_call(self.key))
        object.__setattr__(self, "model", api.model_for_call(self.model))


def test_sheet():
    try:
        data = SAMPLE.read_bytes()
    except OSError:
        raise api.GeminiUnavailable("합성 라벨 파일이 없습니다. 압축을 다시 풀어 주세요.") from None
    if sha256(data).hexdigest() != SAMPLE_SHA256:
        raise api.GeminiUnavailable("합성 라벨이 변경되어 전송을 중단했습니다.")
    with Image.open(BytesIO(data)) as src:
        return src.convert("RGB")


def probe(session, *, approved=False):
    """Only send a hash-verified synthetic label. No retry or offline success path."""
    if approved is not True:
        raise PermissionError("합성 시험 라벨 전송 승인이 필요합니다.")
    image = test_sheet()
    start = monotonic()
    tokens = {}
    draft = api.call_gemini(image, 100, 100, approved=True, api_key=session.key,
                            model_id=session.model, single_request=True, usage=tokens)
    try:
        if draft.get("version") != 1 or any(draft["label"][k] != 100 for k in ("width_mm","height_mm")):
            raise ValueError
        trace={}
        candidates, _ = parse_draft(draft, 100, 100, image_size=api.sent_size(image),trace=trace)
        if not any(e.get("type") in {"text","multiline_text"} for e in candidates):
            raise ValueError
        checked, _ = reconcile(image, candidates, 100, 100,trace=trace)
    except ai_geometry.CoordinateError as exc:
        raise api.GeminiUnavailable("API 응답 수신 · "+str(exc)) from None
    except (KeyError, TypeError, OverflowError, ValueError):
        raise api.GeminiUnavailable("API 응답 수신 · 도안 형식이나 라벨 크기, 로컬 검증 실패") from None
    groups = len({e["group_id"] for e in candidates if e.get("group_id")})
    codes = [e for e in checked if e["type"] in ("qr","barcode")]
    resolved = sum(e.get("review_source") == "code_read" for e in codes)
    remote = sum(e["type"] in ("qr","barcode") for e in candidates)
    match = sum(e.get("ai_code_status") == "matched" for e in codes)
    paired = match + sum(e.get("ai_code_status") == "corrected" for e in codes)
    local_only = sum(e.get("ai_code_status") == "local_only" for e in codes)
    return dict(geometry=trace, detected=len(trace["local_mm"]),count=len(candidates), groups=groups, remote=remote, verified=resolved,
                pending=len(codes)-resolved, matched=match, paired=paired, local_only=local_only, tokens=tokens.get("totalTokenCount"),
                elapsed=round(monotonic()-start, 1))


def describe(result):
    parts = [f"Gemini 응답 수신 · {result['elapsed']}초",
             f"AI 개체 {result['count']}개 · 그룹 {result['groups']}개 · 코드 후보 {result['remote']}개",
             f"로컬 판독 {result['detected']}/7 · 위치 연결 {result['paired']}/7 · 종류·값까지 일치 {result['matched']}/7",
             f"로컬에서만 판독 {result['local_only']}개 · 미확정 코드 후보 {result['pending']}개"]
    if result["geometry"]["claims"]:
        parts.append(ai_geometry.summary(result["geometry"]))
    if result["tokens"] is not None:
        parts.append(f"전체 토큰 {result['tokens']:,}개")
    if result["local_only"] and result["pending"]:
        parts.append("AI 후보와 판독 위치가 연결되지 않아 같은 코드가 중복될 수 있습니다.")
    if result["pending"] or result["verified"] != 7 or result["matched"] != 7 or result["remote"] != 7:
        parts.append("연결은 성공했으나 코드 후보를 원본과 대조해야 합니다.")
    return "\n".join(parts)


def show(app):
    import tkinter as tk
    from tkinter import ttk, messagebox
    from .ui_style import classic_dialog_window
    if app.__dict__.get("_active_background_job"):
        messagebox.showinfo("Gemini 연결 시험", "진행 중인 분석이 끝난 후 다시 여세요.", parent=app)
        return
    session = app.__dict__.get("_gemini_session")
    dialog = tk.Toplevel(app)
    dialog.title("채움LAB  |  Gemini 연결 시험")
    classic_dialog_window(dialog)
    dialog.transient(app)
    frame = ttk.Frame(dialog, padding=20)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    def label(row,text,**kwargs):
        ttk.Label(frame,text=text,wraplength=480,justify="left",**kwargs).grid(
            row=row,column=0,sticky="w",pady=(6,4))
    label(0,"Gemini 연결 시험",style="Title.TLabel")
    label(1,"합성 라벨 한 장으로 연결과 도안 변환을 확인합니다. 현재 문서와 고객 사진은 보내지 않습니다.")
    label(2,"API 키   ·   이번 실행 중에만 사용" + ("   (입력하지 않으면 현재 키 사용)" if session else ""))
    key = ttk.Entry(frame,show="*",width=52,exportselection=False)
    key.grid(row=3,column=0,sticky="ew")
    label(4,"모델   ·   혼잡할 때는 목록에서 다른 모델을 선택할 수 있습니다.")
    model = ttk.Combobox(frame, values=api.MODEL_OPTIONS)
    model.set(session.model if session else api.DEFAULT_MODEL)
    model.grid(row=5,column=0,sticky="ew")
    label(6,"Google Gemini API가 국외에서 처리할 수 있으며 호출 비용이 발생할 수 있습니다. 실제 라벨 분석에는 사진마다 별도 승인이 필요합니다.")
    consent = tk.BooleanVar(master=dialog,value=False)
    ttk.Checkbutton(frame,text="코드 7개가 있는 합성 라벨의 1회 전송을 승인합니다.",variable=consent).grid(
        row=7,column=0,pady=8,sticky="w")
    actions=ttk.Frame(frame)
    actions.grid(row=8,column=0,sticky="ew",pady=(12,0))

    def close():
        key.delete(0,"end")
        dialog.destroy()

    def forget():
        app.__dict__.pop("_gemini_session",None)
        app.status_var.set("Gemini 키 해제 · 로컬 OCR만 사용합니다.")
        close()

    def connect():
        if not consent.get():
            return
        try:
            target=Session(key.get().strip() or (session.key if session else ""),model.get())
        except api.GeminiUnavailable as exc:
            messagebox.showwarning("연결 설정",str(exc),parent=dialog)
            return
        close()
        app.__dict__.pop("_gemini_session",None)
        app.status_var.set("Gemini 합성 라벨 시험 중 · 응답 대기 120초 · 현재 문서 전송 없음")
        def apply(result):
            app._gemini_session=target
            app.status_var.set(f"Gemini 연결 성공 · {target.model} · 실제 사진은 별도 승인 후 전송")
            from .ai_compare import diagnostics
            diagnostics(app,result["geometry"],"합성 라벨 분석 결과",describe(result))
        app._start_background_job("Gemini 연결 시험",lambda:probe(target,approved=True),apply)

    if session:
        ttk.Button(actions,text="키 해제",command=forget).pack(side="left")
    submit=ttk.Button(actions,text="연결 시험",command=connect,state="disabled",style="Primary.TButton")
    submit.pack(side="right")
    consent.trace_add("write",lambda *_:submit.configure(state="normal" if consent.get() else "disabled"))
    ttk.Button(actions,text="닫기",command=close).pack(side="right",padx=8)
    dialog.protocol("WM_DELETE_WINDOW",close)
    dialog.bind("<Escape>",lambda e:close())
    dialog.grab_set()
    key.focus_set()
    app.wait_window(dialog)
