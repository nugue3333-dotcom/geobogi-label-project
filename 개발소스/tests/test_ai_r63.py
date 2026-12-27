"""Offline customer entitlements and server accounting are separate ledgers."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import json
import secrets
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib import request
from uuid import uuid4

from PIL import Image
import pytest

from scripts.relay_credits import CreditBook, Refused, PACKS, TTL
from scripts.relay_service import Meter, create_service
from barcode_label_automation.ai_relay import Relay, GeminiUnavailable
from barcode_label_automation import ai_ui, ai_restore, label_designer_app as host


@pytest.mark.parametrize("pack,units,price",[("printer",20,0),("light",10,4900),("standard",50,19900),("business",200,49900)])
def test_fulfillment_once_across_restarts(tmp_path,pack,units,price):
    assert PACKS[pack] == (units,price)
    db=tmp_path/"test.db"
    ref=uuid4().hex
    assert CreditBook(db).grant("a",pack,ref)["posted"]
    result=CreditBook(db).grant("a",pack,ref)
    assert not result["posted"] and result["available"]==units+3
    with pytest.raises(Refused):
        CreditBook(db).grant("b",pack,ref)
    assert CreditBook(db).act("b")["available"]==3


def test_atomic_last_credit(tmp_path):
    book=CreditBook(tmp_path/"test.db")
    for i in range(2):
        j=uuid4().hex
        for action in ("hold","ready","commit","commit"):
            book.act("a",action,j)
    def attempt(i):
        try:
            book.act("a","hold",uuid4().hex)
            return 200
        except Refused as e:
            return e.status
    with ThreadPoolExecutor(max_workers=6) as pool:
        codes=list(pool.map(attempt,range(12)))
    assert codes.count(200)==1 and codes.count(402)==11
    assert book.act("a")==dict(total=3,available=0,held=1,spent=2)


def test_expired_or_foreign_request_cannot_be_applied(tmp_path):
    now=[100]
    b=CreditBook(tmp_path/"test.db",lambda:now[0])
    j=uuid4().hex
    b.act("a","hold",j)
    with pytest.raises(Refused):
        b.act("a","commit",j)
    b.act("a","ready",j)
    with pytest.raises(Refused):
        b.act("b","commit",j)
    now[0]+=TTL
    with pytest.raises(Refused):
        b.act("a","commit",j)
    assert b.act("a")["available"]==3


@pytest.fixture
def relay(tmp_path,monkeypatch):
    token="clt_"+secrets.token_urlsafe(32)
    db=tmp_path/"relay.db"
    book=CreditBook(db)
    meter=Meter(db,20,20,20,budget="5")
    draft=dict(version=1,label=dict(width_mm=100,height_mm=100),
               elements=[dict(type="text",text="001234",x=1,y=2,width=22,height=6)])
    def generate(*args,**kw):
        if draft.get("error"):
            raise TimeoutError()
        return draft
    app=create_service(key="test-key",clients={sha256(token.encode()).hexdigest():"c"},
                       credits=book,meter=meter,generate=generate)
    class Response(BytesIO):
        status=200
    def send(req,timeout):
        headers={k.lower():v for k,v in req.header_items()}
        env={"PATH_INFO":req.selector,"REQUEST_METHOD":"POST","CONTENT_LENGTH":str(len(req.data)),
             "CONTENT_TYPE":headers.get("content-type"),"wsgi.input":BytesIO(req.data)}
        env.update({"HTTP_"+k.upper().replace("-","_"):v for k,v in headers.items()})
        status=[]
        data=b"".join(app(env,lambda s,h:status.append(int(s[:3]))))
        if status[0]!=200:
            raise HTTPError(req.full_url,status[0],"blocked",{},BytesIO(data))
        return Response(data)
    monkeypatch.setattr(request,"build_opener",lambda *_:SimpleNamespace(open=send))
    return Relay("https://label.example",token,uuid4().hex),meter,draft


def test_real_protocol_no_legacy_bypass_or_resend(relay):
    c,meter,_=relay
    im=Image.new("RGB",(32,32))
    for client in (replace(c,job=""),replace(c,token="clt_"+secrets.token_urlsafe(32))):
        with pytest.raises(GeminiUnavailable):
            client.analyze(im,100,100,approved=True)
    assert meter.report()["calls"]==0
    assert c.credits()["available"]==3
    c.analyze(im,100,100,approved=True)
    assert c.credits()["held"]==1
    with pytest.raises(GeminiUnavailable):
        c.analyze(im,100,100,approved=True)
    assert c.credits("cancel")["available"]==3
    with pytest.raises(GeminiUnavailable):
        c.credits("commit")
    assert meter.report()["calls"]==1
    for i in range(3):
        op=replace(c,job=uuid4().hex)
        op.analyze(im,100,100,approved=True)
        assert op.credits("commit")["spent"]==op.credits("commit")["spent"]==i+1
    with pytest.raises(GeminiUnavailable,match="이용권"):
        replace(c,job=uuid4().hex).analyze(im,100,100,approved=True)
    assert meter.report()["calls"]==4


@pytest.mark.parametrize("bad",[{"error":True},{"elements":[]},{"version":2}])
def test_provider_failure_releases_customer_hold(relay,bad):
    client,meter,draft=relay
    draft.update(bad)
    with pytest.raises(GeminiUnavailable):
        client.analyze(Image.new("RGB",(50,50)),100,100,approved=True)
    assert client.credits()["available"]==3 and meter.report()["calls"]==1


@pytest.mark.parametrize("mode",["apply","cancel","changed","save_error","apply_error","offline"])
def test_editor_debits_only_after_apply(relay,mode,tmp_path,monkeypatch):
    c,meter,_=relay
    class App(SimpleNamespace):
        _credit_mode=True
        _relay_mode=True
    ref={"id":"image"}
    image=Image.new("RGB",(100,100),"white")
    history=[]
    signatures=iter(["initial","changed" if mode=="changed" else "initial","initial"])
    def applied(*args):
        if mode=="apply_error":
            raise ValueError("editor blocked")
        history.append("applied")
    app=App(base_dir=tmp_path,template={"label":{"width_mm":100,"height_mm":100}},elements=[ref],
        _gemini_session=replace(c,job=""),_selected_or_latest_design_reference=lambda:ref,
        _element_image_path=lambda _:tmp_path/"x.png",_current_payload_signature=lambda:next(signatures),
        _record_history=lambda:None,_apply_generated_design_template=applied,
        status_var=SimpleNamespace(set=lambda _:None),_start_background_job=lambda title,worker,done:done(worker()))
    monkeypatch.setattr(host,"_open_design_image",lambda _:image)
    monkeypatch.setattr(ai_ui,"_prepare",lambda *_:(image,mode!="offline"))
    monkeypatch.setattr(ai_ui,"_confirm",lambda *_:mode!="cancel")
    monkeypatch.setattr(ai_ui.messagebox,"showerror",lambda *_a,**_k:None)
    def persist(base,pic,elements):
        if mode=="save_error":
            raise OSError("out of space")
        return "sample.png",elements
    monkeypatch.setattr(ai_restore,"persist",persist)
    if mode=="offline":
        monkeypatch.setattr(ai_ui,"analyze",lambda *a,**kw: SimpleNamespace(source="로컬 OCR",
            elements=[dict(type="text",text="001234",x=1,y=1,width=10,height=5)]))
    def settle(app,session,accepted):
        if accepted:
            assert history==["applied"]
        session.credits("commit" if accepted else "cancel")
    monkeypatch.setattr(ai_ui,"_settle",settle)
    if mode=="apply_error":
        with pytest.raises(ValueError,match="editor blocked"):
            ai_ui.start_import(app)
    else:
        ai_ui.start_import(app)
    assert c.credits()["spent"]==int(mode=="apply") and c.credits()["held"]==0
    assert meter.report()["calls"]==int(mode!="offline")
