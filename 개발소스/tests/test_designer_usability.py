from __future__ import annotations

import copy
import inspect
import json
import threading
from configparser import ConfigParser
from pathlib import Path

import pytest

from barcode_label_automation import label_designer_app as designer_app
from barcode_label_automation.designer_clipboard import PREFIX, clone_objects, decode_objects, encode_objects
from barcode_label_automation.designer_print_dispatch import send_prepared_jobs
from barcode_label_automation.label_designer_app import LabelDesignerApp, _element, default_template
from barcode_label_automation.label_media import outside_elements, read_label_size, save_label_size, write_config_atomic
from barcode_label_automation.print_progress import PrintProgress
from barcode_label_automation.tool_icons import TOOL_ICON_NAMES, render_tool_icon


def test_clipboard_snapshot_preserves_image_db_and_leading_zero(tmp_path):
    elements = [_element('barcode', '001234', 2, 3, 20, 10, field='barcode'),
                _element('image', '', 25, 3, 10, 10)]
    elements[1]['image_path'] = 'assets/sample.png'
    for element in elements:
        element['group_id'] = 'original'
    value = encode_objects(elements, tmp_path)
    elements[0]['text'] = 'changed'
    result = clone_objects(decode_objects(value), 50, 40)
    assert result[0]['text'] == '001234'
    assert result[0]['field'] == 'barcode'
    assert result[1]['image_path'] == str((tmp_path / 'assets/sample.png').resolve())
    assert result[0]['group_id'] == result[1]['group_id'] != 'original'
    assert result[0]['id'] != elements[0]['id']
    assert result[1]['x'] - result[0]['x'] == 23


@pytest.mark.parametrize('offset', [2, 4, 8, 20])
def test_group_spacing_at_edge_never_changes(offset):
    elements = [_element('text', 'A', 30, 30, 10, 5), _element('text', 'B', 40, 35, 10, 5)]
    before = copy.deepcopy(elements)
    result = clone_objects(elements, 50, 40, offset)
    assert elements == before
    assert result[1]['x'] - result[0]['x'] == 10
    assert result[1]['y'] - result[0]['y'] == 5
    assert not outside_elements(result, 50, 40)


@pytest.mark.parametrize('value', ['plain text', PREFIX + '{}', PREFIX + '[]', PREFIX + '[null]',
    PREFIX + '[{"type":"text","x":true,"y":0,"width":1,"height":1}]',
    PREFIX + '[{"type":"text","x":NaN,"y":0,"width":1,"height":1}]'])
def test_invalid_clipboard_is_rejected(value):
    with pytest.raises(ValueError):
        decode_objects(value)


def test_nonfinite_nested_clipboard_value_is_rejected():
    with pytest.raises(ValueError):
        decode_objects(PREFIX + '[{"type":"text","x":0,"y":0,"width":1,"height":1,"font_size":Infinity}]')


def test_oversize_copy_does_not_distort_to_fit():
    with pytest.raises(ValueError, match='현재 라벨보다'):
        clone_objects([_element('text', 'large', 0, 0, 80, 20)], 50, 40)


@pytest.mark.parametrize('name', TOOL_ICON_NAMES)
@pytest.mark.parametrize('size', [24, 30, 36])
def test_tool_icons_have_actual_graphics_at_each_scale(name, size):
    image = render_tool_icon(name, size)
    assert image.size == (size, size)
    assert image.getbbox() is not None
    assert image.mode == 'RGBA'


def _config(path):
    from barcode_label_automation.config import DEFAULTS
    parser = ConfigParser()
    parser.read_dict(DEFAULTS)
    parser.set('printer', 'mode', 'network')
    parser.set('printer', 'ip', '127.0.0.1')
    write_config_atomic(path, parser)
    return parser


def test_shared_paper_save_preserves_all_other_config_sections(tmp_path):
    path = tmp_path / 'config.ini'
    parser = _config(path)
    old = {s: dict(parser[s]) for s in parser.sections() if s != 'label'}
    save_label_size(path, 100, 80)
    assert read_label_size(path) == (100, 80)
    parser.read(path, encoding='utf-8-sig')
    assert {s: dict(parser[s]) for s in parser.sections() if s != 'label'} == old
    assert not list(tmp_path.glob('.label-settings-*.tmp'))


