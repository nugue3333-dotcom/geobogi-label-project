"""Offline release gates. Synthetic inputs only, no printer access."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
import zxingcpp as zx
from PIL import Image

from barcode_label_automation import label_designer_app as ui
from barcode_label_automation import label_scan, multilingual, ocr_layout, ocr_line


def pair():
    caption = ui._element("text", "SERIAL NO.: 00119", 1, 1, 50, 4)
    caption.update(review_source="ocr_estimate", review_confirmed=False, ocr_source_region=[.1,.1,.9,.3])
    bars = ui._element("barcode", "001T9", 3, 6, 44, 6, barcode_type="code128")
    bars.update(review_source="code_read", review_confirmed=False)
    return [caption, bars]


def test_mismatched_identifiers_cannot_be_bulk_approved_or_printed():
    app = ui.LabelDesignerApp.__new__(ui.LabelDesignerApp)
    app.elements = pair()
    app.redraw = app.load_selected_properties = lambda: None
    original = deepcopy(app.elements)
    values = {e["id"]: e["text"] for e in app.elements}
    with pytest.raises(ValueError, match="일련번호"):
        app.confirm_recognized_values(values)
    assert app.elements == original
    with pytest.raises(ValueError, match="일련번호"):
        ocr_layout.validate_print([dict(e, review_confirmed=True) for e in original])
    values[original[0]["id"]] = "SERIAL NO.: 001T9"
    assert app.confirm_recognized_values(values) == 2
    ocr_layout.validate_print(app.elements)
    with pytest.raises(ValueError, match="일련번호"):
        ocr_layout.validate_identifiers(app.elements, rendered=lambda e: "01T9" if e["type"] == "barcode" else e["text"])


@pytest.mark.parametrize("reading,accepted", [
    ("SERIAL NO.: 001T9", True), ("SERIAL NO.: 00119", False),
    ("LOT: 001T9", False), ("SERIAL NO.: 01T9", False), ("", False),
])
def test_second_read_needs_both_original_caption_and_decoded_data(monkeypatch, reading, accepted):
    items = pair()
    monkeypatch.setattr(ui, "_run_tesseract_stdout", lambda *a, **kw: (reading, (100,100)))
    ocr_line.crosscheck_identifiers(Image.new("L", (100,100)), items, None)
    assert items[0]["text"] == ("SERIAL NO.: 001T9" if accepted else "SERIAL NO.: 00119")
    assert items[0]["ocr_min_confidence"] == 0
    assert all(not item["review_confirmed"] for item in items)


def test_no_association_to_unrelated_or_ambiguous_codes():
    caption, code = pair()
    for items in ([caption, dict(code, x=100)], [caption, dict(code, y=70)],
                  [caption, code, dict(code, id="other")],
                  [dict(caption, text="PRODUCT: 00119"), code],
                  [caption, dict(code, printable=False)]):
        assert not list(ocr_layout.identifier_pairs(items))


def test_two_columns_with_repeated_values_and_nonuniform_scanlines():
    image = Image.new("L", (880, 300), 255)
    symbol = Image.fromarray(zx.write_barcode_to_image(zx.create_barcode("0012456789", zx.BarcodeFormat.Code128), scale=2))
    for left in (25, 455):
        for top in (20, 155):
            # Even one shifting edge per scanline defeats exact row equality.
            strip = symbol.resize((360, 64), Image.Resampling.NEAREST)
            for i in range(strip.height):
                image.paste(strip.crop((0,i,strip.width,i+1)), (left+i//5,top+i))
    hits = label_scan.scan_page(image)
    codes, boxes = ui._decoded_barcode_elements_from_image(image, dict(width_mm=100,height_mm=60))
    assert len(codes) == len(hits) == 4
    assert all(h.bytes == b"0012456789" for h, _ in hits)
    assert all(c["text"] == "0012456789" for c in codes)
    assert len({(x//420, y//140) for x,y,_,_ in boxes}) == 4


def test_split_refuses_to_copy_data_to_an_unreadable_or_different_row(monkeypatch):
    image = Image.new("L", (180,80),255)
    for i in range(2,175,4):
        image.paste(0, (i,0,i+2,30))
        image.paste(0, (i,50,i+2,80))
    original = SimpleNamespace(format=zx.BarcodeFormat.Code128, bytes=b"00009", symbology_identifier="]C0")
    hit = (original, (0,0,180,80))
    monkeypatch.setattr(ui, "_zxing_position_box", lambda *a: (0,0,180,30))
    for second in ([], [SimpleNamespace(valid=True, bytes=b"00008", symbology_identifier="]C0")],
                   [SimpleNamespace(valid=True, bytes=b"00009", symbology_identifier="]C1")]):
        outputs = iter([[SimpleNamespace(valid=True, **vars(original))], second])
        monkeypatch.setattr(zx, "read_barcodes", lambda *a, **kw: next(outputs))
        assert list(label_scan.split_rows(image, [hit])) == [hit]
        assert not list(outputs)


def test_model_selection_restores_context_and_skips_uninstalled_models(tmp_path,monkeypatch):
    data = tmp_path/"tessdata"
    data.mkdir()
    for lang in ("kor","eng","jpn"):
        (data/(lang+".traineddata")).write_bytes(b"model")
    im = Image.new("L", (480,100),255)
    im.paste(0,(30,20,180,60))
    tried = []
    def read(*args,**kw):
        code = ui._OCR_LANGUAGE.get()
        tried.append(code)
        text, score = ("表示",96) if code=="jpn" else ("123",42)
        return f"5\t1\t1\t1\t1\t1\t2\t2\t50\t20\t{score}\t{text}", im.size
    monkeypatch.setattr(multilingual,"detect",lambda *a: None)
    monkeypatch.setattr(ui,"_resolve_tesseract_executable",lambda *a: tmp_path/"tesseract.exe")
    monkeypatch.setattr(ui,"_run_tesseract_stdout",read)
    before = ui._OCR_LANGUAGE.get()
    with multilingual.session(im,tmp_path,"auto") as selected:
        assert selected == "jpn"
    assert tried == ["kor+eng","eng","jpn"]
    with multilingual.session(im,tmp_path,"eng"):
        assert len(tried)==3
    assert ui._OCR_LANGUAGE.get()==before
    assert ocr_line.read_identifier(im,"00123",None)=="00123"


def test_print_preflight_counts_duplicate_payloads_without_touching_other_jobs():
    bar = pair()[1]
    second = dict(bar, id="copy", y=20)
    resolve = lambda e: e["text"]
    label_scan.verify_repeated([bar, dict(second, printable=False)], resolve, lambda: pytest.fail("unexpected render"))
    single = Image.fromarray(zx.write_barcode_to_image(zx.create_barcode(bar["text"], zx.BarcodeFormat.Code128), scale=2))
    with pytest.raises(ValueError, match="반복 바코드"):
        label_scan.verify_repeated([bar, second], resolve, lambda: single)
    page = Image.new("L", (single.width, 2*single.height+30), 255)
    page.paste(single, (0,0))
    page.paste(single, (0,single.height+30))
    label_scan.verify_repeated([bar, second], resolve, lambda: page)


def test_script_tie_requires_visible_evidence(tmp_path):
    from pathlib import Path
    from PIL import ImageDraw, ImageFont

    font = Path(__file__).parents[1] / "assets/fonts/NotoSansCJKkr-Regular.otf"
    def row(text):
        return f"5\t1\t1\t1\t1\t1\t20\t20\t320\t55\t96\t{text}"

    def select(printed, first, second, default):
        page = Image.new("L", (900, 130), 255)
        face = ImageFont.truetype(str(font), 49)
        ImageDraw.Draw(page).text((20, 10), printed, font=face, fill=0)
        return ocr_line._resolve_scripts(page, row(first), row(second), font, default)

    single, mixed = "ПЕЧАТЬ МИР", "ПЕЧАТЬ MUP"
    assert select(single, single, mixed, "eng+rus") == "rus"
    assert select(mixed, single, mixed, "rus") == "eng+rus"
    assert select("ПЕЧАТЬ BATH", "ПЕЧАТЬ ВАТН", "ПЕЧАТЬ BATH", "eng+rus") == "eng+rus"
    assert select("OTHER", single, mixed, "eng+rus") == "eng+rus"
    assert ocr_line._resolve_scripts(Image.new("L", (80, 40)), row(single), row(mixed),
                                     tmp_path / "missing.ttc", "rus") == "rus"


def test_complete_visual_evidence_beats_higher_confidence_fragment(monkeypatch, tmp_path):
    data = tmp_path / "tessdata"
    data.mkdir()
    for lang in ("kor", "eng", "jpn"):
        (data / (lang + ".traineddata")).touch()
    (tmp_path / "NotoSansCJK-Regular.ttc").touch()
    monkeypatch.setattr(ui, "font_asset_candidates", lambda **kw: [tmp_path / "app.otf"])
    monkeypatch.setattr(ui, "_resolve_tesseract_executable", lambda _: tmp_path / "tesseract.exe")
    page = Image.new("L", (440, 100), 255)
    page.paste(0, (30, 20, 200, 60))

    def probe(*args, **kw):
        text, conf = ("상품", 80) if ui._OCR_LANGUAGE.get() == "kor+eng" else ("印刷", 97)
        return f"5\t1\t1\t1\t1\t1\t30\t20\t170\t40\t{conf}\t{text}", page.size

    monkeypatch.setattr(ui, "_run_tesseract_stdout", probe)
    monkeypatch.setattr(ocr_line, "_line_error", lambda ink, line, path, index: 0 if line == "상품" else 1)
    assert ocr_line.choose_language(page, tmp_path, "jpn") == "kor+eng"
    monkeypatch.setattr(ocr_line, "_line_error", lambda *a, **kw: .5)
    assert ocr_line.choose_language(page, tmp_path, "jpn") == "jpn"
