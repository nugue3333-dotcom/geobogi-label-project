"""Real ZXing fixtures. Exercise the importer, review guard and rescan tool together."""
from pathlib import Path
import json

import numpy as np
from PIL import Image, ImageOps
import pytest
import zxingcpp as zx

from barcode_label_automation import ai_bands, ai_review, ai_local, label_designer_app as host
from barcode_label_automation.ai_import import analyze
from barcode_label_automation.ai_layout import layout_issues
from barcode_label_automation.template_output import renderer, validate_rows
from scripts.check_ai_samples import _symbol, _codes, check_photos

LABEL = {"width_mm": 100, "height_mm": 60}


def stacked(fmt="code128", value="00B-09", gap=50, cols=1, rows=2):
    bars = _symbol(fmt, value, 3)[:36]
    out = np.full((rows*36 + (rows-1)*gap, bars.shape[1]*cols), 255, "uint8")
    for i in range(rows):
        out[i*(36+gap):i*(36+gap)+36] = np.tile(bars, (1, cols))
    return ImageOps.expand(Image.fromarray(out), 18, 255)


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
@pytest.mark.parametrize("fmt", ["code128", "code39"])
def test_stacks_recover_distinct_pixel_locations_and_raw_bytes(fmt, angle):
    sheet = stacked(fmt, cols=2).rotate(angle, expand=True)
    old = sheet.tobytes()
    hits = ai_bands.detect(sheet)
    assert len(hits) == len({d.box for d in hits}) == 4
    assert all(bytes(d.code.bytes) == b"00B-09" for d in hits)
    assert all(d.code.symbology_identifier == ("]C0" if fmt == "code128" else "]A0") for d in hits)
    assert all(sheet.crop(d.box).getextrema() == (0, 255) for d in hits)
    assert len({d.box[0] for d in hits}) == len({d.box[1] for d in hits}) == 2
    assert sum(_codes(sheet).values()) == 4 and sheet.tobytes() == old


@pytest.mark.parametrize("gap", [0, 2, 6, 12, 18])
def test_blank_print_streak_in_one_symbol_does_not_multiply_it(gap):
    sheet = stacked(gap=gap)
    assert len(ai_bands.detect(sheet)) == 1


def test_single_and_already_separate_symbols_never_duplicated():
    for cols in (1, 2):
        hits = ai_bands.detect(stacked(cols=cols, rows=1))
        assert len(hits) == cols and all(r.parent is None for r in hits)


def test_partial_or_conflicting_decode_keeps_whole_detection(monkeypatch):
    page = stacked()
    full = zx.read_barcodes(page)
    other = zx.read_barcodes(stacked(value="00B-08", rows=1))
    assert len(full) == 1
    original = zx.read_barcodes
    for bad in [[], other, other*2]:
        calls = []
        def attempt(tile):
            calls.append(tile)
            return original(tile) if len(calls) < 3 else bad
        monkeypatch.setattr(zx, "read_barcodes", attempt)
        data = ai_bands.detect(page)
        assert len(calls) == 3
        assert len(data) == 1 and data[0].parent is None
        assert data[0].box == ai_bands.bounds(full[0], page.size)


def test_ai_single_overlarge_claim_replaced_by_unlinked_local_reads():
    page = stacked()
    raw = {"elements": [dict(type="barcode", x=0, y=0, width=100, height=60,
                              text="00B-09", barcode_type="code128", confidence=.9)]}
    result = analyze(page, LABEL, mock_response=raw)
    assert len(result.elements) == 2
    assert all(e["ai_code_status"] == "local_only" and not e.get("group_id")
               and e["ai_separated"] for e in result.elements)
    assert "00B-09" not in "".join(result.notices)


