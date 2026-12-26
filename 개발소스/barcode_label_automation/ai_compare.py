"""Operator-assisted pairing. Only an explicit choice can attach an orphan claim."""
from __future__ import annotations
from copy import deepcopy

from . import ai_review, ai_geometry
from .ai_import import _crosscheck_hri

def pending(elements):
    symbols = [e for e in elements if e.get("type") in ai_review.CODES and e.get("ai_import")]
    def order(e):
        return e["y"],e["x"]
    claims = sorted([e for e in symbols if e.get("ai_code_status")=="unread"
                     and e.get("review_source")=="ocr_estimate"],key=order)
    reads = sorted([e for e in symbols if e.get("ai_code_status")=="local_only"
                    and e.get("review_source")=="code_read" and not e.get("group_id")],key=order)
    return claims, reads


def attach(elements, claim_id, read_id):
    """Produce a new unconfirmed draft; retain the local value, geometry and identity."""
    updated=deepcopy(elements)
    claims,reads=pending(updated)
    def get(items,key):
        found=[e for e in items if e.get("id")==key]
        if not key or len(found)!=1 or sum(e.get('id')==key for e in updated)!=1:
            raise ValueError("이미 연결됐거나 사용할 수 없는 코드입니다.")
        return found[0]
    a=get(claims,claim_id)
    b=get(reads,read_id)
    ai_review._check_symbol(b)
    group=a.get("group_id")
    if group and any(e is not a and e.get("group_id")==group and e.get("type") in ai_review.CODES for e in updated):
        raise ValueError("이 그룹에는 이미 바코드가 있습니다.")
    if group:
        b["group_id"]=group
    b.update(role=a.get("role","other"),part="symbol",ai_code_status="manual",
             ai_claim={"barcode_type":a.get("barcode_type","unknown"),"text":a.get("text","")})
    updated.remove(a)
    for e in updated:
        if e is b or (group and e.get("group_id")==group):
            e["review_confirmed"]=False
            e.pop("ai_value_stamp",None)
        e.pop("layout_review",None)
    _crosscheck_hri(updated,[])
    return updated


