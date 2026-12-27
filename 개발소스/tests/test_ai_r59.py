"""In-process HTTPS adapter and WSGI tests. No sockets, external keys or print I/O."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
import secrets
from types import SimpleNamespace
from urllib.error import HTTPError

from PIL import Image
import pytest

from barcode_label_automation import ai_relay as relay, ai_import, ai_gemini
from scripts import relay_service as server

TOKEN = "clt_" + secrets.token_urlsafe(32)
HOST = "https://lab.example"
KEY = "test-only"
CLIENTS = {sha256(TOKEN.encode()).hexdigest(): "account_1"}


def env():
    b = BytesIO()
    Image.new("RGB", (100,100), "white").save(b, "PNG")
    return {"PATH_INFO":relay.ROUTE, "REQUEST_METHOD":"POST", "HTTP_AUTHORIZATION":"Bearer "+TOKEN,
            "HTTP_X_IMAGE_CONSENT":"yes", "CONTENT_TYPE":"image/png", "CONTENT_LENGTH":str(b.tell()),
            "HTTP_X_LABEL_WIDTH":"100", "HTTP_X_LABEL_HEIGHT":"100", "wsgi.input":BytesIO(b.getvalue())}


def post(app, args):
    received=[]
    body=b"".join(app(args, lambda s,h:received.append((s,dict(h)))))
    assert received[0][1]["Cache-Control"]=="no-store"
    return int(received[0][0].split()[0]),body


def response(image,w,h,**kwargs):
    assert kwargs == dict(approved=True,api_key=KEY,model_id=ai_gemini.DEFAULT_MODEL,single_request=True)
    assert not image.info
    return {"version":1,"label":{"width_mm":w,"height_mm":h},
            "elements":[dict(type="text",text="EXAMPLE",x=5,y=5,width=20,height=4,
                             role="model",part="title",confidence=.95)]}


def service(tmp_path, send=response, limit=1):
    return server.create_service(key=KEY, clients=CLIENTS, generate=send,
                                 meter=server.Meter(tmp_path/"usage.sqlite",limit,10,20))


@pytest.mark.parametrize("name,val,status",[
    ("HTTP_X_IMAGE_CONSENT","no",403),("HTTP_AUTHORIZATION","",401),
    ("HTTP_AUTHORIZATION","Bearer clt_"+"x"*43,401),("CONTENT_TYPE","text/plain",415),
    ("CONTENT_LENGTH",str(relay.LIMIT+1),413),("QUERY_STRING","bad",404),
    ("HTTP_X_LABEL_WIDTH","nan",400),("HTTP_X_LABEL_HEIGHT","301",400),
    ("REQUEST_METHOD","GET",405),("PATH_INFO","/unexpected",404),("CONTENT_LENGTH","12",400)])
def test_rejections_before_charging(tmp_path,name,val,status):
    app=service(tmp_path)
    assert post(app,{**env(),name:val})[0]==status
    assert post(app,env())[0]==200
    assert post(app,env())[0]==429


def test_no_retry_no_private_data_on_timeout(tmp_path):
    calls=[]
    def fail(*args,**kw):
        calls.append(1)
        raise TimeoutError("PRIVATE "+KEY)
    app=service(tmp_path,fail)
    status,body=post(app,env())
    assert status==502 and b"PRIVATE" not in body and KEY.encode() not in body
    assert post(service(tmp_path),env())[0]==429 and len(calls)==1
    db=(tmp_path/"usage.sqlite").read_bytes()
    assert all(x not in db for x in (TOKEN.encode(),KEY.encode(),b"PNG",b"EXAMPLE"))


def test_parallel_authorization(tmp_path):
    app=service(tmp_path,limit=3)
    with ThreadPoolExecutor(max_workers=6) as pool:
        status=list(pool.map(lambda _:post(app,env())[0],range(12)))
    assert status.count(200)==3 and status.count(429)==9


def test_periods_and_global_limit(tmp_path):
    m=server.Meter(tmp_path/"usage.sqlite",1,2,3)
    a=datetime(2026,12,29,14,59,tzinfo=timezone.utc)
    assert m.reserve("u",a) and not m.reserve("u",a)
    assert m.reserve("u",a+timedelta(minutes=1))
    assert not m.reserve("u",a+timedelta(days=2))
    assert m.reserve("v",a) and not m.reserve("w",a)
    assert m.reserve("u",a+timedelta(days=4))


@pytest.mark.parametrize("url",["http://lab.example","https://user@lab.example","https://lab.example/path","https://lab.example?x=1"])
def test_origin_validation(url):
    with pytest.raises(ValueError):
        relay.Relay(url,TOKEN)


def test_end_to_end_private_session(monkeypatch,tmp_path):
    app=service(tmp_path)
    calls=[]
    class Result(BytesIO):
        status=200
    def send(req,timeout):
        assert req.full_url==HOST+relay.ROUTE
        assert KEY.encode() not in req.data and b"PRIVATE" not in req.data
        headers={k.lower():v for k,v in req.header_items()}
        assert "x-goog-api-key" not in headers
        request=env()
        request["wsgi.input"]=BytesIO(req.data)
        request["CONTENT_LENGTH"]=str(len(req.data))
        for k in ("x-image-consent","x-label-width","x-label-height","authorization"):
            request["HTTP_"+k.upper().replace("-","_")]=headers[k]
        calls.append(1)
        status,body=post(app,request)
        if status!=200:
            raise HTTPError(req.full_url,status,"PRIVATE",{},BytesIO(body))
        return Result(body)
    monkeypatch.setattr(relay.request,"build_opener",lambda *args:SimpleNamespace(open=send))
    monkeypatch.setattr(ai_gemini,"call_gemini",lambda *a,**kw:pytest.fail("direct request"))
    session=relay.Relay(HOST,TOKEN)
    assert TOKEN not in repr(session)
    photo=Image.new("RGB",(600,600),"white")
    photo.info["comment"]="PRIVATE"
    with pytest.raises(ai_gemini.GeminiUnavailable):
        session.analyze(photo,100,100)
    local=lambda *_:[dict(type="text",text="LOCAL",x=5,y=5,width=20,height=5)]
    def run(approved):
        return ai_import.analyze(photo,dict(width_mm=100,height_mm=100),allow_cloud=approved,
                                 connection=session,local_ocr=local)
    assert run(False).source=="로컬 OCR" and not calls
    assert run(True).source=="Gemini" and len(calls)==1
    fallback=run(True)
    assert fallback.source=="로컬 OCR" and len(calls)==2
    assert "한도" in str(fallback.notices) and "PRIVATE" not in str(fallback.notices)


def test_relay_dialog_missing_config_and_disconnect(tmp_path,monkeypatch):
    from tkinter import messagebox, simpledialog
    monkeypatch.setattr(messagebox,"showinfo",lambda *a,**k:None)
    app=relay.relay_designer(SimpleNamespace,tmp_path)()
    app.status_var=SimpleNamespace(set=lambda msg:None)
    app.gemini_test_dialog()
    assert "_gemini_session" not in vars(app)
    (tmp_path/"relay_origin.txt").write_text(HOST)
    tokens=iter((TOKEN, None))
    monkeypatch.setattr(simpledialog,"askstring",lambda *a,**k:next(tokens))
    app.gemini_test_dialog()
    assert isinstance(app._gemini_session,relay.Relay)
    app.gemini_test_dialog()
    assert "_gemini_session" not in vars(app)
