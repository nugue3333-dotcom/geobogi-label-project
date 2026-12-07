from __future__ import annotations

import tkinter as tk
from pathlib import Path
from time import monotonic, sleep
from tkinter import font as tkfont
from tkinter import ttk

import pytest

from barcode_label_automation import label_designer_app, label_manager_app, settings_app, ui_window
from barcode_label_automation.settings_app import PrinterSettings, save_settings


WORK_AREA = ui_window.WorkArea(0, 0, 1024, 768)
EXPECTED_CLIENT_SIZE = (976, 720)


def _descendants(parent: tk.Misc) -> list[tk.Misc]:
    widgets: list[tk.Misc] = []
    for child in parent.winfo_children():
        widgets.append(child)
        widgets.extend(_descendants(child))
    return widgets


def _widgets_with_text(parent: tk.Misc, text: str) -> list[tk.Misc]:
    matches: list[tk.Misc] = []
    for widget in _descendants(parent):
        try:
            if str(widget.cget("text")) == text:
                matches.append(widget)
        except tk.TclError:
            continue
    return matches


def _window_with_title(parent: tk.Misc, title: str) -> tk.Toplevel:
    for widget in _descendants(parent):
        if isinstance(widget, tk.Toplevel) and widget.title() == title:
            return widget
    raise AssertionError(f"창을 찾을 수 없습니다: {title}")


def _settle(window: tk.Misc) -> None:
    window.update_idletasks()
    window.update()
    window.update_idletasks()


def _assert_visible_inside(window: tk.Misc, *widgets: tk.Misc) -> None:
    _settle(window)
    left = window.winfo_rootx()
    top = window.winfo_rooty()
    right = left + window.winfo_width()
    bottom = top + window.winfo_height()

    for widget in widgets:
        widget_left = widget.winfo_rootx()
        widget_top = widget.winfo_rooty()
        widget_right = widget_left + widget.winfo_width()
        widget_bottom = widget_top + widget.winfo_height()
        assert widget.winfo_ismapped(), f"{widget!s} is not mapped"
        assert left <= widget_left < widget_right <= right, (
            f"{widget!s} horizontal bounds {(widget_left, widget_right)} exceed {(left, right)}"
        )
        assert top <= widget_top < widget_bottom <= bottom, (
            f"{widget!s} vertical bounds {(widget_top, widget_bottom)} exceed {(top, bottom)}"
        )


def _assert_text_not_clipped(*widgets: tk.Misc) -> None:
    for widget in widgets:
        widget.update_idletasks()
        text = str(widget.cget("text"))
        style_name = str(widget.cget("style")) or widget.winfo_class()
        font_spec = ttk.Style(widget).lookup(style_name, "font")
        text_width = tkfont.Font(root=widget, font=font_spec).measure(text)
        assert widget.winfo_width() >= text_width + 24, (
            f"{widget!s} width {widget.winfo_width()} cannot fit {text!r} "
            f"({text_width}px text plus padding)"
        )


def _only_widget(window: tk.Misc, text: str) -> tk.Misc:
    matches = _widgets_with_text(window, text)
    assert len(matches) == 1, f"expected one {text!r} widget, found {len(matches)}"
    return matches[0]


@pytest.fixture
def large_font_work_area(monkeypatch: pytest.MonkeyPatch) -> None:
    original_tk_init = tk.Tk.__init__

    def scaled_tk_init(self: tk.Tk, *args: object, **kwargs: object) -> None:
        original_tk_init(self, *args, **kwargs)
        self.tk.call("tk", "scaling", 2.0)  # 144 DPI, equivalent to Windows 150%.

    monkeypatch.setattr(tk.Tk, "__init__", scaled_tk_init)
    monkeypatch.setattr(ui_window, "_primary_work_area", lambda _window: WORK_AREA)


