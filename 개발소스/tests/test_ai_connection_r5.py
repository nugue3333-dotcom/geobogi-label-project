from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError
import base64
import json
from PIL import Image
import pytest
from barcode_label_automation import ai_connection as link, ai_gemini as api, ai_import

TEST_KEY = "example-key-local-check"

def transport(monkeypatch,send):
    monkeypatch.setattr(api.request, "build_opener", lambda redirect:SimpleNamespace(open=send))

def answer(body):
    return BytesIO(json.dumps({"candidates":[{"finishReason":"STOP","content":{"parts":[
        {"text":"hidden","thought":True},{"text":json.dumps(body)}]}}],
        "usageMetadata":{"totalTokenCount":108,"private":"do not display"}}).encode())

def schema():
    return {"version":1,"label":{"width_mm":100,"height_mm":100},
            "elements":[dict(type="text",text="EXAMPLE",x=5,y=5,width=20,height=4,
                             role="model",part="title",confidence=.95)]}

def test_single_use_and_no_leak(monkeypatch):
    messages=[]
    monkeypatch.delenv("GEMINI_API_KEY",raising=False)
    def send(req,timeout):
        messages.append(req.full_url)
        assert req.full_url==api.ENDPOINT+api.DEFAULT_MODEL+":generateContent"
        assert {k.lower():v for k,v in req.header_items()}["x-goog-api-key"]==TEST_KEY
        assert TEST_KEY.encode() not in req.data
        obj=json.loads(req.data)
        image=base64.b64decode(obj["contents"][0]["parts"][1]["inlineData"]["data"])
        assert Image.open(BytesIO(image)).size==(1600,1600)
        return answer(schema())
    transport(monkeypatch,send)
    session=link.Session(TEST_KEY)
    assert TEST_KEY not in repr(session)
    with pytest.raises(PermissionError):
        link.probe(session)
    assert not messages
    res=link.probe(session,approved=True)
    assert len(messages)==1 and res["tokens"]==108 and res["verified"]==7 and res["remote"]==0
    assert "대조" in link.describe(res) and "private" not in link.describe(res)
    assert TEST_KEY not in json.dumps(res)

@pytest.mark.parametrize("status",[400,401,403,404,429,503])
def test_probe_no_fallback_no_replay(monkeypatch,status):
    calls=[]
    def send(req,timeout):
        calls.append(1)
        raise HTTPError(req.full_url,status,"sensitive",{},BytesIO(b"secret"))
    transport(monkeypatch,send)
    with pytest.raises(api.GeminiUnavailable) as issue:
        link.probe(link.Session(TEST_KEY),approved=True)
    assert str(status) in str(issue.value) and len(calls)==1
    assert not any(s in str(issue.value) for s in (TEST_KEY,"sensitive","secret"))

def test_wrong_geometry_rejected(monkeypatch):
    doc=schema()
    doc["label"]["height_mm"]=77
    transport(monkeypatch,lambda req,timeout:answer(doc))
    with pytest.raises(api.GeminiUnavailable):
        link.probe(link.Session(TEST_KEY),approved=True)

def test_changed_sample_never_sent(tmp_path,monkeypatch):
    trial=tmp_path/"test.png"
    Image.new("RGB",(20,20)).save(trial)
    monkeypatch.setattr(link,"SAMPLE",trial)
    transport(monkeypatch,lambda *a,**k:pytest.fail("unexpected send"))
    with pytest.raises(api.GeminiUnavailable):
        link.probe(link.Session(TEST_KEY),approved=True)

@pytest.mark.parametrize("secret,model",[("","gemini-model"),("invalid\nfield","gemini-model"),("key","other"),
                                         ("key","gemini-wrong/endpoint")])
def test_invalid_config_rejected(secret,model):
    with pytest.raises(api.GeminiUnavailable):
        link.Session(secret,model)