@pytest.mark.parametrize('value', [0, -1, 301, True, float('nan'), float('inf')])
def test_invalid_paper_size_cannot_modify_settings(tmp_path, value):
    path = tmp_path / 'config.ini'
    _config(path)
    before = path.read_bytes()
    with pytest.raises((ValueError, OverflowError)):
        save_label_size(path, value, 40)
    assert path.read_bytes() == before


def test_mid_job_stop_keeps_unsent_commands_pending(tmp_path):
    jobs = [b'first', b'second', b'third']
    progress = PrintProgress.open_for_job(tmp_path / 'progress.json', jobs, 'utf-8', {})
    cancel = threading.Event()
    sent = []
    def sender(payload):
        sent.append(payload)
        cancel.set()
    result = send_prepared_jobs(jobs, [10000, 101, 1001], progress, sender, cancel)
    assert result.cancelled and result.sent_labels == 10000 and result.sent_jobs == 1
    assert sent == [b'first']
    assert progress.sent_indexes == [1]
    assert progress.pending_indexes == [2, 3]


def test_handled_transport_failure_is_not_a_success_and_never_auto_retries(tmp_path):
    jobs = [b'first', b'second']
    progress = PrintProgress.open_for_job(tmp_path / 'progress.json', jobs, 'utf-8', {})
    calls = []
    def sender(payload):
        calls.append(payload)
        if payload == b'second':
            raise OSError('offline')
    result = send_prepared_jobs(jobs, [101, 1001], progress, sender, threading.Event())
    assert isinstance(result.error, OSError)
    assert result.sent_jobs == 1 and result.sent_labels == 101
    assert calls == jobs
    assert progress.pending_indexes == []
    assert progress.unknown_indexes == [2]


@pytest.mark.parametrize('quantity', [1, 100, 101, 1000, 1001, 10000])
@pytest.mark.parametrize('language,marker', [('tspl', b'PRINT 1,'), ('zpl', b'^PQ'), ('slcs', b'P')])
def test_designer_commands_retain_requested_quantity(quantity, language, marker):
    from types import SimpleNamespace
    app = LabelDesignerApp.__new__(LabelDesignerApp)
    app.template = default_template(50, 40)
    app.elements = [_element('text', '001234', 2, 2, 15, 5)]
    config = SimpleNamespace(printer=SimpleNamespace(language=language, command_encoding='utf-8',
        print_orientation='normal', print_method='direct_thermal', media_handling='tear_off', speed=4, density=8,
        print_speed=4, print_density=8), label=SimpleNamespace(dpi=203, gap_mm=2, media_type='gap'))
    payload = app.render_designer_print_command(config, {'barcode': '001234'}, quantity)
    assert marker + str(quantity).encode('ascii') in payload


def test_font_registry_skips_missing_user_font_directory(tmp_path, monkeypatch):
    system_fonts = tmp_path / 'system-fonts'
    system_fonts.mkdir()
    monkeypatch.setattr(
        designer_app,
        '_windows_font_directories',
        lambda: (tmp_path / 'missing-user-fonts', system_fonts),
    )
    monkeypatch.setattr(designer_app, '_FONT_REGISTRY_CACHE', None)

    assert designer_app._font_registry()


def test_windows_queue_port_uses_spooler_port_and_closes_handle(monkeypatch):
    import sys
    from types import SimpleNamespace
    from barcode_label_automation.printers.windows_raw import get_port_name

    handle = object()
    closed = []
    def get_printer(opened, level):
        assert opened is handle and level == 2
        return {"pPrinterName": "TSC TTP-345", "pPortName": "USB002"}

    spooler = SimpleNamespace(OpenPrinter=lambda name: handle, GetPrinter=get_printer, ClosePrinter=closed.append)
    monkeypatch.setitem(sys.modules, "win32print", spooler)
    monkeypatch.setitem(sys.modules, "pywintypes", SimpleNamespace(error=OSError))
    assert get_port_name("TSC TTP-345") == "USB002"
    assert closed == [handle]

    def unavailable(*args):
        raise OSError("offline")
    spooler.GetPrinter = unavailable
    assert get_port_name("TSC TTP-345") == ""
    assert closed == [handle, handle]