def test_settings_and_manager_actions_stay_visible_at_150_percent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    large_font_work_area: None,
) -> None:
    config_path = tmp_path / "config.ini"
    save_settings(
        config_path,
        PrinterSettings(
            brand="tsc",
            mode="network",
            print_method="direct_thermal",
            ip="192.168.0.10",
            port=9100,
            windows_printer_name="auto",
            width_mm=60,
            height_mm=40,
            dpi=203,
            gap_mm=3,
        ),
    )
    monkeypatch.setattr(settings_app, "installed_printers", lambda: [])
    monkeypatch.setattr(settings_app, "load_header_logo", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(settings_app, "apply_window_icon", lambda *_args, **_kwargs: None)
    app = settings_app.SettingsApp(config_path)
    try:
        app.wait_window = lambda _window: None  # type: ignore[method-assign]
        app.db_headers = tuple(label_manager_app.DB_HEADERS)  # type: ignore[attr-defined]
        app.label_rows = [{"barcode": "001234"}]  # type: ignore[attr-defined]
        app._print_target_rows = lambda selected_only: app.label_rows  # type: ignore[attr-defined]
        app._is_template_only = lambda: False  # type: ignore[attr-defined]
        _settle(app)
        assert (app.winfo_width(), app.winfo_height()) == EXPECTED_CLIENT_SIZE
        label_manager_app.LabelManagerApp._configure_style(app)

        matches = [
            (0, {header: f"첫째 {header}" for header in app.db_headers}),
            (1, {header: f"둘째 {header}" for header in app.db_headers}),
        ]
        label_manager_app.LabelManagerApp._choose_db_matches(app, "중복값", matches)
        duplicate_dialog = _window_with_title(app, "중복 DB 항목 선택")
        _assert_visible_inside(
            duplicate_dialog,
            _only_widget(duplicate_dialog, "선택 메뉴"),
            _only_widget(duplicate_dialog, "취소"),
            _only_widget(duplicate_dialog, "확인"),
        )
        duplicate_dialog.destroy()

        label_manager_app.LabelManagerApp.ask_print_quantity(app, default_quantity=1)
        quantity_dialog = _window_with_title(app, "인쇄 매수 선택")
        _assert_visible_inside(
                quantity_dialog,
                _only_widget(quantity_dialog, "취소"),
                _only_widget(quantity_dialog, "인쇄 시작"),
            )
        quantity_dialog.destroy()

        settings_app.SettingsApp._configure_style(app)
        _settle(app)
        check_buttons = _widgets_with_text(app, "설정 점검")
        save_buttons = _widgets_with_text(app, "설정 저장")
        assert check_buttons and save_buttons
        bottom_check = max(check_buttons, key=lambda widget: widget.winfo_rooty())
        bottom_save = max(save_buttons, key=lambda widget: widget.winfo_rooty())
        assert isinstance(bottom_check, ttk.Button)
        assert isinstance(bottom_save, ttk.Button)
        _assert_visible_inside(app, bottom_check, bottom_save)
    finally:
        app.destroy()


def test_designer_toolbar_and_open_print_dialog_track_printer_changes(tmp_path, monkeypatch):
    from dataclasses import replace

    config = tmp_path / "config.ini"
    original = PrinterSettings(
        brand="bixolon", model="SLP-D420", mode="windows_raw", ip="192.168.0.50", port=9100,
        print_method="direct_thermal",
        windows_printer_name="BIXOLON SLP-D420", width_mm=60, height_mm=40, dpi=203, gap_mm=2,
    )
    save_settings(config, original)
    monkeypatch.setattr(label_designer_app, "get_windows_printer_port",
                        {"BIXOLON SLP-D420": "USB001", "TSC TTP-345": "USB002"}.get)
    monkeypatch.setattr(label_designer_app.LabelDesignerApp, "_offer_start_dialog", lambda self: None)
    app = label_designer_app.LabelDesignerApp(tmp_path, register_file_association=False)

    def wait_for_port(expected):
        deadline = monotonic() + 3
        while app.printer_port_var.get() != expected and monotonic() < deadline:
            _settle(app)
            sleep(0.02)
        assert app.printer_port_var.get() == expected

    try:
        buttons = [widget for widget in _descendants(app._designer_toolbar) if isinstance(widget, ttk.Button)]
        tools = {widget._tooltip_text: widget for widget in buttons}
        assert len(tools) == len(buttons)
        assert {"RFID", "이동", "텍스트 양쪽 맞춤"}.isdisjoint(tools)
        assert all(not widget.instate(("disabled",)) for widget in buttons if widget not in app._align_buttons)
        assert tools["텍스트"].cget("image") != tools["멀티라인 텍스트"].cget("image")
        before = len(app.elements)
        tools["텍스트"].invoke()
        tools["멀티라인 텍스트"].invoke()
        assert [item["type"] for item in app.elements[before:]] == ["text", "multiline_text"]
        assert "\n" in app.elements[-1]["text"]
        assert all(not widget.instate(("disabled",)) for widget in app._align_buttons)

        tools["인쇄"].invoke()
        dialog = _window_with_title(app, "인쇄")
        assert {str(app.printer_status_var), str(app.printer_model_var), str(app.printer_port_var)} <= {
            str(widget.cget("textvariable")) for widget in _descendants(dialog) if isinstance(widget, ttk.Label)
        }
        assert app.printer_status_var.get() == "BIXOLON SLP-D420"
        wait_for_port("USB001")
        changed = replace(original, brand="tsc", model="TTP-345", windows_printer_name="TSC TTP-345")
        save_settings(config, changed)
        wait_for_port("USB002")
        assert app.printer_status_var.get() == "TSC TTP-345"
        assert app.printer_model_var.get() == "TSC / TTP-345"
        assert dialog.winfo_exists()

        save_settings(config, replace(changed, mode="network", ip="192.168.0.88"))
        wait_for_port("192.168.0.88:9100")
        assert app.printer_status_var.get() == "TTP-345"
        _only_widget(dialog, "취소").invoke()
        assert not dialog.winfo_exists()
    finally:
        app.destroy()


def test_designer_dialog_actions_stay_visible_at_150_percent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    large_font_work_area: None,
) -> None:
    monkeypatch.setattr(label_designer_app, "load_header_logo", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(label_designer_app, "apply_window_icon", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(label_designer_app.LabelDesignerApp, "_apply_window_icon", lambda _self: None)
    monkeypatch.setattr(label_designer_app, "_available_font_names", lambda _root: ["Malgun Gothic"])
    app = label_designer_app.LabelDesignerApp(tmp_path)
    try:
        app.wait_window = lambda _window: None  # type: ignore[method-assign]
        _settle(app)
        assert (app.winfo_width(), app.winfo_height()) == EXPECTED_CLIENT_SIZE
        tool_action_labels = (
            "텍스트",
            "여러 줄",
            "1D 바코드",
            "2D 코드",
            "그림",
            "도안 불러오기",
            "도안 적용",
            "박스",
            "선",
            "표",
        )
        main_action_labels = (
            "새로 만들기", "열기", "저장", "용지 설정", "데이터베이스 연결", "인쇄", "미리보기",
            "잘라내기", "복사", "붙여넣기", "실행 취소", "다시 실행",
            "선택 해제", "삭제", "멀티라인 텍스트", "바코드", "텍스트", "선", "사각형", "그림", "OCR 도안 인식",
            "표", "격자 표시/숨기기", "확대", "축소", "화면 맞춤", "왼쪽 맞춤", "위쪽 맞춤",
        )
        icon_buttons = [
            widget for widget in _descendants(app._designer_toolbar)
            if getattr(widget, "_tooltip_text", None) in main_action_labels and widget.winfo_ismapped()
        ]
        assert {widget._tooltip_text for widget in icon_buttons} == set(main_action_labels)
        _assert_visible_inside(app, *icon_buttons)
        assert not _widgets_with_text(app, "개체 속성")
        assert not _widgets_with_text(app, "선택 개체 편집")
        assert not _widgets_with_text(app, "정밀 편집")
        assert not _widgets_with_text(app, "편집·이동")
        assert not app._tools_card.winfo_ismapped()
        assert not app._properties_card.winfo_ismapped()
        app.toggle_side_panel("tools")
        tools_canvas = next(
            widget for widget in _descendants(app._tools_card)
            if isinstance(widget, tk.Canvas)
        )
        scroll_height = max(1, tools_canvas.bbox("all")[3])
        for text in tool_action_labels:
            matches = _widgets_with_text(app, text)
            assert matches, f"도구를 찾을 수 없습니다: {text}"
            button = matches[0]
            tools_canvas.yview_moveto(min(1.0, max(0.0, button.winfo_y() / scroll_height - 0.1)))
            _assert_visible_inside(app, button)
            _assert_text_not_clipped(button)
        app.toggle_side_panel("tools")

        app.data_source_path = tmp_path / "barcode_db.xlsx"
        app.data_source_headers = ("barcode", "item_name")
        app.db_rows = [{"barcode": "001234", "item_name": "대형 글꼴 테스트"}]
        app.preview_row = app.db_rows[0]
        app.open_data_source_window()
        data_dialog = _window_with_title(app, "레코드 선택")
        _assert_visible_inside(
            data_dialog,
            _only_widget(data_dialog, "전체 선택"),
            _only_widget(data_dialog, "선택 해제"),
            _only_widget(data_dialog, "새로고침"),
            _only_widget(data_dialog, "적용"),
            _only_widget(data_dialog, "취소"),
        )
        app.close_data_source_window()

        app.open_template_window()
        template_dialog = _window_with_title(app, "파일")
        _assert_visible_inside(
            template_dialog,
            *[
                _only_widget(template_dialog, text)
                for text in (
                    "저장",
                    "다른 이름으로 저장",
                    "기존 파일 불러오기",
                    "닫기",
                )
            ],
        )
        app.close_template_window()

        app.ask_print_quantity()
        quantity_dialog = _window_with_title(app, "인쇄 매수 선택")
        _assert_visible_inside(
            quantity_dialog,
            _only_widget(quantity_dialog, "취소"),
            _only_widget(quantity_dialog, "인쇄 시작"),
        )
    finally:
        app.destroy()


def test_recognition_review_all_button_confirms_draft_at_150_percent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    large_font_work_area: None,
) -> None:
    monkeypatch.setattr(label_designer_app, "load_header_logo", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(label_designer_app, "apply_window_icon", lambda *_args, **_kwargs: None)
    app = label_designer_app.LabelDesignerApp(tmp_path)
    try:
        app.elements = [
            label_designer_app._element("text", "상품", 2, 2, 20, 5),
            label_designer_app._element("barcode", "001234", 2, 10, 20, 8),
        ]
        for element in app.elements:
            element.update(review_source="ocr_estimate", review_confirmed=False)
        app.open_ocr_review_dialog()
        dialog = _window_with_title(app, "인식 값 전체 확인")
        _settle(dialog)
        all_button = _only_widget(dialog, "전체 값 확인")
        _assert_visible_inside(dialog, all_button, _only_widget(dialog, "선택 값 수정·확인"), _only_widget(dialog, "닫기"))
        _assert_text_not_clipped(all_button)
        entry = next(widget for widget in _descendants(dialog) if isinstance(widget, ttk.Entry))
        entry.delete(0, "end")
        entry.insert(0, "수정 상품명")
        all_button.invoke()
        assert app.elements[0]["text"] == "수정 상품명"
        assert all(element["review_confirmed"] for element in app.elements)
        assert app.elements[1]["text"] == "001234"
        dialog.destroy()
    finally:
        app.destroy()


def test_manager_main_workflow_actions_stay_visible_at_150_percent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    large_font_work_area: None,
) -> None:
    monkeypatch.setattr(label_manager_app, "load_header_logo", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(label_manager_app, "apply_window_icon", lambda *_args, **_kwargs: None)
    app = label_manager_app.LabelManagerApp(tmp_path)
    try:
        _settle(app)
        assert (app.winfo_width(), app.winfo_height()) == EXPECTED_CLIENT_SIZE
        for text in ("상품 엑셀 연결", "저장", "도안 선택", "미리보기"):
            candidates = _widgets_with_text(app, text)
            visible = [widget for widget in candidates if widget.winfo_ismapped() and widget in app._toolbar_buttons]
            assert visible, f"상단 업무 명령이 없습니다: {text}"
            _assert_visible_inside(app, *visible)
            _assert_text_not_clipped(*visible)
        assert len(app._toolbar_buttons) == 5
        assert not app._workflow_card.winfo_ismapped()
        assert set(app.suite_menus) == {"파일", "보기", "인쇄", "도움말"}
        print_actions = [widget for widget in app._toolbar_buttons if str(widget.cget("text")).endswith("건 인쇄")]
        assert print_actions
        _assert_visible_inside(app, *print_actions)
        _assert_text_not_clipped(*print_actions)
    finally:
        app.destroy()
def test_designer_clipboard_shared_paper_and_unlimited_quantity(tmp_path, monkeypatch):
    from configparser import ConfigParser
    from barcode_label_automation.config import DEFAULTS
    from barcode_label_automation.label_media import save_label_size, write_config_atomic
    parser = ConfigParser()
    parser.read_dict(DEFAULTS)
    parser.set('printer', 'mode', 'network')
    parser.set('printer', 'ip', '127.0.0.1')
    parser.set('label', 'width_mm', '50')
    parser.set('label', 'height_mm', '40')
    write_config_atomic(tmp_path / 'config.ini', parser)
    monkeypatch.setattr(label_designer_app.LabelDesignerApp, '_offer_start_dialog', lambda self: None)
    app = label_designer_app.LabelDesignerApp(tmp_path, register_file_association=False)
    try:
        _settle(app)
        assert len(app._tool_icons) == 8
        assert all(
            any(str(widget.cget('image')) for widget in _widgets_with_text(app, text))
            for text in ('텍스트', '여러 줄', '1D 바코드', '2D 코드', '그림', '박스', '선', '표')
        )
        assert not _widgets_with_text(app, '크기 적용')
        assert any(getattr(widget, '_tooltip_text', None) == '인쇄' for widget in _descendants(app))
        element = label_designer_app._element('text', '001234', 2, 2, 20, 5, field='barcode')
        app.elements = [element]
        app.selected_id = element['id']
        app.selected_ids = {element['id']}
        app.redraw()
        app.canvas.focus_force()
        app.canvas.event_generate('<Control-c>')
        _settle(app)
        app.canvas.event_generate('<Control-v>')
        _settle(app)
        assert len(app.elements) == 2
        assert app.elements[1]['text'] == '001234'
        assert app.elements[1]['field'] == 'barcode'
        assert app.elements[1]['id'] != element['id']
        app.undo()
        assert len(app.elements) == 1
        app.redo()
        assert len(app.elements) == 2
        entry = ttk.Entry(app)
        entry.pack()
        _settle(app)
        entry.focus_force()
        app.clipboard_clear()
        app.clipboard_append('일반 글자')
        entry.event_generate('<Control-v>')
        _settle(app)
        assert entry.get() == '일반 글자'
        assert len(app.elements) == 2
        entry.destroy()
        before = [(e['x'], e['y'], e['width'], e['height']) for e in app.elements]
        save_label_size(tmp_path / 'config.ini', 70, 60)
        app._poll_printer_media()
        assert app.template['label'] == {'width_mm': 70, 'height_mm': 60}
        assert '70' in app.media_summary_var.get()
        assert before == [(e['x'], e['y'], e['width'], e['height']) for e in app.elements]
        monkeypatch.setattr(app, '_confirm_media_overflow', lambda *_a, **_kw: False)
        save_label_size(tmp_path / 'config.ini', 10, 10)
        app._poll_printer_media()
        assert app.template['label'] == {'width_mm': 70, 'height_mm': 60}
        assert not app._ensure_media_before_output()
        app._quantity_target_count = 3
        def choose_quantity():
            dialog = _window_with_title(app, '인쇄 매수 선택')
            quantity_entry = next(w for w in _descendants(dialog) if isinstance(w, ttk.Entry))
            quantity_entry.delete(0, 'end')
            quantity_entry.insert(0, '10000')
            assert any('총 30000장' in str(w.cget('text')) for w in _descendants(dialog) if isinstance(w, ttk.Label))
            _only_widget(dialog, '인쇄 시작').invoke()
        app.after(50, choose_quantity)
        assert app.ask_print_quantity() == 10000
        import json
        save_label_size(tmp_path / 'config.ini', 70, 60)
        app._poll_printer_media()
        path = tmp_path / 'another.cllabel'
        payload = label_designer_app.default_template(80, 70)
        payload['elements'] = [label_designer_app._element('text', '저장 도안', 2, 2, 20, 5)]
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        original_bytes = path.read_bytes()
        previous_path = app.template_path
        monkeypatch.setattr(label_designer_app.messagebox, 'askyesnocancel', lambda *_a, **_kw: None)
        app.open_template_path(path)
        assert app.template_path == previous_path
        monkeypatch.setattr(label_designer_app.messagebox, 'askyesnocancel', lambda *_a, **_kw: False)
        app.open_template_path(path)
        assert app.template['label'] == {'width_mm': 70, 'height_mm': 60, 'print_orientation': 'normal'}
        assert path.read_bytes() == original_bytes
        assert app._has_unsaved_changes()
        app.undo()
        assert app.template['label'] == {'width_mm': 80, 'height_mm': 70}
        monkeypatch.setattr(label_designer_app.messagebox, 'askyesnocancel', lambda *_a, **_kw: True)
        app.open_template_path(path)
        from barcode_label_automation.label_media import read_label_size
        assert read_label_size(tmp_path / 'config.ini') == (80, 70)
        assert path.read_bytes() == original_bytes
    finally:
        app.destroy()


def test_print_settings_applies_the_windows_queue_and_keeps_document_size_separate(tmp_path, monkeypatch):
    from barcode_label_automation import integrated_printer_settings as integrated
    from barcode_label_automation.config import load_config

    monkeypatch.setattr(label_designer_app.LabelDesignerApp, "_offer_start_dialog", lambda self: None)
    monkeypatch.setattr(label_designer_app, "get_windows_printer_port", lambda name: "USB002")
    monkeypatch.setattr(integrated, "enumerate_windows_printers", lambda: [
        integrated.WindowsPrinter("TSC 포장실", "TSC TTP-247", "USB002", 300),
        integrated.WindowsPrinter("TSC 출고실", "TSC TTP-247", "USB003", None),
    ])
    warnings = []
    monkeypatch.setattr(integrated.messagebox, "showwarning", lambda *args, **kwargs: warnings.append(args))
    config_path = tmp_path / "config.ini"
    save_settings(config_path, PrinterSettings("tsc", "network", "direct_thermal", "127.0.0.1",
                                               9100, "auto", 100, 50, 203, 3))
    app = label_designer_app.LabelDesignerApp(tmp_path, register_file_association=False)

    def settings_dialog():
        _only_widget(print_dialog, "프린터 선택").invoke()
        popup = _window_with_title(print_dialog, "프린터·용지 설정")
        deadline = monotonic() + 3
        while not popup.printer_names and monotonic() < deadline:
            _settle(app)
            sleep(0.02)
        assert popup.printer_names == ["TSC 포장실", "TSC 출고실"]
        return popup

    try:
        app.open_print_dialog()
        print_dialog = _window_with_title(app, "인쇄")
        popup = settings_dialog()
        original = config_path.read_bytes()
        popup.printer_box.current(1)
        popup._select_queue()
        assert popup.dpi_var.get() == ""
        assert not popup.save_to_file()
        assert warnings and config_path.read_bytes() == original
        _only_widget(popup, "취소").invoke()
        assert app.grab_current() == print_dialog

        popup = settings_dialog()
        popup.printer_box.current(0)
        popup._select_queue()
        assert "USB002" in popup.driver_var.get() and popup.dpi_var.get() == "300"
        popup.width_var.set("85")
        popup.height_var.set("45")
        popup.print_speed_var.set("5")
        popup.print_density_var.set("10")
        popup.media_handling_var.set(settings_app.MEDIA_HANDLING_LABELS["cutter"])
        _only_widget(popup, "적용").invoke()
        assert print_dialog.winfo_exists() and app.grab_current() == print_dialog
        assert app.printer_status_var.get() == "TSC 포장실"
        assert app.printer_model_var.get() == "TSC / TTP-247"
        config = load_config(config_path)
        assert (config.printer.print_speed, config.printer.print_density, config.printer.media_handling) == (5, 10, "cutter")
        assert (app.template["label"]["width_mm"], app.template["label"]["height_mm"]) == (85, 45)
        assert (config.label.width_mm, config.label.height_mm, config.label.dpi) == (100, 50, 300)
        assert app._ensure_media_before_output()
        assert app.template["label"]["width_mm"] == 85
        app.undo()
        assert app.template["label"]["width_mm"] == 100

        popup = settings_dialog()
        popup.printer_box.current(1)
        popup._select_queue()
        assert popup.dpi_var.get() == ""
        popup.printer_box.current(0)
        popup._select_queue()
        assert (popup.dpi_var.get(), popup.print_speed_var.get(), popup.print_density_var.get()) == ("300", "5", "10")
        assert popup.media_handling_var.get() == settings_app.MEDIA_HANDLING_LABELS["cutter"]
        popup.destroy()
        print_dialog.destroy()
        app.open_paper_settings()
        popup = _window_with_title(app, "프린터·용지 설정")
        assert popup.notebook.tab(popup.notebook.select(), "text") == "용지·레이아웃"
        popup.width_var.set("80")
        popup.use_as_default_var.set(True)
        assert popup.save_to_file()
        assert load_config(config_path).label.width_mm == 80
        app.open_printer_settings()
        # Closing the editor before the queue refresh callback fires must also
        # destroy the child dialog and all of its Tcl commands.
        assert _window_with_title(app, "프린터·용지 설정")._scan_after is not None
    finally:
        app.destroy()
