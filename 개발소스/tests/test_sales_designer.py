"""Customer-facing controls, OCR transcription and data isolation."""
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace

import pytest
from PIL import Image

from barcode_label_automation import label_designer_app as designer


def children(widget):
    for item in widget.winfo_children():
        yield item
        yield from children(item)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(designer.LabelDesignerApp, "_offer_start_dialog", lambda self: None)
    window = designer.LabelDesignerApp(tmp_path, register_file_association=False)
    window.update()
    try:
        yield window
    finally:
        window.destroy()


def press(dialog, text):
    next(w for w in children(dialog) if isinstance(w, ttk.Button) and w.cget("text") == text).invoke()


@pytest.mark.parametrize("language,words,expected", [
    ("kor+eng", ["한글", "라벨", "인쇄"], "한글 라벨 인쇄"),
    ("eng", ["Made", "in", "Korea"], "Made in Korea"),
    ("eng", ["INVOICE", "O0123", "LOT", "6132HL00001"], "INVOICE O0123 LOT 6132HL00001"),
    ("eng", ["Item:", "Red", "Box", "00123"], "Item: Red Box 00123"),
    ("eng+rus", ["Номер", "партии", "LOT", "000123"], "Номер партии LOT 000123"),
    ("jpn", ["日本", "語", "12345"], "日本語 12345"),
    ("chi_sim", ["中文", "标签", "2026"], "中文标签 2026"),
    ("chi_tra", ["商品", "名稱", "001"], "商品名稱 001"),
])
def test_transcription_preserves_words_identifiers_and_review(monkeypatch, language, words, expected):
    rows = ["level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"]
    rows += [f"5\t1\t1\t1\t1\t{i+1}\t{10 + i*70}\t20\t60\t24\t{30 if i==1 else 95}\t{w}"
             for i, w in enumerate(words)]
    monkeypatch.setattr(designer, "_run_tesseract_stdout", lambda *a, **k: ("\n".join(rows), (640, 180)))
    token = designer._OCR_LANGUAGE.set(language)
    try:
        label = {"width_mm": 80, "height_mm": 40}
        result = designer._ocr_tsv_text_elements_from_image(Image.new("L", (640, 180)), label)
        designer._mark_review_candidates(result, "ocr_estimate")
        item, = designer.normalize_template({"label": label, "elements": result})["elements"]
        assert item["text"] == expected
        assert item["ocr_min_confidence"] == 30 and item["review_confirmed"] is False
    finally:
        designer._OCR_LANGUAGE.reset(token)


def test_text_style_buttons_change_real_output_and_respect_locked_objects(app, monkeypatch, tmp_path):
    app.add_element("text")
    app.add_element("multiline_text")
    app.elements[1]["locked"] = True
    app._select_all_objects()
    assert len(app._selected_elements()) == 2
    for key, toggle in app._style_toggles.items():
        assert not toggle.instate(["disabled"])
        before = designer._render_text_box_image("Sample", 180, 80, app.elements[0], transparent=False)
        toggle.invoke()
        after = designer._render_text_box_image("Sample", 180, 80, app.elements[0], transparent=False)
        assert before.tobytes() != after.tobytes()
        assert app.elements[0][key] and not app.elements[1].get(key)
        assert toggle.instate(["selected"])
    app.undo()
    assert not app.elements[0].get("reverse")
    app.redo()
    assert app.elements[0]["reverse"]
    dest = tmp_path / "서식.cllabel"
    monkeypatch.setattr(designer.filedialog, "asksaveasfilename", lambda **kwargs: str(dest))
    assert app.save_template_as()
    restored = designer.load_template_file(dest)["elements"]
    assert all(restored[0].get(k) and not restored[1].get(k) for k in app._style_toggles)