def test_designer_main_menu_has_seven_groups_and_nested_file_actions():
    source = inspect.getsource(LabelDesignerApp._build_ui)
    for title in ('파일(F)', '편집(E)', '객체(O)', '데이터베이스(D)', '설정(S)', '보기(V)', '도움말(H)'):
        assert f'("{title}", (' in source
    assert '("인쇄", (' not in source
    assert '("가져오기", (' in source
    assert '("내보내기...", (' in source
    assert '"RFID(F)"' not in source
    assert 'style="AlignToolbar.TFrame"' in source
    assert 'textvariable=self.paper_status_var' in source


def _fake_designer(elements):
    from types import SimpleNamespace
    app = LabelDesignerApp.__new__(LabelDesignerApp)
    app.elements = elements
    app.selected_id = str(elements[0]['id'])
    app.selected_ids = {str(element['id']) for element in elements}
    app.status_var = SimpleNamespace(set=lambda _value: None)
    app.load_selected_properties = lambda: None
    app.redraw = lambda: None
    return app


def test_designer_align_edges_and_rotate_selected():
    elements = [
        dict(_element('text', 'A', 2, 3, 10, 5), id='a'),
        dict(_element('text', 'B', 20, 15, 8, 4), id='b'),
    ]
    app = _fake_designer(elements)
    app.align_selected_right()
    assert [element['x'] for element in elements] == [18, 20]
    app.align_selected_bottom()
    assert [element['y'] for element in elements] == [14, 15]
    app.align_selected_top()
    assert [element['y'] for element in elements] == [14, 14]
    app.rotate_selected(90)
    assert [element['rotation'] for element in elements] == [90, 90]
    app.rotate_selected(-90)
    assert [element['rotation'] for element in elements] == [0, 0]


def test_designer_cut_only_deletes_after_successful_copy():
    app = _fake_designer([dict(_element('text', 'A', 2, 3, 10, 5), id='a')])
    deleted = []
    app.delete_selected = lambda: deleted.append(True)
    app.copy_selected = lambda: False
    app.cut_selected()
    assert deleted == []
    app.copy_selected = lambda: True
    app.cut_selected()
    assert deleted == [True]


def test_designer_toolbar_text_format_applies_to_selected_text():
    from types import SimpleNamespace
    element = dict(_element('text', '001234', 2, 3, 20, 5), id='a')
    app = _fake_designer([element])
    app.font_name_var = SimpleNamespace(get=lambda: 'Consolas')
    app.font_var = SimpleNamespace(get=lambda: '14')
    app.apply_toolbar_text_format(align='center')
    assert element['font_name'] == 'Consolas'
    assert element['font_size'] == 14
    assert element['align'] == 'center'
    assert element['text'] == '001234'


def test_reference_property_keys_survive_normalize_and_render():
    element = _element('text', '{{item_name}}', 5, 5, 22, 5, field='item_name', font_size=12)
    element.update(bold=True, italic=True, underline=True, text_color='#ff0000',
                   prefix='[', suffix=']',
                   serialization={'mode': 'increase', 'step': 2, 'preserve_length': True})
    normalized = designer_app._normalize_element(element)
    assert normalized['bold'] is True and normalized['italic'] is True
    assert normalized['underline'] is True and normalized['text_color'] == '#ff0000'
    assert normalized['prefix'] == '[' and normalized['suffix'] == ']'
    assert normalized['serialization']['mode'] == 'increase'
    assert designer_app.render_element_text(element, {'item_name': '예시'}) == '[예시]'
    assert designer_app._serialization_summary(element['serialization']) == '증가 · 2씩'
    assert designer_app._serialization_examples('001247', element['serialization'])[:3] == [
        '001247', '001249', '001251']


