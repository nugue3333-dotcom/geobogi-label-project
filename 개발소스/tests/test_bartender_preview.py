from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from barcode_label_automation.bartender_preview import read_bartender_preview
from barcode_label_automation import label_designer_app as designer


def png_record(image):
    out = BytesIO()
    image.save(out, "PNG")
    data = out.getvalue()
    return len(data).to_bytes(4, "little") + data


def records():
    prefix = bytearray(33)
    prefix[0] = 26
    prefix[5] = 2
    prefix[25:29] = b"\xff\xfe\xff\x00"
    return b"\r\nBar Tender Format File\r\n" + prefix


def example():
    picture = Image.new("RGB", (11, 13), "red")
    mask = Image.new("L", picture.size, "white")
    ImageDraw.Draw(mask).rectangle((1, 2, 9, 7), fill="black")
    mask.putpixel((1, 2), 255)
    return records() + png_record(picture) + png_record(mask)


def test_import_keeps_original_extracts_only_paper_and_sets_nonprinting_reference(tmp_path):
    source = tmp_path / "customer.BTW"
    source.write_bytes(example())
    app = designer.LabelDesignerApp.__new__(designer.LabelDesignerApp)
    app.base_dir = tmp_path
    app.template = {"label": {"width_mm": 50, "height_mm": 30}}
    reference, = app._editable_template_elements_from_source(source)
    assert reference["printable"] is False
    assert reference["source_image_size"] == [9, 6]
    with Image.open(tmp_path / reference["image_path"]) as image:
        assert image.getpixel((0, 0)) == (255, 255, 255)
        assert image.getpixel((3, 3)) == (255, 0, 0)
    assert source.read_bytes() == example()


@pytest.mark.parametrize("bad", [
    b"not a BTW", records() + b"\xff" * 4, example()[:-8],
    records() + png_record(Image.new("RGB", (4, 4))) + png_record(Image.new("L", (3, 4))),
    records() + png_record(Image.new("RGB", (4, 4))) + png_record(Image.new("L", (4, 4), 255)),
])
def test_bad_or_missing_preview_fails_cleanly(tmp_path, bad):
    path = tmp_path / "bad.btw"
    path.write_bytes(bad)
    with pytest.raises(ValueError, match="BarTender"):
        read_bartender_preview(path)
    assert path.read_bytes() == bad


def alternate(version=124001):
    import struct

    picture = Image.new("RGB", (260, 130), "white")
    ImageDraw.Draw(picture).rectangle((12, 14, 142, 48), fill="black")
    head = (b"\r\nBar Tender Format File\r\nDocument: CompatibleVersion=Example; ArchiveVersion="
            + str(version).encode("ascii") + b"\r\n\x1a"
            + struct.pack("<6I", version, 2, 0, version, 100, 10002) + b"\xff\xfe\xff\0" + bytes(4))
    return head + png_record(picture) + png_record(Image.new("L", picture.size)) + b"\0\1other"


@pytest.mark.parametrize("bad", [alternate(88734), alternate(113002), alternate()[:-24],
                                  alternate().replace(b"124001", b"124002"), b"not a label"])
def test_fallback_never_silently_trusts_a_damaged_or_rejected_known_file(tmp_path, bad):
    from barcode_label_automation.bartender_preview import has_alternate_preview

    path = tmp_path / "original.btw"
    path.write_bytes(bad)
    assert not has_alternate_preview(path)
    assert path.read_bytes() == bad


def test_unsupported_preview_is_optional_isolated_and_never_printed(tmp_path, monkeypatch):
    path = tmp_path / "업체 도안.btw"
    path.write_bytes(alternate())
    monkeypatch.setattr(designer.filedialog, "askopenfilename", lambda **kw: str(path))
    monkeypatch.setattr(designer.messagebox, "showerror", lambda *a, **kw: pytest.fail(str(a)))
    app = designer.LabelDesignerApp(tmp_path, register_file_association=False)
    try:
        app.add_element("text")
        app.elements[0]["text"] = "unsaved"
        monkeypatch.setattr(designer.messagebox, "askyesno", lambda *a, **kw: False)
        app.open_template()
        assert app.elements[0]["text"] == "unsaved" and len(app._document_tabs) == 1
        assert not list(tmp_path.rglob("*.png"))
        monkeypatch.setattr(designer.messagebox, "askyesno", lambda *a, **kw: True)
        app.open_template()
        assert len(app._document_tabs) == 2
        guide, = app.elements
        assert not guide["printable"] and guide["analysis_applied"] is False
        assert app.grab_current().title() == "OCR 도안 인식"
        app.grab_current().destroy()
        app._switch_document_tab(0)
        assert app.elements[0]["text"] == "unsaved"
        assert path.read_bytes() == alternate()
    finally:
        app.destroy()


def test_failed_shell_open_never_labels_blank_tab_as_original(tmp_path, monkeypatch):
    source = tmp_path / "검정 테스트.btw"
    source.write_bytes(alternate())
    monkeypatch.setattr(designer.messagebox, "askyesno", lambda *a, **kw: True)
    app = designer.LabelDesignerApp(tmp_path, initial_template_path=source, register_file_association=False)
    try:
        assert app._initial_template_error and app._is_default_template_path()
        app._show_initial_template_error()
        assert len(app._document_tabs) == 1 and not app.elements[0]["printable"]
        assert app.grab_current().title() == "OCR 도안 인식"
        assert source.read_bytes() == alternate()
    finally:
        app.destroy()
