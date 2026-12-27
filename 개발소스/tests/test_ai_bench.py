import os
import sys
from dataclasses import replace
import pytest
from barcode_label_automation import ai_bench as d
from barcode_label_automation.label_designer_app import load_template_file
from barcode_label_automation.portable_project import import_portable_project
from barcode_label_automation.template_output import render_command


@pytest.mark.parametrize("profile", d.PROFILES, ids=lambda p:p.model)
def test_roundtrip(profile, tmp_path):
    page = d.simulate(profile, tmp_path)
    assert page.width == page.height == {203:799,300:1181}[profile.dpi]
    project = d.export_project(profile, tmp_path)
    with pytest.raises(FileExistsError):
        d.export_project(profile, tmp_path)
    base = tmp_path/"한글 경로"
    saved,_ = import_portable_project(project, base)
    cmd = render_command(load_template_file(saved), {}, d.job(profile), base, 1)
    assert d.replay(cmd, profile).tobytes() == page.tobytes()
    for error in (cmd[:-5],cmd.replace(b"STt",b"STd",1) if profile.brand=="bixolon"
                  else cmd.replace(b"RIBBON ON",b"RIBBON OFF",1)):
        with pytest.raises(ValueError):
            d.replay(error, profile)


@pytest.mark.parametrize("field,value",[("dpi",200),("dpi",300),("width_mm",85),("model","unknown")])
def test_reject_other_profile(field,value):
    with pytest.raises(ValueError):
        d.job(replace(d.PROFILES[0], **{field:value}))


def test_incomplete_results():
    info = (d.PROFILES[0],"v1","USB","DEMO")
    for length in ("nan","0","inf","-1","101"):
        with pytest.raises(ValueError):
            d.record(*info,length,["정상"]*3,["일치"]*3)
    assert d.record(*info,"",["정상"]*3,["일치"]*3)["state"]=="확인 중"
    result=d.record(*info,"79.4",["정상"]*3,["불일치"]*3)
    assert result["state"]=="재확인 필요" and result["delta_mm"]==-.6


@pytest.mark.skipif(sys.platform!="win32" and not os.environ.get("DISPLAY"),reason="desktop required")
def test_gui(tmp_path,monkeypatch):
    from barcode_label_automation import ai_bench_ui as ui
    root=ui.tk.Tk()
    try:
        work=ui.DeviceWindow(root)
        monkeypatch.setattr(ui.filedialog,"askdirectory",lambda **kw:str(tmp_path))
        work.menu.current(0)
        work.change()
        root.update()
        assert work.profile==d.PROFILES[0]
        work.export.invoke()
        assert len(list(tmp_path.glob("*.clproject")))==1
        for var,val in zip(work.fields,["v1","USB","DEMO","80","정상","정상","정상"]):
            var.set(val)
        for i, val in enumerate(d.VALUES):
            work.readers[i][1].set(val)
            work.scan(i)
            assert work.scans[i].get()=="일치"
        work.readers[0][1].set("PRIVATE")
        work.scan(0)
        work.save.invoke()
        saved,=tmp_path.glob("*.json")
        data=saved.read_text(encoding="utf-8")
        assert "PRIVATE" not in data and "불일치" in data
        work.menu.current(5)
        work.change()
        assert work.profile==d.PROFILES[5] and all(v.get()=="미확인" for v in work.scans)
    finally:
        root.destroy()