def test_shape_property_keys_survive_normalize():
    element = _element('box', '', 5, 5, 20, 10)
    element.update(stroke_color='#000000', line_style='dash',
                   fill_enabled=True, fill_color='#ffee00')
    normalized = designer_app._normalize_element(element)
    assert normalized['stroke_color'] == '#000000'
    assert normalized['line_style'] == 'dash'
    assert normalized['fill_enabled'] is True and normalized['fill_color'] == '#ffee00'
    assert designer_app._canvas_dash(element) == (6, 4)


def test_reference_property_dialogs_route_by_type():
    source = inspect.getsource(LabelDesignerApp.open_element_editor)
    for opener in ('_open_text_properties', '_open_barcode_properties',
                   '_open_shape_properties', '_open_table_dialog'):
        assert opener in source
    add_source = inspect.getsource(LabelDesignerApp.add_element)
    assert '_open_table_dialog' in add_source


def test_multi_column_layout_round_trips_and_repeats_first_column():
    template = default_template(100, 50)
    template["label"].update(columns=3, column_gap_mm=5)
    normalized = designer_app.normalize_template(template)
    label = normalized["label"]
    element = {"x": 2, "width": 10}
    placements = designer_app._column_print_elements(label, [element])
    assert [item["x"] for item in placements] == [2, 37, 72]
    assert element["x"] == 2


def test_multi_column_layout_leaves_explicit_columns_and_rejects_crossing():
    label = {"width_mm": 100, "columns": 3, "column_gap_mm": 5}
    placements = [{"x": 2, "width": 10}, {"x": 72, "width": 10}]
    assert designer_app._column_print_elements(label, placements) == placements
    with pytest.raises(ValueError, match="경계"):
        designer_app._column_print_elements(label, [{"x": 25, "width": 10}])


def test_document_tab_switch_stashes_current_state_before_restore(monkeypatch):
    app = LabelDesignerApp.__new__(LabelDesignerApp)
    app._active_document_tab = 0
    app._document_tabs = [{}, {"title": "두 번째"}]
    edited = {"title": "첫 번째", "elements": [{"text": "미저장"}]}
    monkeypatch.setattr(app, "_tab_switch_allowed", lambda: True)
    monkeypatch.setattr(app, "_stash_document_tab", lambda: edited)
    calls = []
    monkeypatch.setattr(app, "_restore_document_tab", calls.append)
    app._switch_document_tab(1)
    assert app._document_tabs[0] == edited
    assert calls == [1]


def test_paper_layout_settings_survive_reload_and_validate_margins():
    template = default_template(100, 50)
    template["label"].update(columns=3, column_gap_mm=4, margin_left_mm=6, margin_right_mm=6,
                             margin_top_mm=2, paper_shape="ellipse",
                             paper_background="#336699", print_background=True)
    label = designer_app.normalize_template(template)["label"]
    assert designer_app._label_margins(label) == (6, 2, 6, 0)
    assert designer_app._label_columns(label) == (3, 4, pytest.approx(80 / 3))
    page = designer_app._paper_background_image(label, (100, 50), 1)
    assert page.getpixel((50, 25)) == (51, 102, 153)
    assert page.getpixel((0, 0)) == (255, 255, 255)
    label["print_background"] = False
    assert designer_app._paper_background_image(label, (100, 50), 1).getpixel((50, 25)) == (255, 255, 255)
    with pytest.raises(ValueError, match="여백"):
        designer_app._column_print_elements(label, [{"x": 7, "y": 1, "width": 3, "height": 3}])
    with pytest.raises(ValueError, match="여백"):
        designer_app._label_margins(dict(label, margin_left_mm=100))


def test_russian_ocr_selects_bundled_models_and_preserves_text(tmp_path):
    for language in ("rus", "eng"):
        (tmp_path / f"{language}.traineddata").touch()
    token = designer_app._OCR_LANGUAGE.set("rus+eng")
    try:
        assert designer_app._tesseract_language(tmp_path) == "rus+eng"
    finally:
        designer_app._OCR_LANGUAGE.reset(token)

    words = [
        {"text": "Номинальная", "left": 0, "right": 40, "top": 0, "bottom": 10},
        {"text": "масса:", "left": 43, "right": 65, "top": 0, "bottom": 10},
        {"text": "180", "left": 68, "right": 83, "top": 0, "bottom": 10},
        {"text": "г", "left": 86, "right": 90, "top": 0, "bottom": 10},
    ]
    text = designer_app._join_ocr_words(words)
    assert text == "Номинальная масса: 180 г"
    assert designer_app._clean_design_ocr_line_text(text) == text
    element = {"type": "text", "text": text}
    designer_app._mark_review_candidates([element], "ocr_estimate")
    assert element["font_name"] == "Arial"
    assert element["review_confirmed"] is False


