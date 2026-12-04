"""Regressions for the frozen designer's final report and mixed-script OCR."""
import io
import runpy
import sys
import types
from pathlib import Path

def test_designer_launcher_reports_korean_on_an_english_windows_console(monkeypatch):
    module = types.ModuleType("barcode_label_automation.label_designer_app")
    module.main = lambda: print('고급 편집 검증 통과') or 0
    monkeypatch.setitem(sys.modules, module.__name__, module)
    payload = io.BytesIO()
    stream = io.TextIOWrapper(payload, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stderr", stream)
    import pytest
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(Path(__file__).parents[1] / "label_designer_launcher.py"), run_name="__main__")
    stream.flush()
    assert result.value.code == 0
    assert payload.getvalue().decode("utf-8").strip() == '고급 편집 검증 통과'

def test_mixed_russian_text_path_survives_english_first_language_order():
    from barcode_label_automation import label_designer_app as designer
    assert designer.OCR_LANGUAGE_OPTIONS["러시아어 + 영어"] == "eng+rus"
    token = designer._OCR_LANGUAGE.set("eng+rus")
    try:
        assert designer._prefer_ocr_text()
    finally:
        designer._OCR_LANGUAGE.reset(token)