def test_menu_shortcuts_do_not_leak_through_modal_ocr_or_text_entry(app):
    triggered = []
    app.open_ocr_tools()
    dialog = app.grab_current()
    assert dialog.title() == "OCR 도안 인식"
    combo = next(w for w in children(dialog) if isinstance(w, ttk.Combobox))
    assert combo.get() == "자동 (혼합)"
    command = lambda: triggered.append("printed")
    app._run_menu_command(command)
    app._on_object_shortcut(SimpleNamespace(widget=dialog), command)
    assert not triggered
    dialog.destroy()
    entry = next(w for w in children(app._designer_toolbar) if isinstance(w, ttk.Combobox))
    app._on_object_shortcut(SimpleNamespace(widget=entry), command)
    assert not triggered
    app._run_menu_command(command)
    assert triggered == ["printed"]


def test_missing_ocr_language_repair_prompt_does_not_change_document_or_language(app, monkeypatch, tmp_path):
    engine = tmp_path / "tools/ocr/tesseract.exe"
    engine.parent.mkdir(parents=True)
    engine.touch()
    data = engine.parent / "tessdata"
    data.mkdir()
    (data / "eng.traineddata").touch()
    monkeypatch.setattr(designer, "_resolve_tesseract_executable", lambda *a: engine)
    monkeypatch.setattr(designer, "_tesseract_data_dir", lambda *a: data)
    notices = []
    monkeypatch.setattr(designer.messagebox, "showwarning", lambda title, text, **kw: notices.append(text))
    before = app.template_payload()
    app.open_ocr_tools()
    dialog = app.grab_current()
    combo = next(w for w in children(dialog) if isinstance(w, ttk.Combobox))
    combo.set("러시아어 + 영어")
    press(dialog, "이미지 선택 후 인식")
    assert "rus" in notices[0] and "복구" in notices[0]
    assert app.grab_current() is dialog and before == app.template_payload()
    assert designer._OCR_LANGUAGE.get() == designer.DEFAULT_OCR_LANGUAGE


def test_unreviewed_ocr_in_reopened_document_returns_to_review_before_print(app):
    app.add_element("text")
    element = app.elements[0]
    element.update(text="LOT 001234", review_source="ocr_estimate", review_confirmed=False)
    app.open_print_dialog()
    review = app.grab_current()
    assert review.title() == "OCR · 인쇄 전 확인"
    press(review, "닫기")
    assert not element["review_confirmed"] and app.grab_current() is None
    app.open_print_dialog()
    review = app.grab_current()
    entry = next(w for w in children(review) if isinstance(w, ttk.Entry))
    entry.delete(0, "end")
    entry.insert(0, "LOT 000007")
    press(review, "전체 확인 후 인쇄 설정")
    assert element["text"] == "LOT 000007" and element["review_confirmed"]
    printing = app.grab_current()
    assert printing.title() == "인쇄"
    press(printing, "취소")


def test_ui_smoke_rejects_an_empty_fallback_after_bad_foreign_file(tmp_path):
    damaged = tmp_path / "지원불가.btw"
    damaged.write_bytes(b"not a design")
    with pytest.raises(ValueError, match="BarTender"):
        designer.main(["--ui-smoke-test", "--base-dir", str(tmp_path), str(damaged)])
    assert damaged.read_bytes() == b"not a design"


