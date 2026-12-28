"""Internal pilot. The only online entry point is the image-specific approval button."""
from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageDraw, ImageOps, ImageTk

from .ai_import import analyze
from .ai_layout import layout_issues
from .ai_vision import rectify
from .ui_style import classic_dialog_window


def _thumb(image, bounds):
    return ImageOps.contain(image, bounds, Image.Resampling.LANCZOS)


def _prepare(app, original, label):
    width, height = label["width_mm"], label["height_mm"]
    dialog = tk.Toplevel(app)
    classic_dialog_window(dialog)
    dialog.title("사진 도안 변환")
    dialog.transient(app)
    dialog.grab_set()
    body = ttk.Frame(dialog, padding=14)
    body.pack(fill="both", expand=True)
    size = max(240, min(450, (dialog.winfo_screenwidth() - 126) // 2))
    box = (size, min(320, max(140, dialog.winfo_screenheight() - 436)))
    ttk.Label(body, text=f"용지  {width:g} × {height:g} mm    ·    보정 결과와 실제 규격을 확인하세요.",
              style="Title.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
    ttk.Label(body, text="원본  ·  좌상 → 우상 → 우하 → 좌하 순으로 클릭").grid(row=1, column=0, sticky="w")
    ttk.Label(body, text="분석할 이미지  ·  이 영역만 전송").grid(row=1, column=1, sticky="w")
    panes = []
    for col in range(2):
        canvas = tk.Canvas(body, width=box[0], height=box[1], highlightthickness=0, background="#e7edf4")
        canvas.grid(row=2, column=col, padx=(0, 8) if not col else 0, pady=6)
        panes.append(canvas)
    source = _thumb(original, box)
    ox, oy = (box[0] - source.width) // 2, (box[1] - source.height) // 2
    panes[0].photo = ImageTk.PhotoImage(source, master=dialog)
    panes[0].create_image(ox, oy, anchor="nw", image=panes[0].photo)
    info = tk.StringVar(master=dialog)
    consent = tk.BooleanVar(master=dialog, value=False)
    points, choice = [], []
    prepared = None
    connection = app.__dict__.get("_gemini_session")
    from .ai_relay import Relay
    configure_photo = getattr(type(app), "_configure_photo_ai", None)
    relay_mode = getattr(type(app), "_relay_mode", False)
    has_key = isinstance(connection, Relay) if relay_mode else (
        bool(connection) or bool(os.environ.get("GEMINI_API_KEY", "").strip()))

    if configure_photo:
        has_key = connection is not None

    def update_buttons(*_):
        local.configure(state="normal" if prepared is not None else "disabled")
        cloud.configure(state="normal" if prepared is not None and has_key and consent.get() else "disabled")

    def refresh(mode):
        nonlocal prepared
        consent.set(False)
        prepared = None
        panes[1].delete("all")
        if mode != "manual":
            points.clear()
            panes[0].delete("mark")
        if mode == "manual" and len(points) != 4:
            info.set(f"네 모서리 중 {len(points)}개 지정  ·  다음은 {('좌상', '우상', '우하', '좌하')[len(points)]}입니다.")
            update_buttons()
            return
        try:
            prepared, messages = rectify(original, width, height, corners=points or None, auto=mode == "auto")
        except (ValueError, RuntimeError) as exc:
            info.set(str(exc))
        else:
            panes[1].photo = ImageTk.PhotoImage(_thumb(prepared, box), master=dialog)
            panes[1].create_image(box[0] // 2, box[1] // 2, image=panes[1].photo)
            info.set(" ".join(messages) or "원본 전체를 사용합니다. 여백과 주변 배경을 확인하세요.")
        update_buttons()

    def add_point(event):
        x, y = event.x - ox, event.y - oy
        if not (0 <= x < source.width and 0 <= y < source.height):
            return
        if len(points) == 4:
            points.clear()
            panes[0].delete("mark")
        points.append((x * (original.width - 1) / max(1, source.width - 1),
                       y * (original.height - 1) / max(1, source.height - 1)))
        x, y = event.x, event.y
        panes[0].create_oval(x-8, y-8, x+8, y+8, fill="#075bb2", outline="white", tags="mark")
        panes[0].create_text(x, y, text=str(len(points)), fill="white", tags="mark")
        refresh("manual")

    def choose(online):
        if prepared is None or (online and not (has_key and consent.get())):
            return
        choice.append((prepared, online))
        dialog.destroy()

    panes[0].bind("<Button-1>", add_point)
    tools = ttk.Frame(body)
    tools.grid(row=3, column=0, columnspan=2, sticky="ew")
    ttk.Button(tools, text="자동 보정", command=lambda: refresh("auto")).pack(side="left")
    ttk.Button(tools, text="원본 사용", command=lambda: refresh("full")).pack(side="left", padx=6)
    ttk.Label(tools, textvariable=info, wraplength=max(260, 2*size-240)).pack(side="left", padx=6)
    ttk.Separator(body).grid(row=4, column=0, columnspan=2, sticky="ew", pady=10)
    detail = ("외부 전송은 비식별 시험 자료에만 사용하세요. Google Gemini API에 위 이미지와 라벨 규격을 "
              "보냅니다. 비용이 발생할 수 있고 국외에서 처리될 수 있습니다. 고객 정보나 기밀이 있으면 로컬을 사용하세요."
              if has_key else "키가 없습니다. 로컬 OCR을 사용하거나 파일 → Gemini 연결 시험에서 키를 설정하세요.")
    if relay_mode:
        detail = (f"이 이미지와 규격을 {connection.host} 경유로 Google Gemini에 전송합니다. 국외 처리와 비용이 발생할 수 있습니다. 비식별 자료만 사용하세요."
                  if has_key else "중계 이용 코드가 없습니다. 파일 → Gemini 연결 시험에서 코드를 입력하거나 로컬 OCR을 사용하세요.")
    detail_label = ttk.Label(body, text=detail, wraplength=2*size-20, justify="left")
    detail_label.grid(row=5, column=0, columnspan=2, sticky="w")
    approval = ttk.Checkbutton(body, variable=consent, state="normal" if has_key else "disabled",
                    text="개인정보와 기밀이 없는 시험 자료이며 이 이미지의 외부 전송을 승인합니다.")
    approval.grid(row=6, column=0, columnspan=2, sticky="w", pady=9)
    buttons = ttk.Frame(body)
    buttons.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(4, 0))
    ttk.Button(buttons, text="취소", command=dialog.destroy).pack(side="left")
    cloud = ttk.Button(buttons, text="AI 변환 · 적용 시 1회" if getattr(type(app),"_credit_mode",False) else "Gemini로 전송·분석", command=lambda: choose(True), style="Primary.TButton")
    cloud.pack(side="right")
    local = ttk.Button(buttons, text="무료 · 로컬 OCR", command=lambda: choose(False))
    local.pack(side="right", padx=8)
    if configure_photo:
        def sync_session():
            nonlocal has_key
            has_key = app.__dict__.get("_gemini_session") is not None
            consent.set(False)
            approval.configure(state="normal" if has_key else "disabled")
            connect.configure(text="연결 관리" if has_key else "Gemini 키 연결")
            detail_label.configure(text=(
                "Gemini 연결됨 · 아래 전송 동의 후 AI 변환을 누르세요. 사진과 규격은 Google로 전송되며 국외 처리 및 비용이 발생할 수 있습니다."
                if has_key else "AI 변환은 ‘Gemini 키 연결’ 후 전송에 동의하면 사용할 수 있습니다. 무료 로컬 OCR은 바로 이용할 수 있습니다."))
            update_buttons()

        def reconnect():
            configure_photo(app, dialog)
            if dialog.winfo_exists():
                sync_session()

        connect = ttk.Button(buttons, command=reconnect)
        connect.pack(side="left", padx=8)
        cloud.configure(text="AI 변환")
        sync_session()
    consent.trace_add("write", update_buttons)
    refresh("auto")
    dialog.bind("<Escape>", lambda e: dialog.destroy())
    app.wait_window(dialog)
    return choice[0] if choice else None


def _confirm(app, image, label, draft):
    while True:
        decision=_preview(app,image,label,draft)
        if decision is not None:
            return decision


def _preview(app, image, label, draft):
    from . import ai_compare, ai_hri
    from . import ai_proof
    items = draft.elements
    preview = _thumb(image, (580, 315)).convert("RGB")
    draw = ImageDraw.Draw(preview)
    sx, sy = preview.width / label["width_mm"], preview.height / label["height_mm"]
    problems = layout_issues(items)
    count = sum(e.get("type") in ("barcode", "qr") for e in items)
    decoded = sum(e.get("review_source") == "code_read" and e.get("type") in ("barcode", "qr") for e in items)
    groups = len({e["group_id"] for e in items if e.get("group_id")})
    for item in items:
        if item.get("review_source") or item.get("ai_restored"):
            x, y = item["x"], item["y"]
            draw.rectangle((x*sx, y*sy, (x+item["width"])*sx, (y+item["height"])*sy),
                           outline="#137450" if item.get("review_source") == "code_read" else "#1b6de0", width=2)
    for issue in problems:
        x, y, w, h = issue.box
        draw.rectangle((x*sx, y*sy, (x+w)*sx, (y+h)*sy), outline="#cb3036", width=3)
    dialog = tk.Toplevel(app)
    classic_dialog_window(dialog)
    dialog.title("도안 후보 확인")
    dialog.transient(app)
    dialog.grab_set()
    body = ttk.Frame(dialog, padding=16)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text=f"{draft.source}   ·   개체 {len(items)}개   그룹 {groups}개   코드 판독 {decoded}/{count}개   겹침 {len(problems)}건",
              style="Title.TLabel").pack(anchor="w")
    photo = ImageTk.PhotoImage(preview, master=dialog)
    ttk.Label(body, image=photo).pack(pady=(10, 5))
    ttk.Label(body, text="보정본 위 위치 비교    파랑  인식 후보      녹색  코드 판독      빨강  겹침").pack()
    if draft.notices:
        info = tk.Text(body, wrap="word", width=66, height=min(6, 2*len(draft.notices)), padx=6, pady=5)
        info.insert("1.0", "\n".join(draft.notices))
        info.configure(state="disabled")
        info.pack(fill="x", pady=8)
    ttk.Label(body, text="적용하면 대조용 이미지가 이 PC에 저장됩니다. 문자와 배치를 각각 확인하세요.").pack(anchor="w", pady=(8, 6))
    accepted = []

    def accept():
        accepted.append(True)
        dialog.destroy()

    def compare():
        changed=ai_compare.review(dialog,image,label,items)
        if changed is None:
            return
        ai_hri.bind(image, label, changed)
        draft.elements=changed
        pending,local=ai_compare.pending(changed)
        manual=sum(e.get("ai_code_status")=="manual" for e in changed)
        draft.notices=[f"수동 연결 {manual}개 · 미연결 후보 {len(pending)}개 · 단독 판독 {len(local)}개. 값과 배치를 각각 확인하세요."] + [
                   n for n in draft.notices if not n.startswith(("코드 중복 주의","수동 연결 ","원본에서 추가 발견한 바코드","원본에서 해독하지 못한 바코드"))]
        accepted.append(None)
        dialog.destroy()

    ttk.Button(body, text="취소", command=dialog.destroy).pack(side="left")
    if draft.geometry and draft.geometry.get("claims"):
        ttk.Button(body,text="자동 연결 진단",command=lambda:ai_compare.diagnostics(dialog,draft.geometry)).pack(side="left",padx=5)
    if all(ai_compare.pending(items)):
        ttk.Button(body,text="바코드 위치 대조",command=compare).pack(side="left")
    def restore():
        result = ai_proof.show(dialog, image, label, items, app.base_dir)
        if result is not None:
            draft.elements = result
            accepted.append(None)
            dialog.destroy()

    ttk.Button(body, text="원본·초안 비교", command=restore).pack(side="left", padx=4)
    billed = draft.source=="Gemini" and getattr(type(app),"_credit_mode",False)
    ttk.Button(body, text="적용 · 1회 사용" if billed else "초안 적용", command=accept, style="Primary.TButton").pack(side="right")
    dialog.bind("<Escape>", lambda e: dialog.destroy())
    app.wait_window(dialog)
    return accepted[0] if accepted else False


def start_import(app):
    from . import label_designer_app as host
    if app.__dict__.get("_active_background_job"):
        messagebox.showinfo("사진 도안 변환", "현재 작업이 끝난 뒤 다시 시도하세요.", parent=app)
        return
    reference = app._selected_or_latest_design_reference()
    if reference is None:
        if not app._add_image_template_from_dialog():
            return
        reference = app._selected_or_latest_design_reference()
    if reference is None:
        return
    path = app._element_image_path(reference)
    if path is None:
        messagebox.showerror("사진 도안 변환", "참고 사진을 찾을 수 없습니다.", parent=app)
        return
    signature = app._current_payload_signature()
    label = deepcopy(app.template["label"])
    selected = app.__dict__.get("_ocr_language_label", host.DEFAULT_OCR_LABEL)
    language = host.OCR_LANGUAGE_OPTIONS.get(selected, host.DEFAULT_OCR_LANGUAGE)
    try:
        original = host._design_image_on_white(host._open_design_image(path))
        selection = _prepare(app, original, label)
    except (ValueError, OSError, Image.DecompressionBombError):
        messagebox.showwarning("사진 도안 변환", "원본 이미지와 라벨 크기를 확인하세요.", parent=app)
        return
    if selection is None:
        return
    image, approved = selection
    session = app.__dict__.get("_gemini_session") if approved else None
    if approved and getattr(type(app), "_relay_mode", False):
        from .ai_relay import Relay
        if not isinstance(session, Relay):
            approved, session = False, None
    base_dir = Path(app.base_dir)

    def local(im, sheet):
        token = host._OCR_LANGUAGE.set(language)
        try:
            from .ai_local import recognize
            return recognize(im, sheet, base_dir=base_dir)
        finally:
            host._OCR_LANGUAGE.reset(token)

    credit = approved and getattr(type(app), "_credit_mode", False)
    if credit:
        from dataclasses import replace
        from uuid import uuid4
        session = replace(session, job=uuid4().hex)

    def worker():
        try:
            result = analyze(image, label, allow_cloud=approved, local_ocr=local, connection=session)
        except Exception:
            if credit:
                _release(session)
            raise
        if credit and result.source != "Gemini":
            _release(session)
        return result

    def apply(draft):
        paid = credit and draft.source == "Gemini"
        accepted = False
        try:
            if signature != app._current_payload_signature():
                app.status_var.set("분석 중 문서가 변경되어 초안을 적용하지 않았습니다.")
                return
            draft.elements = [host._normalize_element(e) for e in draft.elements]
            accepted = _confirm(app, image, label, draft)
        finally:
            if paid and not accepted:
                _settle(app, session, False)
        if accepted:
            if paid:
                _guarded_apply(app, session, lambda: install(draft))
            elif install(draft):
                app.status_var.set(f"{draft.source} 초안 적용 · 인식 값과 배치를 각각 확인하세요.")

    def install(draft):
        current = next((e for e in app.elements if e.get("id") == reference["id"]), None)
        if current is None or signature != app._current_payload_signature():
            app.status_var.set("원본이 변경되어 결과를 적용하지 않았습니다.")
            return False
        from .ai_restore import persist
        try:
            relative, prepared = persist(base_dir, image, draft.elements)
        except (OSError, ValueError):
            messagebox.showerror("초안 적용", "사진 저장 실패 · 저장 공간과 폴더 권한을 확인하세요.", parent=app)
            return
        if not prepared:
            return False
        app._record_history()
        original = app.elements
        selected = app.__dict__.get("selected_id")
        try:
            app._apply_generated_design_template(dict(current, image_path=relative), prepared)
        except Exception:
            # The editor replaces its list before redrawing. Undo that replacement on failure.
            if app.elements is not original:
                app.elements = original
                app.selected_id = selected
                app.load_selected_properties()
                app.redraw()
            raise
        return True

    if app.__dict__.get("_active_background_job") is not None:
        app.status_var.set("현재 작업이 끝난 뒤 다시 시도하세요.")
        return
    app._start_background_job("사진 도안 분석", worker, apply)
    if credit:
        running = app.__dict__.get("_active_background_job")
        if running is not None:
            running["release_credit"] = lambda: _settle(app,session,False)


def _guarded_apply(app, session, install):
    from .ai_outbox import Outbox, settle
    from .ai_gemini import GeminiUnavailable
    box = Outbox(app.base_dir, session)

    def reserve():
        try:
            box.stage(session.job)
        except GeminiUnavailable:
            _release(session)
            raise
        try:
            session.credits("arm")
        except GeminiUnavailable:
            box.decide(session.job, False)
            try:
                settle(app.base_dir, session, "cancel")
            except GeminiUnavailable:
                pass
            raise GeminiUnavailable("이용권 예약을 확인하지 못해 적용하지 않았습니다. 이용권을 조회하세요.") from None

    def finish(applied):
        try:
            box.decide(session.job, applied)
        except GeminiUnavailable:
            messagebox.showwarning("이용권 확인 필요",
                "적용 결과 기록 실패 · 운영자 확인이 필요합니다. 작업번호 " + session.job, parent=app)
            return False
        _settle(app, session, applied)
        return True

    def ready(_):
        try:
            current = app.__dict__.get("_gemini_session")
            if current is None or (current.host, current.token) != (session.host, session.token):
                app.status_var.set("이용 코드가 변경되어 적용하지 않았습니다.")
                applied = False
            else:
                applied = bool(install())
        except Exception:
            finish(False)
            raise
        if finish(applied) and applied:
            app.status_var.set("AI 초안 적용 · 인식 값과 배치를 각각 확인하세요. 이용권 확인 중입니다.")

    if app.__dict__.get("_active_background_job") is not None:
        _settle(app, session, False)
        return
    app._start_background_job("이용권 예약 확인", reserve, ready)
    running = app.__dict__.get("_active_background_job")
    if running is not None:
        # On failure reserve() already requested cancellation. Only finish a live review.
        def cancelled():
            try:
                if (session.job, "review") in box.pending():
                    finish(False)
            except GeminiUnavailable as exc:
                app.status_var.set(str(exc))
        running["release_credit"] = cancelled


def _release(session):
    from .ai_gemini import GeminiUnavailable
    try:
        session.credits("cancel")
    except GeminiUnavailable:
        pass  # Lost connection or already released. The server expires unused holds.


def _settle(app, session, applied):
    from threading import Thread
    from queue import SimpleQueue
    from .ai_gemini import GeminiUnavailable
    from .ai_outbox import settle
    folder = app.base_dir
    results = SimpleQueue()

    def submit():
        try:
            data = settle(folder, session, "commit" if applied else "cancel")
            results.put(f"AI 변환 1회 사용 · 남은 이용권 {data['available']}회" if applied else None)
        except GeminiUnavailable as exc:
            results.put(str(exc))

    def poll():
        if results.empty():
            app.after(100,poll)
        else:
            notice = results.get()
            current = app.__dict__.get("_gemini_session")
            if notice and current and (current.host, current.token) == (session.host, session.token):
                app.status_var.set(notice)

    Thread(target=submit,daemon=True).start()
    app.after(100,poll)


def _offer_text(offers):
    if not isinstance(offers, list) or not 1 <= len(offers) <= 4:
        return ""
    choices = []
    for pair in offers:
        if (not isinstance(pair, list) or len(pair) != 2 or
                not all(type(n) is int and 0 < n <= 99999999 for n in pair)):
            return ""
        choices.append(f"{pair[0]:,}회   {pair[1]:,}원")
    return "시험용 충전 안내  ·  결제 기능은 준비 중입니다.\n" + "     |     ".join(choices)


def show_credits(app):
    from .ai_relay import Relay
    session = app.__dict__.get("_gemini_session")
    if not isinstance(session,Relay):
        messagebox.showinfo("AI 이용권", "무료 편집·저장·출력과 로컬 OCR에는 이용권이 필요 없습니다.\n"
            "파일 → AI 이용 코드에서 로그인한 뒤 잔여 횟수를 확인하세요.",parent=app)
        return

    from .ai_outbox import reconcile
    folder = app.base_dir

    def display(info):
        if app.__dict__.get("_gemini_session") is not session:
            return
        note = (f"이 PC의 미확정 작업 {info['pending']}건 · 운영자 확인이 필요합니다.\n첫 작업번호 {info['pending_job']}" if info["pending"]
                else "초안 적용 전 예약은 15분 뒤 해제됩니다. 적용 중인 건은 확인 후 정산합니다.")
        offers = _offer_text(info.get("offers"))
        messagebox.showinfo("AI 이용권", f"사용 가능 {info['available']}회   ·   처리 중 {info['held']}회\n"
            f"누적 지급 {info['total']}회   ·   사용 {info['spent']}회\n\n"
            "AI 초안을 적용하면 1회 사용합니다. 미리보기 취소와 로컬 OCR은 무료입니다.\n"
            + note + ("\n\n" + offers if offers else ""), parent=app)
    app._start_background_job("이용권 확인", lambda: reconcile(folder, session), display)