def test_photo_path_uses_session_only_when_approved(monkeypatch):
    calls=[]
    def send(req,timeout):
        calls.append(req.full_url)
        assert req.get_header("X-goog-api-key")==TEST_KEY
        return answer(schema())
    transport(monkeypatch,send)
    opts=dict(connection=link.Session(TEST_KEY),local_ocr=lambda *_:schema()["elements"])
    im=Image.new("RGB",(500,500),"white")
    assert ai_import.analyze(im,schema()["label"],**opts).source=="로컬 OCR" and not calls
    assert ai_import.analyze(im,schema()["label"],allow_cloud=True,**opts).source=="Gemini"
    assert len(calls)==1


def test_photo_rejects_wrong_geometry_and_falls_back(monkeypatch):
    doc = schema()
    doc["label"]["width_mm"] = 110
    transport(monkeypatch,lambda req,timeout:answer(doc))
    local = dict(schema()["elements"][0],text="LOCAL")
    result = ai_import.analyze(Image.new("RGB",(500,500),"white"),schema()["label"],
        connection=link.Session(TEST_KEY),allow_cloud=True,local_ocr=lambda *_:[local])
    assert result.source == "로컬 OCR"
    assert result.elements[0]["text"] == "LOCAL"


@pytest.mark.parametrize("failure",[TimeoutError("private"),api.error.URLError(TimeoutError("private"))])
def test_timeout_no_silent_resubmission(monkeypatch,failure):
    calls=[]
    def send(req,timeout):
        calls.append((req.full_url,timeout))
        raise failure
    transport(monkeypatch,send)
    chosen="gemini-3.5-flash-lite"
    assert chosen in api.MODEL_OPTIONS and api.DEFAULT_MODEL in api.MODEL_OPTIONS
    with pytest.raises(api.GeminiUnavailable) as issue:
        link.probe(link.Session(TEST_KEY,chosen),approved=True)
    assert "시간 초과" in str(issue.value) and "private" not in str(issue.value)
    assert calls==[(api.ENDPOINT+chosen+":generateContent",120)]

def test_overload_no_silent_switch(monkeypatch):
    calls=[]
    def send(req,timeout):
        calls.append(req.full_url)
        raise HTTPError(req.full_url,503,"private",{},BytesIO(b"private"))
    transport(monkeypatch,send)
    with pytest.raises(api.GeminiUnavailable) as issue:
        link.probe(link.Session(TEST_KEY),approved=True)
    assert "다른 모델" in str(issue.value) and "private" not in str(issue.value)
    assert calls==[api.ENDPOINT+api.DEFAULT_MODEL+":generateContent"]

def test_seven_disjoint_candidates_are_not_seven_links(monkeypatch):
    doc=schema()
    for i in range(7):
        doc["elements"].append(dict(type="barcode",x=2,y=10+12*i,width=11,height=5,
                                    text="000123",barcode_type="code128"))
    transport(monkeypatch,lambda req,timeout:answer(doc))
    session=link.Session(TEST_KEY)
    result=link.probe(session,approved=True)
    assert result["remote"]==result["verified"]==result["local_only"]==result["pending"]==7
    assert result["paired"]==result["matched"]==0
    assert "중복" in link.describe(result) and "위치 연결 0/7" in link.describe(result)
    draft=ai_import.analyze(link.test_sheet(),doc["label"],connection=session,allow_cloud=True)
    assert "중복" in draft.notices[0]
    assert not any(e.get("review_confirmed") for e in draft.elements)

def test_matched_and_corrected_are_both_links(monkeypatch):
    doc=schema()
    doc["elements"].extend([
        dict(type="barcode",x=32,y=9,width=57,height=7,text="R4-100",barcode_type="code128"),
        dict(type="barcode",x=32,y=21,width=57,height=7,text="0000",barcode_type="code128")
    ])
    transport(monkeypatch,lambda req,timeout:answer(doc))
    result=link.probe(link.Session(TEST_KEY),approved=True)
    assert result["paired"]==2 and result["matched"]==1 and result["local_only"]==5
    assert result["verified"]==7 and result["pending"]==0