def diagnostics(parent, trace, title="위치 분석", heading=""):
    import tkinter as tk
    from tkinter import ttk
    from .ui_style import classic_dialog_window
    win=tk.Toplevel(parent)
    classic_dialog_window(win)
    win.title(title)
    win.transient(parent)
    body=ttk.Frame(win,padding=15)
    body.pack(fill="both",expand=True)
    if heading:
        ttk.Label(body,text=heading,justify="left",wraplength=570).pack(anchor="w",pady=(0,10))
    ttk.Label(body,text="자동 연결 시점의 위치 기록   ·   코드 값과 사진은 포함하지 않습니다.").pack(anchor="w")
    frm=ttk.Frame(body)
    frm.pack(fill="both",expand=True,pady=(6,12))
    output=tk.Text(frm,wrap="word",width=68,height=max(6,min(17,(win.winfo_screenheight()-420)//20)),
                   borderwidth=1,padx=6,pady=6)
    scroll=ttk.Scrollbar(frm,command=output.yview)
    output.configure(yscrollcommand=scroll.set)
    output.insert("1.0",ai_geometry.report(trace))
    output.configure(state="disabled")
    scroll.pack(side="right",fill="y")
    output.pack(fill="both",expand=True)
    ttk.Button(body,text="닫기",command=win.destroy).pack(side="right")
    win.bind("<Escape>",lambda _:win.destroy())
    previous=parent.grab_current()
    win.grab_set()
    win.wait_window()
    if previous and previous.winfo_exists():
        previous.grab_set()


def review(parent,image,label,elements):
    import tkinter as tk
    from tkinter import ttk,messagebox
    from PIL import ImageTk, ImageOps, Image
    from .ui_style import classic_dialog_window
    win=tk.Toplevel(parent)
    classic_dialog_window(win)
    win.title("바코드 위치 대조")
    win.transient(parent)
    body=ttk.Frame(win,padding=14)
    body.pack(fill="both",expand=True)
    ttk.Label(body,text="사진에서 같은 항목인 두 행을 선택하세요.",style="Title.TLabel").pack(anchor="w")
    ttk.Label(body,text="그룹은 왼쪽 후보에서 가져옵니다. 코드의 위치·종류·값은 오른쪽 판독을 유지합니다.").pack(anchor="w",pady=(2,4))
    w=max(400,min(730,win.winfo_screenwidth()-100))
    h=max(140,min(355,win.winfo_screenheight()-360))
    preview=ImageOps.contain(image,(w,h),Image.Resampling.LANCZOS)
    canvas=tk.Canvas(body,width=preview.width,height=preview.height,highlightthickness=0)
    canvas.pack(pady=5)
    canvas.img=ImageTk.PhotoImage(preview,master=win)
    canvas.create_image(0,0,anchor="nw",image=canvas.img)
    row=ttk.Frame(body)
    row.pack(fill="both",expand=True)
    lists=[]
    colors=("#1f5fc4","#007851")
    for i,caption in enumerate(("미확정 후보","단독 판독")):
        box=ttk.Frame(row,padding=(3,1))
        box.pack(side="left",fill="both",expand=True)
        ttk.Label(box,text=caption,foreground=colors[i]).pack(anchor="w")
        lb=tk.Listbox(box,exportselection=False,width=38,height=5,selectbackground=colors[i])
        vert=ttk.Scrollbar(box,command=lb.yview)
        lb.configure(yscrollcommand=vert.set)
        vert.pack(side="right",fill="y")
        lb.pack(fill="both",expand=True)
        lists.append(lb)
    info=tk.StringVar(master=win)
    ttk.Label(body,textvariable=info,wraplength=w,justify="left").pack(anchor="w",pady=6)
    actions=ttk.Frame(body)
    actions.pack(fill="x")
    history=[elements]
    result=[]
    choices=[]
    def selected():
        return [items[lb.curselection()[0]] if lb.curselection() else None
                for items,lb in zip(choices,lists)]
    def display(event=None):
        canvas.delete("mark")
        pair=selected()
        for i,e in enumerate(pair):
            if e is None: continue
            sx,sy=preview.width/label["width_mm"],preview.height/label["height_mm"]
            x,y=e["x"]*sx,e["y"]*sy
            canvas.create_rectangle(x,y,x+e["width"]*sx,y+e["height"]*sy,outline=colors[i],width=3,tags="mark")
        link.configure(state="normal" if all(pair) else "disabled")
        undo.configure(state="normal" if len(history)>1 else "disabled")
        done.configure(state="normal" if len(history)>1 else "disabled")
        info.set(f"수동 연결 {len(history)-1}건    미확정 후보 {len(choices[0])}개    단독 판독 {len(choices[1])}개    적용 후 개별 검수 필요")
    def refresh():
        choices[:]=pending(history[-1])
        for lb,items in zip(lists,choices):
            lb.delete(0,"end")
            for e in items:
                text=" ".join(e.get("text","").split())[:30] or "값 없음"
                lb.insert("end",f"({e['x']:g}, {e['y']:g})  {e.get('barcode_type','?')}  {text}")
        display()
    def choose():
        a,b=selected()
        if not a or not b:return
        if not messagebox.askokcancel("위치 연결",
                 f"후보    {a.get('barcode_type','?')}   {a.get('text','')[:80]}\n판독    {b['barcode_type']}   {b['text'][:80]}\n\n"
                 "선택한 후보 한 개를 제외하고 판독 코드에 그룹을 연결합니다. 원본 위치를 확인했습니까?",parent=win):return
        try:
            history.append(attach(history[-1],a["id"],b["id"]))
        except ValueError as e:
            messagebox.showwarning("위치 연결",str(e),parent=win)
        refresh()
    def finish():
        result.append(history[-1])
        win.destroy()
    def back():
        if len(history)>1:
            history.pop()
            refresh()
    for lb in lists:
        lb.bind("<<ListboxSelect>>",display)
    link=ttk.Button(actions,text="선택한 두 행 연결",command=choose)
    link.pack(side="left")
    undo=ttk.Button(actions,text="되돌리기",command=back)
    undo.pack(side="left",padx=6)
    done=ttk.Button(actions,text="미리보기에 반영",command=finish,style="Primary.TButton")
    done.pack(side="right")
    ttk.Button(actions,text="취소",command=win.destroy).pack(side="right",padx=6)
    refresh()
    win.bind("<Escape>",lambda _:win.destroy())
    win.grab_set()
    win.wait_window()
    if parent.winfo_exists():parent.grab_set()
    return result[0] if result else None


def practice_data():
    """One deliberately misplaced claim. Only uses the bundled synthetic sheet."""
    from .ai_connection import test_sheet
    from .ai_import import analyze
    from scripts.make_ai_demo import sample
    image=test_sheet()
    label=dict(width_mm=100,height_mm=100)
    _,fixture=sample()
    first=next(e for e in fixture["elements"] if e["type"]=="barcode")
    first.update(x=4,width=18)
    return image,label,analyze(image,label,mock_response=fixture)


def practice(app):
    from tkinter import messagebox
    if app.__dict__.get("_active_background_job"):
        messagebox.showinfo("위치 대조 연습","진행 중인 분석이 끝난 뒤 다시 실행하세요.",parent=app)
        return
    try:
        image,label,draft=practice_data()
    except Exception:
        messagebox.showerror("위치 대조 연습","합성 예제나 판독 엔진을 확인하세요.",parent=app)
        return
    messagebox.showinfo("오프라인 연습",
        "첫 번째 바코드 후보가 왼쪽으로 어긋난 합성 예제입니다.\n\n"
        "왼쪽 후보와 오른쪽 판독을 각각 선택한 뒤 연결하세요.\n"
        "‘미리보기에 반영’을 누르면 연습 결과를 보여 줍니다.\n"
        "현재 문서에 반영하거나 외부로 전송하지 않습니다.",parent=app)
    changed=review(app,image,label,draft.elements)
    if changed is not None:
        symbols=[e for e in changed if e.get("type") in ai_review.CODES]
        manual=sum(e.get("ai_code_status")=="manual" for e in symbols)
        messagebox.showinfo("위치 대조 연습 결과",
            f"코드 개체 8개 → {len(symbols)}개  ·  사용자 연결 {manual}건\n"
            "위치와 값은 로컬 판독을 유지했습니다. 실제 작업에서는 개별 검수가 필요합니다.\n"
            "연습을 종료했습니다. 현재 문서는 그대로입니다.",parent=app)