def test_individual_review_survives_reopen_and_bulk_cannot_skip_it(tmp_path):
    image = stacked(cols=2, value="001 009")
    hits = ai_bands.detect(image)
    claims = []
    for i, hit in enumerate(hits):
        box = host._pixel_box_to_label_mm(hit.box, image.size, LABEL)
        claims.append(dict(type="barcode", barcode_type="code128", text="001 009",
                           confidence=.9, x=box[0], y=box[1], width=box[2], height=box[3]))
    draft = analyze(image, LABEL, mock_response={"elements": list(reversed(claims))})
    doc = host.normalize_template({"label": LABEL, "elements":draft.elements})
    saved = tmp_path/"stack.cllabel"
    saved.write_text(json.dumps(doc), encoding="utf-8")
    app = renderer(host.load_template_file(saved), tmp_path)
    app.load_selected_properties = app.redraw = lambda: None
    assert not layout_issues(app.elements)
    assert all(e["ai_code_status"] == "matched" and e["ai_separated"] for e in app.elements)
    assert all(ai_review.state_label(e) == "개별 확인" for e in app.elements)
    assert validate_rows(doc,[{}],tmp_path)
    with pytest.raises(ValueError, match="개별"):
        app.confirm_recognized_values({e["id"]:e["text"] for e in app.elements})
    assert not any(ai_review.confirmed(e) for e in app.elements)
    for e in app.elements:
        app.confirm_recognized_values({e["id"]:e["text"]},individual=True)
    assert all(ai_review.confirmed(e) for e in app.elements)
    app.elements[0]["text"] = "001009"
    assert not ai_review.confirmed(app.elements[0])


def test_unread_candidate_retained_and_caption_disagreement_visible(monkeypatch, tmp_path):
    image = stacked()
    token = host._OCR_LANGUAGE.set("eng")
    head = "level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    line = "5\t1\t1\t1\t55\t57\t90\t14\t92\t00B-08\n"
    image.paste(0, (55,57,145,71))
    monkeypatch.setattr(host, "_run_tesseract_stdout", lambda *a, **k:(head+line,image.size))
    monkeypatch.setattr(host, "_probable_1d_barcode_elements_from_analysis", lambda *a, **k:
                        ([host._element("barcode","placeholder",1,23,7,3)],[(0,65,22,80)]))
    try:
        draft = analyze(image, LABEL, local_ocr=lambda im,lb:ai_local.recognize(im,lb,base_dir=tmp_path))
    finally:
        host._OCR_LANGUAGE.reset(token)
    assert len(draft.elements)==4
    text = draft.elements[0]
    assert text["text"] == "00B-08" and text["ai_hri_conflict"]
    assert "00B-09" in ai_review.describe(text,draft.elements)
    assert "00B-09" not in "".join(draft.notices)
    assert ai_review.state_label(text)=="개별 확인"
    unresolved = draft.elements[-1]
    assert unresolved["ai_code_status"]=="unread"
    with pytest.raises(ValueError):
        ai_review.check_confirmation(unresolved, unresolved["text"], individual=True)


def test_offline_checker_keeps_counts_and_does_not_print_raw_values(tmp_path,capsys):
    one, two = tmp_path/"original.png",tmp_path/"printed.png"
    stacked(cols=2).save(one)
    stacked(cols=2).rotate(90, expand=True).save(two)
    assert check_photos([one],4)==0 and check_photos([one],5)==1
    assert check_photos([one,two],4)==0
    assert check_photos([one,one],4)==1
    stacked(cols=2,value="00B-08").save(two)
    assert check_photos([one,two],4)==1
    assert check_photos([one,tmp_path/"unknown.png"],4)==2
    assert check_photos([],0)==2
    out=capsys.readouterr().out
    assert "00B-0" not in out and str(tmp_path) not in out


def test_striped_text_requires_review_but_vertical_bars_cannot_be_discarded():
    tile = Image.fromarray(np.tile(np.array([0,0,255,255],dtype='uint8'), (40, 40)))
    box = (0,0,*tile.size)
    line = dict(type="text", text="PART A00", x=0, y=0, width=100, height=60, ai_import=True)
    assert not ai_local._letter_region(box, tile, [line], LABEL, host)
    assert not line.get("ai_stripe_text")
    tile.paste(ImageOps.invert(tile.crop((0,0,160,20))), (0,0))
    assert ai_local._letter_region(box, tile, [line], LABEL, host)
    normalized = host._normalize_element(line)
    assert normalized["ai_stripe_text"]
    with pytest.raises(ValueError,match="개별"):
        ai_review.check_confirmation(normalized, normalized["text"], individual=False)
