import pytest
from PIL import Image, ImageDraw
from barcode_label_automation.btw_edit import check_review, review_key, stripe_boxes, _overlap


def test_proof_requires_comparison_and_changes_invalidate():
    label = dict(btw_proof="YWJj", width_mm=60, height_mm=40)
    codes = [dict(type="barcode", text="00021", x=1)]
    with pytest.raises(ValueError):
        check_review(label,codes)
    label["btw_checked"] = review_key(label,codes)
    check_review(label,codes)
    for change in ([], codes*2, [dict(codes[0],text="21")], [dict(codes[0],x=2)]):
        with pytest.raises(ValueError):
            check_review(label,change)


def test_bands_detected_without_decode():
    im = Image.new("L", (230,120), 255)
    draw = ImageDraw.Draw(im)
    for x in range(20,200,4):
        draw.rectangle((x,30,x+1,74),fill=0)
    for picture in (im,im.rotate(90,expand=True)):
        assert stripe_boxes(picture)
    assert _overlap((.1,.1,.5,.5),(.1,.1,.5,.5)) > .99
    assert not _overlap((0,1,8,3),(0,4,8,6))
