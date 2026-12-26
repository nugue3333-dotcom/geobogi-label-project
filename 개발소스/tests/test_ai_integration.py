"""R4 host tests. Real rectification/decoding. Stubbed cloud, no transport."""
from __future__ import annotations

import base64
from copy import deepcopy
from io import BytesIO
import json
from types import SimpleNamespace
from urllib.error import HTTPError

from PIL import Image
import pytest

from barcode_label_automation import ai_gemini, ai_review, ai_ui
from barcode_label_automation.ai_import import analyze, parse_draft
from barcode_label_automation.ai_layout import approve_layout_issue, layout_issues, validate_layout
from barcode_label_automation.ai_vision import rectify
from barcode_label_automation import label_designer_app as host
from barcode_label_automation.template_output import renderer, validate_rows, render_command
from scripts.check_ai_samples import _scene

LABEL = {"width_mm": 100, "height_mm": 100}
BLANK = Image.new("RGB", (860, 860), "white")


def text(value="0012", **kw):
    return dict(dict(text=value, type="text", role="serial", part="value", group_id="s1",
                     x=8, y=5, width=24, height=7, font_size=10, confidence=.99), **kw)


def fixture(index=1, **changes):
    photo, corners, (w, h), claim, _ = _scene(index)
    sheet = {"width_mm": w, "height_mm": h}
    corrected = rectify(photo, w, h, corners)[0]
    claim.update(confidence=.99, role="serial", group_id="s1", part="symbol")
    claim.update(changes)
    return corrected, sheet, {"elements": [text("SERIAL NO.", part="title", x=1, y=1, width=20, height=4),
                                           text(claim["text"], x=24, y=1, width=40, height=4), claim]}


def app_for(tmp_path, draft, label=LABEL):
    t = host.normalize_template({"version": 1, "label": label, "elements": draft.elements})
    app = renderer(t, tmp_path)
    app.redraw = app.load_selected_properties = lambda: None
    return app


def confirm_all(app):
    return app.confirm_recognized_values({e["id"]: e["text"] for e in app._recognition_review_candidates()})


def reopen(app, tmp_path):
    path = tmp_path / "sample.cllabel"
    path.write_text(json.dumps(app.template_payload(), ensure_ascii=False), encoding="utf-8")
    return host.load_template_file(path)


def test_grouping_namespaced_no_db_and_no_trusted_metadata(tmp_path):
    first, second = [text("MODEL", group_id="g1", role="model", part="title"),
                     text("TX-00", group_id="g1", role="model", part="value", x=34)]
    first.update(field="item_name", review_confirmed=True, ai_value_stamp="x", layout_review={"s":"x"},
                 source_path="forbidden", barcode_recognition={"raw_hex":"ff"}, id="shared")
    raw = {"elements":[first, second, text("주의", group_id="", part="note", role="warning", y=22)]}
    a,b = [analyze(BLANK, LABEL, mock_response=raw) for _ in range(2)]
    app = app_for(tmp_path, a)
    e1,e2,e3 = reopen(app, tmp_path)["elements"]
    assert e1["part"] == "title" and e2["part"] == "value" and e1["role"] == "model"
    assert e1["group_id"] == e2["group_id"] != b.elements[0]["group_id"]
    assert not e1["field"] and not e1["review_confirmed"] and e1["id"] != "shared"
    assert "layout_review" not in e1 and "source_path" not in e1 and "barcode_recognition" not in e1
    assert "group_id" not in e3


def test_mixed_group_is_separated():
    items, warnings = parse_draft({"elements": [text("MODEL",role="model"),text()]}, 80, 60)
    assert warnings and all("group_id" not in e for e in items)


@pytest.mark.parametrize("change", [{"text": 12}, {"text": "{{item_name}}"}, {"x":float("nan")},
                                      {"type":"image"}, {"width":False}, {"text":"a\0b"}])
def test_bad_ai_uses_existing_ocr_without_partial_import(change, monkeypatch):
    monkeypatch.setattr(ai_gemini, "call_gemini", lambda *a,**kw: {"elements":[text(), dict(text(),**change)]})
    result = analyze(BLANK, LABEL, allow_cloud=True, local_ocr=lambda im,l: [text("offline")])
    assert result.source == "로컬 OCR" and [e["text"] for e in result.elements] == ["offline"]
    assert result.notices


