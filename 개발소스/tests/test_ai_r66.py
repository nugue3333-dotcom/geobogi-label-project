"""Exercise staged editions only. All service replies and credentials are synthetic."""
from pathlib import Path
import os
import subprocess
import sys

import pytest

SOURCE = Path(__file__).resolve().parents[1]


@pytest.fixture
def operator(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE/"scripts"))
    from build_operator import stage_operator
    out = tmp_path/"operator"
    stage_operator(SOURCE, out)
    return out


def test_isolation(operator, tmp_path):
    from stage_customer import stage
    customer = tmp_path/"customer"
    stage(SOURCE, customer)
    for root, direct in ((operator, True), (customer, False)):
        pkg = root/"barcode_label_automation"
        host = (pkg/"label_designer_app.py").read_text(encoding="utf-8")
        ui = (pkg/"ai_ui.py").read_text(encoding="utf-8")
        setup = (root/"customer_setup.py").read_text(encoding="utf-8")
        assert (pkg/"operator_key.py").exists() == direct
        assert ("Gemini 키 연결" in host and "Gemini 키 연결" in ui) == direct
        assert ("_configure_photo_ai" in ui) == direct
        assert ("AI 이용 코드..." in host) != direct
        assert ("Designer-R67-Operator" in setup) == direct
        assert ("Designer-R64-RC1" in setup) != direct


COMMON = """
import os, sys, json, secrets
from io import BytesIO
from types import SimpleNamespace
sys.path.insert(0,os.getcwd())
from PIL import Image
from barcode_label_automation import ai_gemini as api, ai_import, ai_ui, operator_key as key, label_designer_app as host
assert not getattr(host.LabelDesignerApp,"_credit_mode",False)
assert not getattr(host.LabelDesignerApp,"_relay_mode",False)
secret = secrets.token_urlsafe(32)
calls=[]
mode='ok'
im=Image.new('RGB',(420,300),'white')
sheet=dict(width_mm=100,height_mm=100)
class Reply(BytesIO):
    status = 200
def respond(req, timeout):
    assert timeout>0 and secret not in req.full_url
    assert dict((k.lower(),v) for k,v in req.header_items())['x-goog-api-key']==secret
    verb=req.get_method()
    calls.append(verb)
    url=api.ENDPOINT+api.DEFAULT_MODEL
    if mode=='timeout':
        raise TimeoutError(secret)
    if verb=='GET':
        assert req.full_url==url and req.data is None
        return Reply(json.dumps(dict(name='models/'+api.DEFAULT_MODEL,
                       supportedGenerationMethods=['generateContent'] if mode=='ok' else [])).encode())
    assert verb=='POST' and req.full_url==url+':generateContent'
    assert req.data and secret.encode() not in req.data
    result=dict(version=1,label=sheet,coordinate_unit='mm',elements=[
        dict(type='text',text='00123',x=5,y=4,width=20,height=6,role='model',part='value',confidence=.99)])
    return Reply(json.dumps(dict(candidates=[dict(finishReason='STOP',
        content=dict(parts=[dict(text=json.dumps(result))]))])).encode())
def opener(handler):
    assert handler is api._NoRedirect
    return SimpleNamespace(open=respond)
api.request.build_opener=opener
def prohibit(event,args):
    if event in ('socket.connect','urllib.Request','socket.getaddrinfo'):
        raise AssertionError(event)
sys.addaudithook(prohibit)
"""


def run(out, code):
    subprocess.run([sys.executable,"-B","-X","utf8","-c",COMMON+code], cwd=out,
                   env=dict(os.environ,GEMINI_API_KEY="ambient-must-be-ignored"),check=True,timeout=60)


def test_transport_and_fallback(operator):
    run(operator, """
session=key.Session(' '+secret+' ')
assert session.key==secret and secret not in repr(session)
for bad in ('','a b','x'*257,None):
    try: key.Session(bad)
    except api.GeminiUnavailable: pass
    else: raise AssertionError('invalid input')
def convert(approved, connection):
    return ai_import.analyze(im,sheet,allow_cloud=approved,connection=connection,
        local_ocr=lambda *_:[dict(id='t1',type='text',text='0001',x=2,y=2,width=10,height=3)])
assert convert(True,None).source=='로컬 OCR' and not calls
assert convert(False,session).source=='로컬 OCR' and not calls
for mode in ('missing','timeout'):
    try: key.check_model(session)
    except api.GeminiUnavailable as exc: assert secret not in str(exc)
    else: raise AssertionError('invalid model accepted')
mode='ok'
assert key.check_model(session) and calls==['GET']*3
answer=convert(True,session)
assert answer.source=='Gemini' and answer.elements[0]['text']=='00123'
assert answer.elements[0]['review_confirmed'] is False
mode='timeout'
assert convert(True,session).source=='로컬 OCR'
assert calls==['GET']*3+['POST']*2
""")


@pytest.mark.skipif(sys.platform!='win32' and not os.environ.get('DISPLAY'), reason='Needs a Tk display')
def test_connect_inside_photo_dialog(operator):
    run(operator, """
import tkinter as tk
from tkinter import ttk
import traceback
class App(tk.Tk):
    _configure_photo_ai=host.LabelDesignerApp._configure_photo_ai
app=App()
app.status_var=tk.StringVar(master=app)
def fail(*exc):
    traceback.print_exception(*exc)
    sys.stderr.flush()
    os._exit(1)
app.report_callback_exception=fail
app.update()
def widgets(parent):
    for item in parent.winfo_children():
        yield item
        yield from widgets(item)
def find(cls,label=''):
    return next(w for w in widgets(app) if isinstance(w,cls) and (not label or w.cget('text')==label))
def button(text):
    return find(ttk.Button,text)
def disabled(w):
    return w.instate(['disabled'])
def fill():
    entry=find(ttk.Entry)
    assert entry.cget('show')=='*'
    entry.clipboard_clear()
    entry.clipboard_append(' '+secret+' ')
    button('붙여넣기').invoke()
    assert entry.get()==secret
    find(ttk.Checkbutton,'키 표시').invoke()
    assert entry.cget('show')==''
    button('연결 확인').invoke()
def exercise():
    consent=find(ttk.Checkbutton)
    ai=button('AI 변환')
    assert disabled(ai) and disabled(consent) and not disabled(button('무료 · 로컬 OCR'))
    app.after(100,fill)
    button('Gemini 키 연결').invoke()
    assert not disabled(consent) and disabled(ai) and calls==['GET']
    consent.invoke()
    assert not disabled(ai)
    button('원본 사용').invoke()
    assert disabled(ai)
    consent.invoke()
    app.after(100,lambda:button('연결 해제').invoke())
    button('연결 관리').invoke()
    assert disabled(ai) and disabled(consent) and not hasattr(app,'_gemini_session')
    app.after(100,fill)
    button('Gemini 키 연결').invoke()
    consent.invoke()
    assert not disabled(ai)
    ai.invoke()
app.after(100,exercise)
selected,approved=ai_ui._prepare(app,im,sheet)
assert approved and calls==['GET','GET']
assert ai_import.analyze(selected,sheet,allow_cloud=approved,connection=app._gemini_session).source=='Gemini'
assert calls==['GET','GET','POST']
app.destroy()
""")
