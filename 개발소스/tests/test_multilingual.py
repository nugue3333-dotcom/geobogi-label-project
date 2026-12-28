from types import SimpleNamespace
import pytest
from PIL import Image
from barcode_label_automation import label_designer_app as host, multilingual as ml, ocr_layout


def test_installed_menu_only(tmp_path):
    for lang in ("eng", "kor", "osd", "unknown", "script/Latin"):
        p = tmp_path / (lang + ".traineddata")
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(b"data")
    assert set(ml.available(tmp_path).values()) == {"kor", "eng", "kor+eng", "script/Latin"}


def test_osd_and_scoped_fallback(tmp_path, monkeypatch):
    engine = tmp_path / "tesseract.exe"
    directory = tmp_path / "tessdata"
    directory.mkdir()
    for name in ("osd", "eng", "kor", "tha"):
        (directory / (name + ".traineddata")).write_bytes(b"model")
    monkeypatch.setattr(host, "_resolve_tesseract_executable", lambda _: engine)
    def probe(args, **kw):
        assert args[1:3] == ["stdin", "stdout"]
        assert kw["cwd"] == directory
        return SimpleNamespace(stdout=b"Script: Thai\nScript confidence: 7.1\n", returncode=0)
    monkeypatch.setattr(ml.subprocess, "run", probe)
    image = Image.new("L", (200, 70), 250)
    with ml.session(image, None, "auto"):
        assert host._OCR_LANGUAGE.get() == "tha"
        with ml.session(image, None, "eng"):
            assert not ml.AUTO_ACTIVE.get()
        assert ml.AUTO_ACTIVE.get()
    assert not ml.AUTO_ACTIVE.get()
    (directory / "tha.traineddata").unlink()
    with ml.session(image, None, "auto") as language:
        assert language == "kor+eng"
    with pytest.raises(ValueError):
        with ml.session(image, None, "../invalid"):
            pass


def test_review_layout_and_language_roundtrip():
    item = host._element("text", "00001", 1, 1, 16, 6)
    item.update(review_source="ocr_estimate", review_confirmed=True, ocr_language="script/Latin")
    ocr_layout.mark_reviewed(item)
    template = host.default_template(50, 40)
    template["label"]["ocr_preference"] = "vie"
    template["elements"] = [item]
    saved = host.normalize_template(template)
    assert saved["label"]["ocr_preference"] == "vie"
    original = saved["elements"][0]
    assert original["ocr_language"] == "script/Latin"
    ocr_layout.validate_print([original])
    other = dict(original, id="second")
    with pytest.raises(ValueError):
        ocr_layout.validate_print([original, other])
    pair = [original, other]
    ocr_layout.approve_layout_issue(pair, ocr_layout.layout_issues(pair)[0])
    ocr_layout.validate_print(pair)
    other["x"] = 3
    with pytest.raises(ValueError):
        ocr_layout.validate_print(pair)
    original["text"] = "00002"
    with pytest.raises(ValueError):
        ocr_layout.validate_print([original])


def test_missing_glyph_blocks_output():
    with pytest.raises(ValueError):
        ml.verify_fonts([dict(text="สวัสดี", review_source="ocr_estimate")], dict, str)


@pytest.mark.parametrize("osd", [True, False])
def test_open_automatic_dialog_checks_resolved_folder(monkeypatch, tmp_path, osd):
    """Run the actual dialog setup and selection callback without a desktop."""
    from unittest.mock import MagicMock

    folder = tmp_path / "tessdata"
    folder.mkdir()
    for code in ["kor", "eng"] + (["osd"] if osd else []):
        (folder / (code + ".traineddata")).write_bytes(b"fixture")
    monkeypatch.setattr(host, "_resolve_tesseract_executable", lambda base: tmp_path / "tesseract.exe")
    monkeypatch.setattr(host, "_tesseract_data_dir", lambda engine, base: folder)
    monkeypatch.setattr(host, "classic_dialog_window", lambda dialog: None)
    monkeypatch.setattr(host, "ttk", MagicMock())
    fake = MagicMock()
    variables = []

    class Var:
        def __init__(self, master=None, value=None):
            self.value = value
            self.callback = None
            variables.append(self)

        def set(self, value):
            self.value = value
            if self.callback:
                self.callback()

        def get(self):
            return self.value

        def trace_add(self, name, callback):
            self.callback = callback

    fake.StringVar = fake.BooleanVar = Var
    monkeypatch.setattr(host, "tk", fake)
    app = MagicMock()
    app.base_dir = tmp_path
    app.template = host.default_template(100, 100)
    before = host._OCR_LANGUAGE.get()
    host.LabelDesignerApp.open_ocr_tools(app)
    choice = next(v for v in variables if v.callback)
    assert choice.get() == ml.AUTO
    status = next(v for v in variables if isinstance(v.get(), str) and v is not choice)
    assert ("자동 감지" if osd else "한영 기본 판독") in status.get()
    choice.set("영어")
    assert "eng" in status.get()
    choice.set("러시아어 + 영어")
    assert "rus" in status.get() and "복구" in status.get()
    choice.set("../rus")
    assert "목록" in status.get()
    (folder / "eng.traineddata").write_bytes(b"")
    choice.set("영어")
    assert "eng" in status.get() and "복구" in status.get()
    (folder / "eng.traineddata").write_bytes(b"fixture")
    choice.set(ml.AUTO)
    assert "복구" not in status.get()
    app.template["label"]["ocr_preference"] = "eng+rus"
    variables.clear()
    host.LabelDesignerApp.open_ocr_tools(app)
    assert next(v for v in variables if v.callback).get() == "러시아어 + 영어"
    assert any("rus" in str(v.get()) and "복구" in str(v.get()) for v in variables)
    assert host._OCR_LANGUAGE.get() == before