def test_no_permission_and_missing_key(monkeypatch):
    monkeypatch.setattr(ai_gemini.request, "build_opener", lambda *_: pytest.fail("unexpected request"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(PermissionError):
        ai_gemini.call_gemini(BLANK, 100, 100)
    for allowed in [False,True]:
        result = analyze(BLANK, LABEL, allow_cloud=allowed, local_ocr=lambda im,l: [text()])
        assert result.source == "로컬 OCR"
        assert result.elements[0]["review_confirmed"] is False


def test_retries_request_is_in_memory_minimized_and_schema_is_consistent(monkeypatch):
    attempts, delays = [], []
    image = BLANK.copy()
    image.info["exif"] = b"EXIF SECRET"
    image.info["icc_profile"] = b"PRIVATE"
    def send(req,timeout):
        attempts.append(req)
        if len(attempts)<3:
            raise HTTPError(req.full_url, 503, "fail", {}, BytesIO(b"do-not-log"))
        answer = {"elements":[text()]}
        return BytesIO(json.dumps({"candidates":[{"finishReason":"STOP","content":{"parts":[
            {"text":"thoughts","thought":True},{"text":json.dumps(answer)}]}}]}).encode())
    monkeypatch.setenv("GEMINI_API_KEY","FAKE-SECRET")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(ai_gemini.time, "sleep", delays.append)
    monkeypatch.setattr(ai_gemini.request,"build_opener",lambda *a:SimpleNamespace(open=send))
    result=analyze(image, LABEL, allow_cloud=True)
    assert result.source == "Gemini" and delays == [1,2]
    assert attempts[0].full_url.startswith(ai_gemini.ENDPOINT) and b"FAKE-SECRET" not in attempts[0].data
    obj=json.loads(attempts[0].data)
    image_bytes=base64.b64decode(obj["contents"][0]["parts"][1]["inlineData"]["data"])
    assert not Image.open(BytesIO(image_bytes)).info
    schema=obj["generationConfig"]["responseSchema"]["properties"]["elements"]["items"]
    assert {"role","part","group_id"} <= set(schema["required"]) <= set(schema["properties"])
    assert set(schema["propertyOrdering"])==set(schema["properties"])


@pytest.mark.parametrize("code", [403, 429, 503, 400])
def test_errors_redacted_no_partial_or_unbounded_retries(code, monkeypatch):
    calls = []
    def send(req,timeout):
        calls.append(True)
        raise HTTPError(req.full_url, code, "customer", {"Retry-After":"70"}, BytesIO(b"secret"))
    monkeypatch.setenv("GEMINI_API_KEY","FAKE-SECRET")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(ai_gemini.request,"build_opener",lambda *a:SimpleNamespace(open=send))
    result=analyze(BLANK,LABEL, allow_cloud=True,local_ocr=lambda *_: [text()])
    assert len(calls)==1 and result.source=="로컬 OCR"
    assert all("secret" not in s and "customer" not in s for s in result.notices)


def test_truncated_output_cannot_produce_a_partial_template(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY","FAKE-SECRET")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    response=BytesIO(b'{"candidates":[{"finishReason":"MAX_TOKENS"}]}')
    monkeypatch.setattr(ai_gemini.request,"build_opener",lambda *_:SimpleNamespace(open=lambda *a,**kw:response))
    assert analyze(BLANK,LABEL,allow_cloud=True,local_ocr=lambda *_:[text()]).source=="로컬 OCR"


@pytest.mark.parametrize("index", [0,1,2,3,4])
def test_real_symbol_roundtrip_and_invalidated_edit(tmp_path,index):
    im,label,raw=fixture(index)
    draft=analyze(im,label,mock_response=raw)
    app=app_for(tmp_path,draft,label)
    assert len({e["group_id"] for e in app.elements}) == 1
    assert confirm_all(app)==3
    code=reopen(app,tmp_path)["elements"][2]
    assert code["ai_code_status"]=="matched" and ai_review.confirmed(code)
    assert code["text"]==raw["elements"][-1]["text"]
    ai_review.validate_value(code)
    code["text"] += "0"
    assert not ai_review.confirmed(code)
    with pytest.raises(ValueError):
        ai_review.validate_value(code)


def test_ambiguous_13_digit_not_approved_in_bulk(tmp_path):
    im,label,raw=fixture(1,barcode_type="ean13")
    app=app_for(tmp_path,analyze(im,label,mock_response=raw),label)
    code=app.elements[-1]
    assert code["ai_code_status"]=="corrected" and code["barcode_type"]=="code128"
    assert code["ai_claim"]["barcode_type"]=="ean13"
    with pytest.raises(ValueError, match="개별"):
        confirm_all(app)
    assert not any(e["review_confirmed"] for e in app.elements)
    with pytest.raises(ValueError):
        app.confirm_recognized_values({code["id"]:"new-value"},individual=True)
    app.confirm_recognized_values({code["id"]:code["text"]},individual=True)
    confirm_all(app)
    loaded=reopen(app,tmp_path)
    ai_review.validate_value(loaded["elements"][-1])
    assert not loaded["elements"][-1]["barcode_options"]["human_readable"]


def test_unread_cannot_bypass_by_confirming_or_rendering(tmp_path):
    app=app_for(tmp_path,analyze(BLANK,LABEL,mock_response={"elements":[text(type="barcode",barcode_type="unknown")]}))
    e=app.elements[0]
    with pytest.raises(ValueError,match="확정"):
        app.confirm_recognized_values({e["id"]:"0012"},individual=True)
    e["review_confirmed"]=True
    assert validate_rows(app.template_payload(),[{}],tmp_path)
    with pytest.raises(ValueError,match="확정"):
        app.render_designer_print_command(None,{},1)


def test_approval_independent_across_file_validation_and_render(tmp_path):
    items=[text("SERIAL", x=5,y=60,width=88,height=16),
           text("CE", x=8,y=73,width=12,height=6),text("N.W./G.W.", x=24,y=73,width=23,height=6),
           text("(RoHS)", x=68,y=73,width=23,height=6)]
    app=app_for(tmp_path,analyze(BLANK,LABEL,mock_response={"elements":items}))
    before=[(e["x"],e["y"]) for e in app.elements]
    confirm_all(app)
    assert len(layout_issues(app.elements))==3
    raw=reopen(app,tmp_path)
    assert "3건" in validate_rows(raw,[{}],tmp_path)[0].message
    with pytest.raises(ValueError,match="3건"):
        render_command(raw,{},SimpleNamespace(label=SimpleNamespace(dpi=203)),tmp_path,1)
    with pytest.raises(ValueError,match="3건"):
        app.render_designer_print_command(None,{},1)
    for issue in layout_issues(app.elements):
        approve_layout_issue(app.elements,issue)
    loaded=reopen(app,tmp_path)
    validate_layout(loaded["elements"])
    assert not validate_rows(loaded,[{}],tmp_path)
    assert before==[(e["x"],e["y"]) for e in loaded["elements"]]
    loaded["elements"][1]["y"]+=.5
    with pytest.raises(ValueError,match="1건"):
        validate_layout(loaded["elements"])


def test_code_with_text_overlap_keeps_decision_after_reopen(tmp_path):
    im,label,raw=fixture(1)
    code=raw["elements"][-1]
    raw["elements"][0].update(x=code["x"]+1,y=code["y"]+1)
    app=app_for(tmp_path,analyze(im,label,mock_response=raw),label)
    [issue]=layout_issues(app.elements)
    approve_layout_issue(app.elements,issue)
    confirm_all(app)
    validate_layout(reopen(app,tmp_path)["elements"])


def test_missing_hri_reliability_and_conflict(tmp_path):
    im,label,raw=fixture(2)
    raw["elements"][1].update(text="DIVERGES",part="hri")
    app=app_for(tmp_path,analyze(im,label,mock_response=raw),label)
    assert app.elements[1]["ai_hri_conflict"]
    with pytest.raises(ValueError,match="개별"):
        confirm_all(app)


def test_existing_document_still_no_gate(tmp_path):
    a, b = host._element("text","A",1,1,20,10), host._element("text","B",1,1,20,10)
    plain=host.normalize_template({"label":LABEL,"elements":[a,b]})
    assert not validate_rows(plain,[{}],tmp_path)
    assert all("ai_import" not in e for e in plain["elements"])


def test_nested_local_word_flagged_not_automatically_deleted(tmp_path):
    words=[text("MODELPRINT0012",x=1.5,y=1.9,width=22.8,height=2.6),text("MODEL",x=1.2,y=0,width=51.2,height=15.4)]
    draft=analyze(BLANK,LABEL,local_ocr=lambda *_:words)
    app=app_for(tmp_path,draft)
    assert len(app.elements)==2 and all(e["ai_possible_duplicate"] for e in app.elements)
    assert "중복" in ai_review.describe(app.elements[0])
    with pytest.raises(ValueError,match="개별"):
        confirm_all(app)


def test_background_import_rejects_stale_or_cancelled_reference(tmp_path,monkeypatch):
    im,label,raw=fixture(1)
    im.save(tmp_path/"mock.png")
    ref=dict(id="guide",type="image",image_path="mock.png",printable=False,template_role=host.DESIGN_REFERENCE_ROLE)
    app=renderer({"elements":[ref],"label":label},tmp_path)
    app._selected_or_latest_design_reference=lambda: app.elements[0]
    app._element_image_path=lambda *_: tmp_path/"mock.png"
    app._record_history=lambda:None
    app._current_payload_signature=lambda:len(app.elements)
    app.status_var=SimpleNamespace(set=lambda msg:None)
    monkeypatch.setattr(ai_ui,"_prepare",lambda *a:(im,False))
    monkeypatch.setattr(ai_ui,"analyze",lambda image,label,**k:analyze(image,label,mock_response=raw))
    monkeypatch.setattr(ai_ui,"_confirm",lambda *a:False)
    queued=[]
    app._start_background_job=lambda name,do,apply:queued.append((do(),apply))
    ai_ui.start_import(app)
    draft,apply=queued.pop()
    apply(draft)
    assert not (tmp_path/"assets").exists()
    monkeypatch.setattr(ai_ui,"_confirm",lambda *a:True)
    app.elements.append({"id":"changed"})
    apply(draft)
    assert not (tmp_path/"assets").exists()
    app.elements.pop()
    applied=[]
    app._apply_generated_design_template=lambda reference,items:applied.append((reference,items))
    apply(draft)
    assert (tmp_path/applied[0][0]["image_path"]).exists()
    assert applied[0][1][0]["group_id"]==applied[0][1][-1]["group_id"]


@pytest.mark.parametrize("dpi", [203,300])
@pytest.mark.parametrize("lang", ["tspl","zpl","slcs"])
def test_reviewed_draft_renders_in_memory_only(dpi,lang,tmp_path):
    im,label,raw=fixture(1)
    app=app_for(tmp_path,analyze(im,label,mock_response=raw),label)
    config = SimpleNamespace(
        printer=SimpleNamespace(language=lang,command_encoding="cp949",print_method="direct_thermal",
                                print_orientation="normal",media_handling="tear_off",print_speed=4,print_density=10),
        label=SimpleNamespace(dpi=dpi,gap_mm=3,media_type="gap"),
        barcode=SimpleNamespace(qr_model=2,qr_ecc="M",qr_cell_size=4,datamatrix_cell_size=4,
                                pdf417_columns=5,pdf417_rows=30,pdf417_security_level=2))
    with pytest.raises(ValueError, match="미확인"):
        render_command(app.template_payload(),{},config,tmp_path,1)
    confirm_all(app)
    cmd=render_command(reopen(app,tmp_path),{},config,tmp_path,1)
    assert isinstance(cmd,bytes) and cmd


def test_seven_groups_and_two_demo_templates(tmp_path):
    from scripts.make_ai_demo import create
    create(tmp_path)
    for name, count in (("R4_sample.cllabel", 0), ("R4_overlap.cllabel", 3)):
        saved = host.load_template_file(tmp_path / name)
        app = renderer(saved, tmp_path)
        app.load_selected_properties = app.redraw = lambda: None
        codes = [e for e in app.elements if e["type"] == "barcode"]
        assert len(codes) == len({e["group_id"] for e in codes}) == 7
        assert all(e["barcode_type"] == "code128" for e in codes)
        assert codes[2]["text"] == "00013298"
        assert codes[-1]["ai_claim"]["barcode_type"] == "ean13"
        assert codes[-1]["ai_code_status"] == "corrected"
        with pytest.raises(ValueError, match="개별"):
            confirm_all(app)
        app.confirm_recognized_values({codes[-1]["id"]: codes[-1]["text"]}, individual=True)
        confirm_all(app)
        document = reopen(app, tmp_path)
        assert len(layout_issues(document["elements"])) == count
        if count:
            with pytest.raises(ValueError, match="3건"):
                validate_layout(document["elements"])
        else:
            validate_layout(document["elements"])
        assert host.main(["--base-dir", str(tmp_path), "--smoke-test", str(tmp_path / name)]) == 0


@pytest.mark.parametrize("missing", [0, 2, None])
def test_partial_ocr_orientation_does_not_swap_quantity_dimensions(monkeypatch, missing):
    from barcode_label_automation import ocr_orientation
    seq = iter(None if i == missing else (score, (840, 400))
               for i, score in enumerate(("2", "12", "1", "0")))
    monkeypatch.setattr(host, "_prefer_ocr_text", lambda: False)
    monkeypatch.setattr(host, "_run_tesseract_stdout", lambda *a, **k: next(seq))
    monkeypatch.setattr(ocr_orientation, "orientation_score", float)
    monkeypatch.setattr(host, "_design_template_elements_upright",
                        lambda *a, **k: [text("12000", width=21.0, height=1.5)])
    sheet = {"width_mm": 58, "height_mm": 22.5}
    result, = host._design_template_elements_from_image(Image.new("RGB", (840, 400), "white"), sheet)
    assert (result["width"], result["height"]) == ((1.5, 21.0) if missing is None else (21.0, 1.5))
