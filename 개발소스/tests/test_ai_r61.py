"""No network, provider key, customer content or printer required."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import secrets
import sqlite3
from types import SimpleNamespace

import pytest

from barcode_label_automation import ai_gemini
from scripts import relay_admin as admin, relay_service as service
from scripts.relay_cost import KST, Meter, estimate


def usage():
    return dict(promptTokenCount=1200, cachedContentTokenCount=200, candidatesTokenCount=300,
                thoughtsTokenCount=100, totalTokenCount=1600)


def reply(counts, *, stop="STOP", payload=None):
    draft = {"version":1,"label":{"width_mm":100,"height_mm":100},
             "elements":[{"type":"text","text":"NEVER_STORE"}]}
    return BytesIO(json.dumps(dict(usageMetadata=counts,candidates=[dict(finishReason=stop,
        content=dict(parts=[dict(text=payload or json.dumps(draft))]))])).encode())


def meter(tmp_path, budget="0.10"):
    return Meter(tmp_path/"meter.db", 100, 100, 100, budget=budget)


def test_estimate():
    assert estimate(usage()) == (1200,200,300,100,855000)
    assert estimate({"promptTokenCount":4,"candidatesTokenCount":2,"totalTokenCount":6})[-1]==4000


@pytest.mark.parametrize("change", [dict(totalTokenCount=2),dict(promptTokenCount=True),
    dict(candidatesTokenCount=-1),dict(cachedContentTokenCount=1201), dict(thoughtsTokenCount=1.5),
    dict(toolUsePromptTokenCount=1),dict(thoughtsTokenCount=None)])
def test_unaccounted_counts(change):
    assert estimate({**usage(),**change}) is None


@pytest.mark.parametrize("budget", ["0","1e4","-1","0.01","NaN","0.0999999999","inf"])
def test_fail_closed_budget(tmp_path,budget):
    with pytest.raises(ValueError):
        meter(tmp_path,budget)


def test_atomic_global_budget(tmp_path):
    m=meter(tmp_path)
    with ThreadPoolExecutor(max_workers=8) as pool:
        tickets=list(pool.map(m.reserve,["a","b","c","d"]*5))
    a,b=[n for n in tickets if n]
    assert m.report()["pending"]==2 and m.report()["global_available_usd"]=="0.000000000"
    m.settle(a,usage(),True)
    with pytest.raises(ValueError):
        m.settle(a,usage(),True)
    m.settle(b,{},False)
    assert m.report()["reserved_usd"]=="0.050000000"
    assert m.report()["global_available_usd"]=="0.049145000"
    assert not meter(tmp_path).reserve("another")
    assert m.report()["calls"]==2


def test_legacy_month_and_restart(tmp_path):
    db=tmp_path/"meter.db"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE usage(account TEXT,period TEXT,calls INTEGER,PRIMARY KEY(account,period))")
        con.execute("INSERT INTO usage VALUES('*','2026-12',1)")
    m=meter(tmp_path)
    now=datetime(2026,12,31,23,59,tzinfo=KST)
    a=m.reserve("a",now)
    assert not m.reserve("b",now)
    assert m.reserve("a",now+timedelta(minutes=1))
    meter(tmp_path).settle(a,usage(),False)
    s=m.report("2026-12")
    assert s["legacy"]==1 and s["unknown"]==1 and s["error"]==1
    assert s["estimate_usd"]=="0.000855000" and s["reserved_usd"]=="0.050000000"
    assert m.report("2027-01")["pending"]==1
    assert m.report("2026-12","a")["global_available_usd"]==s["global_available_usd"]


def test_actual_above_hold_recorded(tmp_path):
    m=meter(tmp_path,"0.05")
    m.settle(m.reserve("a"),{"promptTokenCount":300000,"candidatesTokenCount":1,"totalTokenCount":300001},True)
    assert m.report()["estimate_usd"]=="0.075001500"
    assert m.report()["global_available_usd"]=="0.000000000" and not m.reserve("b")


@pytest.mark.parametrize("fault",["normal","stop","timeout","malformed","short","no_counts","bad_counts"])
def test_upstream_metadata_and_single_request(tmp_path,monkeypatch,fault):
    calls=[]
    def send(req,timeout):
        calls.append(req.full_url)
        if fault=="timeout":
            raise TimeoutError("PRIVATE")
        if fault=="no_counts":
            return reply({})
        if fault=="bad_counts":
            return reply({**usage(),"cachedContentTokenCount":False})
        if fault=="short":
            return BytesIO(b"{")
        return reply(usage(),stop="MAX_TOKENS" if fault=="stop" else "STOP",
                     payload="{" if fault=="malformed" else None)
    monkeypatch.setattr(ai_gemini.request,"build_opener",lambda *_:SimpleNamespace(open=send))
    path=tmp_path/"private.db"
    result=admin.probe("unit-test-only",path)
    assert result["http"]==(200 if fault in ("normal","no_counts","bad_counts") else 502)
    assert result["calls"]==1 and len(calls)==1
    assert result["measured"]==int(fault in ("normal","stop","malformed"))
    assert result["unknown"]==1-result["measured"]
    for secret in (b"NEVER_STORE",b"unit-test-only",b"PNG",b"PRIVATE",b"clt_"):
        assert secret not in path.read_bytes()


def test_cli_approval_and_config(tmp_path,monkeypatch,capsys):
    monkeypatch.setattr(ai_gemini,"call_gemini",lambda *_a,**_k:pytest.fail("no live call"))
    with pytest.raises(SystemExit):
        admin.main(["probe"])
    token="clt_"+secrets.token_urlsafe(32)
    for key,val in dict(CL_RELAY_DB=str(tmp_path/"meter.db"),CL_DAILY="10",CL_MONTHLY="20",
                        CL_TOTAL_MONTHLY="25",GEMINI_API_KEY="unit-test-only",
                        CL_RELAY_CLIENTS=json.dumps({sha256(token.encode()).hexdigest():"test"})).items():
        monkeypatch.setenv(key,val)
    monkeypatch.delenv("CL_BUDGET_USD",raising=False)
    assert admin.main(["check"])==2
    monkeypatch.setenv("CL_BUDGET_USD","1")
    assert admin.main(["check"])==admin.main(["report"])==0
    out=capsys.readouterr()
    assert "unit-test-only" not in str(out) and token not in str(out)


def test_failed_settlement_keeps_hold(tmp_path,monkeypatch):
    m=meter(tmp_path,"0.05")
    token="clt_"+secrets.token_urlsafe(32)
    def lost(*args):
        raise sqlite3.OperationalError("private")
    monkeypatch.setattr(m,"settle",lost)
    app=service.create_service(key="unit-test",clients={sha256(token.encode()).hexdigest():"user"},
        meter=m,generate=lambda *_a,**_kw:dict(version=1,label=dict(width_mm=100,height_mm=100),elements=[]))
    assert admin.request_once(app,token)[0]==503
    assert admin.request_once(app,token)[0]==429
    assert m.report()["pending"]==1 and m.report()["calls"]==1


def test_loopback_tls_with_real_client(tmp_path,monkeypatch):
    """Test certificate verification and bearer transport over loopback. No outside requests."""
    import shutil
    import ssl
    import subprocess
    from threading import Thread
    from urllib import request
    from wsgiref.simple_server import make_server, WSGIRequestHandler
    from barcode_label_automation import ai_relay
    if not shutil.which("openssl"):
        pytest.skip("TLS fixture requires OpenSSL")
    cert, private = tmp_path/"server.pem", tmp_path/"private.pem"
    subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509","-days","1",
                    "-subj","/CN=localhost","-addext","subjectAltName=DNS:localhost",
                    "-keyout",str(private),"-out",str(cert)],check=True,capture_output=True)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert,private)
    client=ssl.create_default_context(cafile=str(cert))
    token="clt_"+secrets.token_urlsafe(32)
    m=meter(tmp_path)
    sent=[]
    def fake(image,w,h,**kwargs):
        assert kwargs["approved"] and kwargs["single_request"] and image.size==(1600,1600)
        kwargs["usage"].update(usage())
        sent.append(1)
        return dict(version=1,label=dict(width_mm=w,height_mm=h),elements=[dict(type="text",text="EXAMPLE")])
    monkeypatch.setattr(ai_gemini,"call_gemini",fake)
    class Silent(WSGIRequestHandler):
        def log_message(self,*args):
            pass
    app=service.create_service(key="test",clients={sha256(token.encode()).hexdigest():"tester"},meter=m)
    with make_server("127.0.0.1",0,app,handler_class=Silent) as server:
        server.socket=context.wrap_socket(server.socket,server_side=True)
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            # Map only the test origin to the server's ephemeral loopback port.
            real=request.build_opener
            def opener(redirect):
                base=real(request.ProxyHandler({}),request.HTTPSHandler(context=client),redirect)
                def send(req,timeout):
                    assert req.full_url=="https://relay.example/v1/label"
                    req.full_url="https://localhost:"+str(server.server_port)+ai_relay.ROUTE
                    return base.open(req,timeout=5)
                return SimpleNamespace(open=send)
            monkeypatch.setattr(request,"build_opener",opener)
            monkeypatch.setenv("CL_RELAY_ORIGIN","https://relay.example")
            monkeypatch.setenv("CL_PROBE_TOKEN","clt_"+secrets.token_urlsafe(32))
            assert admin.main(["https-probe","--approve-one-call"])==2 and not sent
            monkeypatch.setenv("CL_PROBE_TOKEN",token)
            assert admin.main(["https-probe","--approve-one-call"])==0 and len(sent)==1
            assert m.report()["estimate_usd"]=="0.000855000"
        finally:
            server.shutdown()
            thread.join(5)


def test_operator_cancel_and_private_http_status(monkeypatch,capsys):
    from urllib.error import HTTPError
    calls=[]
    def send(req, timeout):
        calls.append(req.full_url)
        raise HTTPError(req.full_url,403,"PRIVATE",{},BytesIO(b"PRIVATE"))
    monkeypatch.setattr(ai_gemini.request,"build_opener",lambda *_:SimpleNamespace(open=send))
    monkeypatch.setenv("GEMINI_API_KEY","unit-test-only")
    monkeypatch.setattr("builtins.input",lambda *_:"N")
    assert admin.main(["interactive"])==0 and not calls
    monkeypatch.setattr("builtins.input",lambda *_:"Y")
    assert admin.main(["interactive"])==1 and len(calls)==1
    result=capsys.readouterr()
    assert "403" in result.out and "PRIVATE" not in str(result) and "unit-test-only" not in str(result)