@pytest.mark.parametrize("gap,ink_gap,expected", [(4, 12, "랩 바"), (7, 3, "랩바")])
def test_hangul_word_boundaries_follow_ink_when_tsv_spacing_is_inaccurate(gap, ink_gap, expected):
    image = Image.new("L", (96, 36), 255)
    image.paste(0, (10, 4, 42 - ink_gap // 2, 28))
    image.paste(0, (42 + ink_gap // 2, 4, 75, 28))
    words = [dict(text="랩", left=10, right=40, top=4, bottom=28),
             dict(text="바", left=40 + gap, right=75, top=4, bottom=28)]
    assert designer._join_ocr_words(words, image=image, ocr_size=image.size) == expected


def test_sized_import_roundtrip_and_explicit_format_change(app, tmp_path, monkeypatch):
    app.add_element("text")
    e = app.elements[0]
    e.update(font_size=8.75, text_scale_x=.78, fit_source_ink=True, review_source="btw",
             review_confirmed=False, text="10EA")
    app.load_selected_properties()
    app.open_element_editor(e)
    dialog = app.grab_current()
    content = next(w for w in children(dialog) if isinstance(w, ttk.Entry) and w.get() == "10EA")
    content.delete(0, "end")
    content.insert(0, "12EA")
    press(dialog, "확인")
    dest = tmp_path / "수량.cllabel"
    monkeypatch.setattr(designer.filedialog, "asksaveasfilename", lambda **kwargs: str(dest))
    assert app.save_template_as()
    item, = designer.load_template_file(dest)["elements"]
    assert item["text"] == "12EA" and item["fit_source_ink"]
    assert (item["font_size"], item["text_scale_x"]) == (8.75, .78)
    app.open_element_editor(e)
    dialog = app.grab_current()
    scale = next(w for w in children(dialog) if isinstance(w, ttk.Spinbox) and w.get() == "78")
    scale.set("85")
    press(dialog, "확인")
    assert not e.get("fit_source_ink") and e["text_scale_x"] == .85
    app.font_var.set("12.5")
    app.apply_toolbar_text_format(change="size")
    assert e["font_size"] == 12.5 and not e["fit_text_to_box"]


def test_aligning_selected_text_keeps_individual_sizes_and_fonts(app):
    app.add_element("text")
    app.add_element("text")
    app.elements[0].update(font_size=9.25, font_name="First")
    app.elements[1].update(font_size=14.5, font_name="Second")
    app._select_all_objects()
    app.apply_toolbar_text_format(align="center", change="align")
    assert [(e["align"], e["font_name"], e["font_size"]) for e in app.elements] == [
        ("center", "First", 9.25), ("center", "Second", 14.5)]


@pytest.mark.parametrize("kind,commands", [
    ("text", ["확인", "취소"]),
    ("barcode", ["고급 바코드 편집 (GS1 / UDI)", "확인", "취소"]),
    ("print", ["미리보기", "인쇄", "취소"]),
])
def test_short_display_keeps_commands_visible_when_form_scrolls(app, kind, commands):
    app.add_element("text" if kind == "print" else kind)
    if kind == "print":
        app.open_print_dialog()
    else:
        app.open_element_editor(app.elements[0])
    dialog = app.grab_current()
    dialog.minsize(500, 300)
    dialog.geometry("650x380+0+0")
    dialog.update()
    view = next(w for w in dialog.winfo_children() if isinstance(w, designer.tk.Canvas))
    assert view.yview()[1] < 1
    for fraction in (0, 1):
        view.yview_moveto(fraction)
        dialog.update()
        for text in commands:
            button = next(w for w in children(dialog) if isinstance(w, ttk.Button) and w.cget("text") == text)
            assert button.winfo_ismapped()
            assert 0 <= button.winfo_rooty() - dialog.winfo_rooty() <= dialog.winfo_height() - button.winfo_height()
            assert 0 <= button.winfo_rootx() - dialog.winfo_rootx() <= dialog.winfo_width() - button.winfo_width()
    press(dialog, "취소")
    assert not app.grab_current()


@pytest.mark.parametrize("invalid", [
    None, {}, (0, .5, 1), (.7, .2, .1, 1), (0, 0, 1, 0), (-.1, 0, .2, 1),
    (0, 0, 1.2, .9), (0, 0, 1, float("nan")), (True, 0, 1, 1), ("0", 0, 1, 1),
])
def test_ocr_never_uses_malformed_source_coordinates(invalid):
    assert designer.normalized_region(invalid) is None


def test_ocr_line_magnifier_uses_original_rotation_not_moved_label_and_survives_save(app, tmp_path, monkeypatch):
    source = tmp_path / "스캔.png"
    Image.new("RGB", (180, 900), "white").save(source)
    region = [.01, .05, .98, .12]
    for value, area in [("Macca", region), ("LOT 00123", [.1, .7, .4, .87])]:
        app.add_element("text")
        app.elements[-1].update(
            text=value, x=24, y=19, review_source="ocr_estimate", review_confirmed=False,
            review_image_path=str(source), ocr_analysis_rotation=90,
            ocr_source_region=area, ocr_language="eng+rus",
        )
    dest = tmp_path / "편집.cllabel"
    monkeypatch.setattr(designer.filedialog, "asksaveasfilename", lambda **kw: str(dest))
    assert app.save_template_as()
    saved = designer.load_template_file(dest)["elements"]
    first, second = saved
    assert first["ocr_source_region"] == region and first["ocr_analysis_rotation"] == 90
    assert first["ocr_language"] == "eng+rus"
    app.open_ocr_review_dialog()
    dialog = app.grab_current()
    app.update()
    picture = next(w for w in children(dialog) if isinstance(w, designer.ReviewPicture))
    assert picture.image.size == (900, 180) and picture.region == region
    assert picture.detail.winfo_ismapped() and picture.strip.xview()[1] < 1.0
    assert any("영문으로만" in str(w.cget("text")) for w in children(dialog) if isinstance(w, ttk.Label))
    tree = next(w for w in children(dialog) if isinstance(w, ttk.Treeview))
    tree.selection_set(str(second["id"]))
    app.update()
    assert picture.region == second["ocr_source_region"]
    compare = next(w for w in children(dialog) if isinstance(w, ttk.Checkbutton) and w.cget("text") == "원본 대조")
    compare.invoke()
    app.update()
    assert not picture.detail.winfo_ismapped() and picture.region is None and picture.image is not None
    compare.invoke()
    app.update()
    assert picture.detail.winfo_ismapped() and picture.region == second["ocr_source_region"]
    press(dialog, "닫기")
    assert all(not e["review_confirmed"] for e in app.elements)


def test_ocr_missing_original_clears_highlight_and_does_not_approve(app, tmp_path):
    app.add_element("text")
    app.elements[0].update(review_source="ocr_estimate", review_confirmed=False,
                           review_image_path=str(tmp_path / "없음.png"), ocr_source_region=[0, 0, 1, 1])
    app.open_ocr_review_dialog()
    dialog = app.grab_current()
    app.update()
    picture = next(w for w in children(dialog) if isinstance(w, designer.ReviewPicture))
    assert picture.image is None and picture.region is None and not picture.detail.winfo_ismapped()
    assert "원본을 열 수 없습니다" in picture.notice
    press(dialog, "닫기")
    assert not app.elements[0]["review_confirmed"]


def test_comparison_shows_original_but_does_not_print_it_on_cancel(app, tmp_path):
    source = tmp_path / "검은 그림.png"
    Image.new("RGB", (128, 64), "black").save(source)
    assert app._add_design_reference(source)
    guide, = app.elements
    output = designer._element("text", "00123", 2, 2, 35, 10)
    checked = []

    def inspect():
        window = app.grab_current()
        try:
            panes = [child for child in children(window) if isinstance(child, designer.ReviewPicture)]
            checked.extend([pane.image.convert("L").getextrema() for pane in panes])
        finally:
            window.destroy()

    app.after(100, inspect)
    assert app._confirm_artwork_candidates(app.template["label"], guide, [output]) is False
    assert len(checked) == 2 and checked[0] == (0, 0) and checked[1][0] < 128
    assert app.elements == [guide] and guide["printable"] is False
    assert app.render_preview_image().convert("L").getextrema() == (255, 255)


@pytest.mark.parametrize("alternative", [
    "Объём Масса 250 г",     # quantity changed
    "Объём Масса 025 г",     # significant leading zero
    "Объём Мясса 125 г",     # spelling changed
    "Объём масса 125г",      # spacing changed
    "Вес Масса 125 г",       # context changed
    "Объём Macca 125 г",     # identical first pass
    None,
])
def test_second_reading_never_substitutes_different_copy_or_quantities(alternative):
    assert designer.second_reading("Объём Macca 125 г", alternative) is None


def test_suspect_language_retry_is_scoped_conservative_and_reversible(app, monkeypatch, tmp_path):
    first, second = "Пример Macca 0012 г", "Пример масса 0012 г"
    runs = []
    rows = ["level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"]
    for i, word in enumerate(first.split()):
        rows.append(f"5\t1\t1\t1\t1\t{i+1}\t{30 + 80*i}\t10\t70\t26\t97\t{word}")

    def read(image, **opts):
        runs.append((designer._OCR_LANGUAGE.get(), opts["args"]))
        return ("\n".join(rows) if len(runs) == 1 else second, image.size)

    monkeypatch.setattr(designer, "_run_tesseract_stdout", read)
    token = designer._OCR_LANGUAGE.set("eng+rus")
    try:
        result = designer._ocr_tsv_text_elements_from_image(Image.new("L", (600, 160)), app.template["label"])
        assert designer._OCR_LANGUAGE.get() == "eng+rus"
    finally:
        designer._OCR_LANGUAGE.reset(token)
    assert runs == [("eng+rus", ["--psm", "6", "tsv"]), ("rus", ["--psm", "7"])]
    designer._mark_review_candidates(result, "ocr_estimate")
    item, = designer.normalize_template({"label": app.template["label"], "elements": result})["elements"]
    assert item["text"] == first and item["ocr_alternative"] == second
    assert item["ocr_min_confidence"] == 97 and designer.review_state(item) == "재확인"
    app.elements[:] = [item]
    app.open_ocr_review_dialog()
    review = app.grab_current()
    app.update()
    entry = next(w for w in children(review) if isinstance(w, ttk.Entry))
    assert entry.get() == first
    press(review, "러시아어 후보 적용")
    assert entry.get() == second and item["text"] == first
    press(review, "처음 판독값으로 되돌리기")
    assert entry.get() == first
    press(review, "러시아어 후보 적용")
    press(review, "닫기")
    assert item["text"] == first and not item["review_confirmed"]
    app.open_print_dialog()
    review = app.grab_current()
    press(review, "러시아어 후보 적용")
    press(review, "선택 값 수정·확인")
    press(review, "닫기")
    assert item["text"] == second and item["review_confirmed"]
    dest = tmp_path / "다국어.cllabel"
    monkeypatch.setattr(designer.filedialog, "asksaveasfilename", lambda **kw: str(dest))
    assert app.save_template_as()
    restored, = designer.load_template_file(dest)["elements"]
    assert restored["text"] == second and "ocr_alternative" not in restored


def test_secondary_russian_read_has_bounded_budget_and_leaves_first_read_on_timeout(monkeypatch):
    rows = ["level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"]
    for n in range(1, 6):
        for i, text in enumerate(["Пример", "Macca"]):
            rows.append(f"5\t1\t1\t1\t{n}\t{i+1}\t{20+i*80}\t{12+n*30}\t70\t20\t94\t{text}")
    runs = []

    def read(image, **kwargs):
        runs.append(designer._OCR_LANGUAGE.get())
        return ("\n".join(rows), image.size) if len(runs) == 1 else None

    monkeypatch.setattr(designer, "_run_tesseract_stdout", read)
    token = designer._OCR_LANGUAGE.set("eng+rus")
    try:
        lines = designer._ocr_tsv_text_elements_from_image(Image.new("L", (620, 240)), {"width_mm": 60, "height_mm": 40})
        assert designer._OCR_LANGUAGE.get() == "eng+rus"
    finally:
        designer._OCR_LANGUAGE.reset(token)
    assert runs == ["eng+rus", "rus", "rus"]
    assert len(lines) == 5 and all(line["text"] == "Пример Macca" and "ocr_alternative" not in line for line in lines)
