"""Offline launch and coordinate regression checks for R5.4."""
import json
from pathlib import Path
import subprocess
import sys
import pytest
import start_r5 as pilot


def test_isolated_launch_korean_path(tmp_path):
    home=tmp_path/"한글 경로"/"app"
    home.mkdir(parents=True)
    (home/"start_r5.py").write_bytes(Path(pilot.__file__).read_bytes())
    (home/"check_local_module.py").write_text("ready=True")
    code=("import runpy,sys; ns=runpy.run_path(sys.argv[1]); ns['configure'](); "
          "import check_local_module; assert check_local_module.ready")
    subprocess.run([sys.executable,"-I","-B","-c",code,str(home/"start_r5.py")],check=True)


def test_unicode_storage_and_review_gate(tmp_path):
    assert pilot.roundtrip(tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fails", [True, False])
def test_report_is_minimal_and_unique(monkeypatch,tmp_path,fails):
    def steps():
        yield "Storage","storage"
        yield "Review","verify"
        if fails:
            raise OSError("private filename secret")
    messages=[]
    monkeypatch.setattr(pilot,"offline_checks",steps)
    monkeypatch.setattr(pilot,"local_dir",lambda:tmp_path)
    monkeypatch.setattr(pilot,"message",lambda text,*a:messages.append(text))
    for _ in range(2):
        assert pilot.run_check()==(3 if fails else 0)
    paths=list(tmp_path.rglob("*.json"))
    assert len(paths)==2
    for p in paths:
        data=json.loads(p.read_text())
        assert data["result"]==("failed" if fails else "passed")
        assert data["passed"]==(["Storage"] if fails else ["Storage","Review"])
        assert "private" not in str(data)+str(messages)
        assert str(tmp_path) not in str(data)


def test_report_unwritable(monkeypatch,tmp_path):
    f=tmp_path/"file"
    f.touch()
    monkeypatch.setattr(pilot,"local_dir",lambda:f)
    assert "쓰기 권한" in pilot.report("failed","Storage",[])


from barcode_label_automation import ai_geometry as geo, ai_import, ai_connection, ai_gemini
from scripts.make_ai_demo import sample


@pytest.mark.parametrize("form", ["normal","endpoints","transposed","yx","corners"])
def test_seven_boxes_no_duplicates(form):
    image, raw = sample()
    raw["coordinate_unit"]="normalized_1000"
    for e in raw["elements"]:
        x,y,w,h=[e[k]*10 for k in geo.XYWH]
        e["box_2d"]=[y,x,y+h,x+w]
        values={"normal":[x,y,w,h],"endpoints":[x,y,x+w,y+h],"transposed":[y,x,h,w],
                "yx":[y,x,w,h],"corners":e["box_2d"]}[form]
        e.update(zip(geo.XYWH,values))
    result=ai_import.analyze(image,dict(width_mm=100,height_mm=100),mock_response=raw)
    codes=[e for e in result.elements if e["type"]=="barcode"]
    assert len(codes)==7 and all(e["review_source"]=="code_read" for e in codes)
    assert all(not e["review_confirmed"] for e in codes)
    assert result.geometry["reasons"]=={"matched":6,"corrected":1}


@pytest.mark.parametrize("unit,box", [
    ("mm",[20,10,60,40]), ("px",[20,10,60,40]), ("normalized_1000",[]),
    ("normalized_1000",[20,10,60,True]), ("normalized_1000",[20,10,60,float("nan")]),
    ("normalized_1000",[20,10,60,1001]), ("normalized_1000",[21,10,18,40]),
    ("normalized_1000",[20,10,60,10]), ("normalized_1000",[120,10,160,40])])
def test_contradictory_box(unit,box):
    item=dict(type="barcode",x=10,y=20,width=30,height=40,box_2d=box)
    with pytest.raises(geo.CoordinateError):
        geo.scale(item,unit,(.1,.1,.1,.1),100,100)


def test_asymmetric_sheet():
    item=dict(type="barcode",x=10,y=20,width=30,height=40,box_2d=[20,10,60,40])
    unit,factors=geo.convert({"coordinate_unit":"normalized_1000"},80,40,None)
    assert geo.scale(item,unit,factors,80,40)[2]==[.8,.8,2.4,1.6]


def test_rounding_only_vs_real_clipping():
    x,w,flags=ai_gemini._clamp_axis(90.06,9.96,100.03)
    assert x+w<=100.03 and not flags
    assert "clipped" in ai_gemini._clamp_axis(90.06,9.98,100.03)[2]
    assert "min_size" in ai_gemini._clamp_axis(90,.2,100)[2]


def test_probe_checks_actual_thumbnail(monkeypatch):
    image,raw=sample()
    raw.update(version=1,label={"width_mm":100,"height_mm":100},coordinate_unit="px",
               image_width_px=800,image_height_px=800)
    for e in raw["elements"]:
        for key in geo.XYWH:e[key]*=8
    monkeypatch.setattr(ai_gemini,"sent_size",lambda im:(800,800))
    monkeypatch.setattr(ai_gemini,"call_gemini",lambda *a,**kw:raw)
    assert ai_connection.probe(ai_connection.Session("synthetic-test-only"),approved=True)["paired"]==7
