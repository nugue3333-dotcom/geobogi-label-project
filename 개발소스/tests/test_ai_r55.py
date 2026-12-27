"""Read-only visual proof and strict field evidence."""
from copy import deepcopy
from types import SimpleNamespace
from PIL import Image, ImageDraw
import pytest
from barcode_label_automation import ai_proof, ai_review, ai_import
from barcode_label_automation.template_output import validate_rows
from scripts import check_ai_samples as checks
from scripts.make_ai_demo import sample


@pytest.mark.parametrize("dpi,side", [(203,799),(300,1181)])
def test_practice_contains_missing_mark_and_no_approval(dpi,side,monkeypatch,tmp_path):
    calls=[]
    def capture(parent, photo, label, rows, root):
        original=deepcopy(rows)
        left, highlighted, right, skipped=ai_proof.views(photo,label,rows,root,dpi)
        assert left.size==right.size==highlighted.size==(side,side)
        assert skipped==0
        assert rows==original and not any(ai_review.confirmed(e) for e in rows)
        assert validate_rows(dict(label=label,elements=rows),[{}],root,dpi=dpi)
        region=highlighted.crop(tuple(round(n*side/100) for n in (33,93,41,96)))
        assert (222,35,32) in set(region.getpixel((x,y)) for x in range(region.width) for y in range(region.height))
        calls.append(True)
    monkeypatch.setattr(ai_proof,"show",capture)
    ai_proof.practice(SimpleNamespace(base_dir=tmp_path))
    assert calls==[True]


@pytest.mark.parametrize("status", ["unread","unsupported","ambiguous","tampered"])
def test_untrusted_code_is_not_rendered(status,tmp_path):
    image,raw=sample()
    label=dict(width_mm=100,height_mm=100)
    draft=ai_import.analyze(image,label,mock_response=raw)
    e=next(x for x in draft.elements if x["type"]=="barcode")
    if status=="tampered":e["text"]="CHANGED"
    else:e["ai_code_status"]=status
    page,skipped=ai_proof.render(label,[e],tmp_path,203)
    assert page.convert("L").getextrema()==(255,255)
    assert len(skipped)==1


def test_rectangular_source_tolerance():
    photo=Image.new("RGB",(400,200),"white")
    ImageDraw.Draw(photo).rectangle((40,30,120,70),fill="black")
    page=photo.copy()
    assert ai_proof.highlight(photo,page,203).tobytes()==photo.tobytes()
    ImageDraw.Draw(photo).rectangle((230,20,300,50),fill="black")
    assert ai_proof.highlight(photo,page,203).getpixel((240,30))==(222,35,32)


def test_missing_field_baseline_cannot_pass(tmp_path,monkeypatch):
    monkeypatch.setattr(checks,"_read_sample",lambda *_:pytest.fail("missing counts"))
    assert checks.check_field(tmp_path)==2


@pytest.mark.parametrize("bad",["1\n"*29,"0\n"*30,"bad\n"*30,"1\n"*31])
def test_invalid_field_baseline(tmp_path,bad):
    (tmp_path/"counts.txt").write_text(bad)
    assert checks.check_field(tmp_path)==2


def test_no_fake_200_dpi_output(tmp_path):
    with pytest.raises(ValueError):
        ai_proof.render(dict(width_mm=100,height_mm=100),[],tmp_path,200)


def test_normalized_synthetic_rows_replay_without_network():
    # Measured positions from the single approved synthetic probe. No API response or key.
    photo,raw=sample()
    raw["coordinate_unit"]="normalized_1000"
    raw["elements"]=[e for e in raw["elements"] if e["type"]=="barcode"]
    for e,y in zip(raw["elements"],(86,209,331,453,575,697,819),strict=True):
        e.update(x=320,y=y,width=560,height=80,barcode_type="code128")
    draft=ai_import.analyze(photo,dict(width_mm=100,height_mm=100),mock_response=raw)
    assert len(draft.elements)==7
    assert draft.geometry["reasons"]=={"matched":7}
    assert [r["paired_with"] for r in draft.geometry["claims"]]==list(range(1,8))
    assert not any(ai_review.confirmed(e) for e in draft.elements)