def test_russian_text_analysis_uses_decoded_barcodes_only(monkeypatch):
    from PIL import Image

    line = {"type": "text", "text": "Номинальная масса: 180 г"}
    code = {"type": "barcode", "text": "001247"}
    boxes = ((1, 2, 3, 4),)
    monkeypatch.setattr(designer_app, "_decoded_barcode_elements_from_image", lambda *_: ([code], boxes))

    def recognized_lines(*_args, **kwargs):
        assert kwargs["exclude_pixel_boxes"] == boxes
        return [line]

    monkeypatch.setattr(designer_app, "_ocr_tsv_text_elements_from_image", recognized_lines)
    token = designer_app._OCR_LANGUAGE.set("rus+eng")
    try:
        elements = designer_app._design_template_elements_upright(
            Image.new("RGB", (80, 40), "white"), {"width_mm": 80, "height_mm": 40})
    finally:
        designer_app._OCR_LANGUAGE.reset(token)
    assert elements == [line, code]
    assert line["review_source"] == "ocr_estimate"
    assert code["review_source"] == "code_read"


@pytest.mark.parametrize(("language", "text", "font"), [
    ("jpn", "原材料名：食塩 180 g", "Noto Sans CJK JP"),
    ("chi_sim", "净含量：180 克", "Noto Sans CJK SC"),
    ("chi_tra", "淨含量：180 克", "Noto Sans CJK TC"),
])
def test_cjk_ocr_keeps_label_text_and_uses_matching_font(language, text, font):
    assert language in designer_app.OCR_LANGUAGE_OPTIONS.values()
    token = designer_app._OCR_LANGUAGE.set(language)
    try:
        assert "180" in designer_app._clean_design_ocr_line_text(text)
        assert designer_app._clean_design_ocr_line_text(text) == text.replace("：", ":")
        element = {"type": "text", "text": text}
        designer_app._mark_review_candidates([element], "ocr_estimate")
        assert element["font_name"] == font
    finally:
        designer_app._OCR_LANGUAGE.reset(token)


def test_default_ocr_choice_includes_korean_and_english_models(tmp_path):
    assert next(iter(designer_app.OCR_LANGUAGE_OPTIONS)) == "한국어"
    assert designer_app.OCR_LANGUAGE_OPTIONS["한국어"] == "kor+eng"
    for language in ("kor", "eng"):
        (tmp_path / f"{language}.traineddata").touch()
    assert designer_app._tesseract_language(tmp_path) == "kor+eng"


@pytest.mark.parametrize("quantity, expected", [(1, [(1, 1)]), (3, [(3, 1)]), (7, [(3, 2), (1, 1)])])
def test_multi_column_command_prints_requested_label_count(tmp_path, monkeypatch, quantity, expected):
    from barcode_label_automation import templates
    from barcode_label_automation.config import load_config

    path = tmp_path / "config.ini"
    _config(path)
    save_label_size(path, 100, 50)
    config = load_config(path)
    app = LabelDesignerApp.__new__(LabelDesignerApp)
    app.template = default_template(100, 50)
    app.template["label"].update(columns=3, column_gap_mm=5)
    app.elements = [_element("line", "", 2, 3, 15, 1)]
    calls = []

    def bitmap(page, settings, copies):
        width, height = page.size
        slots = sum(
            page.crop((round(width * i / 3), 0, round(width * (i + 1) / 3), height))
            .convert("L").getextrema()[0] < 255
            for i in range(3)
        )
        calls.append((slots, copies))
        return b"sheet"

    monkeypatch.setattr(templates, "render_media_bitmap", bitmap)
    assert app.render_designer_print_command(config, {}, quantity) == b"sheet" * len(expected)
    assert calls == expected
