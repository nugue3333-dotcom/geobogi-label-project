"""Real DB → inline edit → selected row → saved queue acceptance."""
import json
from pathlib import Path
import pytest
import zxingcpp
from PIL import Image
from barcode_label_automation.workflow_probe import run_manager_workflow_probe


def test_automatic_40x20_preview_opens_closes_and_preserves_customer_files(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from barcode_label_automation.data_store import save_db_rows, save_label_rows
    from barcode_label_automation.label_manager_app import LabelManagerApp

    rows = [dict(item_code='00001', item_name='SENSOR BRACKET', barcode='001234567890',
                 lot_no='LOT250531', qty='100', print_qty='137')]
    save_db_rows(tmp_path/'barcode_db.xlsx', rows)
    save_label_rows(tmp_path/'print_queue.xlsx', rows)
    (tmp_path/'config.ini').write_text(
        '[printer]\nbrand=bixolon\nmode=network\nlanguage=slcs\nip=127.0.0.1\n'
        '[label]\nwidth_mm=40\nheight_mm=20\ndpi=203\n'
        '[data]\nexcel_file=print_queue.xlsx\noutput_dir=out\n', encoding='utf-8')
    files = {path: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()}
    app = LabelManagerApp(tmp_path)
    errors = []
    app.report_callback_exception = lambda *exc: errors.append(exc)
    monkeypatch.setattr(app, '_invoke_print_engine', lambda *_: pytest.fail('Preview must not invoke transport'))
    try:
        app.update_idletasks()
        app.update()
        app.label_rows = rows
        app.selected_label_indexes = {0}
        app.preview_output_template()
        app.update_idletasks()
        app.update()
        dialog = next(child for child in app.winfo_children()
                      if isinstance(child, tk.Toplevel) and child.title() == '자동 기본 배치 미리보기')
        image = next(child.image for child in dialog.winfo_children() if hasattr(child, 'image'))
        assert (image.width(), image.height()) == (320, 160)
        close = next(child for child in dialog.winfo_children()
                     if isinstance(child, ttk.Button) and child.cget('text') == '닫기')
        assert close.winfo_ismapped()
        close.invoke()
        assert not dialog.winfo_exists()
        app.preview_output_template()
        app.update()
        dialog = next(child for child in app.winfo_children() if isinstance(child, tk.Toplevel))
        dialog.focus_force()
        dialog.event_generate('<Escape>')
        app.update()
        assert not dialog.winfo_exists()
        assert not errors
        assert all(path.read_bytes() == value for path, value in files.items())
    finally:
        app.destroy()

def test_actual_manager_preserves_complete_hibc_space_into_queue(tmp_path):
    assert run_manager_workflow_probe(tmp_path)==0
    result=json.loads((tmp_path/"manager-workflow-result.json").read_text(encoding="utf-8"))
    assert result["passed"] and result["check_count"]==11
    decoded=zxingcpp.read_barcode(Image.open(tmp_path/"manager-verified-hibc.png").convert("L"))
    assert decoded and decoded.bytes.hex()==result["encoded_bytes"]
