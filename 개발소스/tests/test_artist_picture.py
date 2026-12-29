"""Exercise bounded 2.3 and 2.7 records with synthetic, self-contained artwork."""
from __future__ import annotations

import json
from pathlib import Path
import struct

from PIL import Image, ImageDraw
import pytest

from barcode_label_automation import label_artist as artist, label_designer_app as designer
from barcode_label_automation.artist_picture import decode_picture
from barcode_label_automation.template_output import renderer


def string(value=""):
    b = value.encode("utf-16le")
    return b"\xff\xfe\xff" + bytes([len(b)//2]) + b


def picture_example(minor=3, filename=r"Z:\Unconnected\Store\logo.bmp"):
    """Two archive layouts, a sentinel caption, variable text, and one local BMP."""
    legacy = minor == 3
    version = struct.pack("<II", 2, minor)

    def start(tag, name, text, rect):
        return (struct.pack("<I", tag) + version + string(name) + string(text)
                + bytes(9) + struct.pack("<4d", *rect) + string() + bytes(44) + string()*2)

    def header(tag, cls):
        return struct.pack("<IHHH", tag, 65535, 1, len(cls)) + cls

    def text(name, value, rect):
        return (start(4, name, value, rect) + bytes(48 if legacy else 56) + string("Arial")
                + struct.pack("<f", 10) + bytes(61) + string("internal") + bytes(8 if legacy else 16))

    data = version + string("Demo") + bytes(5) + struct.pack("<I", 203) + bytes(3)
    data += string() + string("72.00") + string("40.00")
    data += b"\xff\xff\x01\x00" + bytes(8) + struct.pack("<4I", 96, 272, 151, 3)
    data += header(4, b"CEntityText") + text("title", "유기농 비누", (16, 10, 180, 33))
    data += header(7, b"CEntityBarcode") + start(7, "bars", "00012345", (48, 45, 212, 80))
    data += bytes(32 if legacy else 40) + struct.pack("<I", 16) + bytes(49) + string()*3
    data += bytes(28) + string("Arial") + bytes(18) + b"\x01" + bytes(40) + string("id") + string()
    data += struct.pack("<6i", 0, 48, 45, 212, 66, 0)
    data += text("", "", (-1, -1, 50, 9)) + text("", "00012345", (59, 67, 191, 80))
    data += bytes(40 if legacy else 52)
    data += header(6, b"CEntityPicture") + start(6, "logo", "", (40, 94, 220, 128))
    return data + bytes(52 if legacy else 60) + string(filename) + bytes(28) + string()*2


def make_bitmap(path):
    im = Image.new("1", (240, 40), 1)
    draw = ImageDraw.Draw(im)
    draw.ellipse((76, 4, 108, 36), fill=0)
    draw.rectangle((125, 6, 165, 33), fill=0)
    im.save(path, "BMP")


@pytest.mark.parametrize("minor", [3, 7])
def test_open_edit_and_preserve_local_logo_even_when_external_file_is_gone(tmp_path, minor):
    label = tmp_path / "가족 상품.lafx"
    source = picture_example(minor)
    label.write_bytes(source)
    picture = tmp_path / "logo.bmp"
    make_bitmap(picture)
    original = picture.read_bytes()
    draft = designer._load_editor_document(label)
    title, code, logo = draft["elements"]
    assert code["barcode_type"] == "code128" and code["text"] == "00012345"
    assert not title["review_confirmed"] and not code["review_confirmed"]
    assert logo["type"] == "image" and not logo["image_path"]
    with Image.open(picture) as image:
        assert decode_picture(logo["artist_picture_png"]).tobytes() == image.convert("RGBA").tobytes()
    assert "Unconnected" not in json.dumps(draft)
    title.update(text="허브 비누", review_confirmed=True)
    code["review_confirmed"] = True
    saved = tmp_path / "수정.cllabel"
    saved.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    before = renderer(draft, tmp_path).render_preview_image()
    picture.rename(tmp_path / "relocated.bmp")
    restored = designer.load_template_file(saved)
    app = renderer(restored, tmp_path)
    app._validate_output_row({}, row_number=1)
    assert restored["elements"][0]["text"] == "허브 비누"
    assert app.render_preview_image().tobytes() == before.tobytes()
    assert before.crop((90, 203, 450, 254)).convert("L").getextrema() == (0, 255)
    assert label.read_bytes() == source and (tmp_path / "relocated.bmp").read_bytes() == original


def test_never_follows_a_stored_directory_or_loses_previous_tab_on_missing_artwork(tmp_path, monkeypatch):
    external = tmp_path / "outside"
    external.mkdir()
    make_bitmap(external / "logo.bmp")
    path = tmp_path / "외부 그림.lafx"
    path.write_bytes(picture_example(7, str(external / "logo.bmp")))
    monkeypatch.setattr(designer.LabelDesignerApp, "_offer_start_dialog", lambda self: None)
    app = designer.LabelDesignerApp(tmp_path, register_file_association=False)
    try:
        app.add_element("text")
        app.elements[0]["text"] = "보존할 기록"
        before = app._current_payload_signature()
        with pytest.raises(ValueError, match="logo.bmp"):
            app._start_document_tab(path)
        assert app._current_payload_signature() == before and len(app._document_tabs) == 1
        assert not list(tmp_path.rglob("*.cllabel"))
    finally:
        app.destroy()


@pytest.mark.parametrize("filename", ["X:malformed:name.bmp", "logo.jpg", "NUL.bmp", "con.BMP", "LPT1.foo.bmp"])
def test_fail_closed_for_unsupported_or_reserved_bitmap_names(filename):
    with pytest.raises(ValueError):
        artist.parse(picture_example(filename=filename))


@pytest.mark.parametrize("bad", [b"", b"BMnot an image", b"GIF89a"])
def test_corrupt_external_or_saved_artwork_cannot_print(tmp_path, bad):
    label = tmp_path / "손상.lafx"
    label.write_bytes(picture_example())
    (tmp_path / "logo.bmp").write_bytes(bad)
    with pytest.raises(ValueError):
        designer._load_editor_document(label)
    with pytest.raises(ValueError):
        decode_picture(bad.decode("ascii"))


def variant(minor, layout):
    # Synthetic fallback probes, not vendor-authored evidence for these releases.
    return picture_example(layout).replace(struct.pack("<II", 2, layout), struct.pack("<II", 2, minor))


@pytest.mark.parametrize("minor", [1, 2, 4, 5, 6, 8, 10])
@pytest.mark.parametrize("layout", [3, 7])
def test_structural_import_checks_complete_layout_and_requires_symbol_review(tmp_path, minor, layout):
    source = tmp_path / "원본.lafx"
    data = variant(minor, layout)
    source.write_bytes(data)
    make_bitmap(tmp_path / "logo.bmp")
    doc = artist.read_label(source)
    text, code, picture = designer._load_editor_document(source)["elements"]
    assert text["text"] == "유기농 비누" and not text["review_confirmed"]
    assert code["text"] == "00012345" and code["barcode_type"] == "unconfirmed"
    assert not code["review_confirmed"] and "source_symbol" not in code
    assert picture["artist_picture_png"]
    with pytest.raises(ValueError, match="cllabel"):
        artist.save_copy(doc, tmp_path / "copy.lafx")
    assert not (tmp_path / "copy.lafx").exists()
    assert source.read_bytes() == data


def text24_example():
    version = struct.pack("<II", 2, 4)
    data = version + string("Demo") + bytes(5) + struct.pack("<I", 203) + bytes(3)
    data += string() + string("50.00") + string("40.00") + struct.pack("<4I", 96, 189, 151, 1)
    data += struct.pack("<IHHH", 4, 65535, 1, 11) + b"CEntityText" + struct.pack("<I", 4) + version
    data += string("title") + string("ABC007") + bytes(9) + struct.pack("<4d", 19, 20, 130, 60)
    data += string() + bytes(44) + string()*2 + bytes(48) + string("Arial")
    data += struct.pack("<f", 24) + bytes(61) + string("title") + bytes(4) + b"\xff"*4
    return data


def test_intermediate_text_document_opens_without_header_conversion(tmp_path):
    data = text24_example()
    source = tmp_path / "example.lafx"
    source.write_bytes(data)
    doc = designer._load_editor_document(source)
    item, = doc["elements"]
    assert doc["label"]["width_mm"] == 50 and doc["label"]["height_mm"] == 40
    assert item["text"] == "ABC007" and item["font_size"] == 24
    assert item["x"] == round(19 * 25.4 / 96, 2)
    assert source.read_bytes() == data


@pytest.mark.parametrize("change", [
    lambda b: b[:-1], lambda b: b + b"X", lambda b: b[:4] + struct.pack("<I", 5) + b[8:],
    lambda b: b.replace(struct.pack("<II", 2, 4), struct.pack("<II", 3, 4)),
    lambda b: b[:b.index(b"CEntityBarcode")] + variant(4, 7)[variant(4, 7).index(b"CEntityBarcode"):],
])
def test_structure_detection_never_returns_partial_or_mixed_document(change):
    with pytest.raises(ValueError):
        artist.parse(change(variant(4, 3)))


def test_ambiguous_layout_is_rejected(monkeypatch):
    label = artist.parse(picture_example(3))
    monkeypatch.setattr(artist, "_parse_layout", lambda data, legacy: label)
    with pytest.raises(ValueError, match="두 가지"):
        artist.parse(variant(4, 3))


def embedded_example(*, animated=False, extended=False):
    """Synthetic 2.3 records with class references and variable image lengths."""
    from io import BytesIO

    version = struct.pack("<II", 2, 3)
    raw = version + string("Demo") + bytes(5) + struct.pack("<I", 203) + bytes(3)
    raw += string() + string("72") + string("40") + struct.pack("<4I", 96, 272, 151, 4)

    def record(tag, name, value, bounds, ref=None):
        cls = artist.TYPES[tag]
        header = struct.pack("<H", ref) if ref else struct.pack("<HHH", 65535, 1, len(cls)) + cls
        return (struct.pack("<I", tag) + header + struct.pack("<I", tag) + version
                + string(name) + value + bytes(9) + struct.pack("<4d", *bounds)
                + string() + bytes(44) + string() * 2)

    for index, y in enumerate([4, 58]):
        value = string("한글\r\n\r\nLOT 00070  ")
        if extended and not index:
            value = b"\xff\xfe\xff\xff" + struct.pack("<H", 260) + ("가" * 260).encode("utf-16le")
        raw += record(5, f"note{index}", value, (6, y, 145, y + 48), 0x8001 if index else None)
        raw += bytes(48) + string("Demo") + struct.pack("<f", 11) + bytes(61) + string("text") + bytes(8)
    for index, (fmt, name) in enumerate([(2, "GIF"), (4, "PNG")]):
        image = Image.new("RGB", (17, 13), "white")
        image.putpixel((5, 6), (0, 0, 0))
        buf = BytesIO()
        if animated and name == "GIF":
            image.save(buf, name, save_all=True, append_images=[Image.new("RGB", image.size, "black")])
        else:
            image.save(buf, name)
        payload = buf.getvalue()
        y = 10 + 60 * index
        raw += record(6, f"mark{index}", string(), (180, y, 225, y + 42), 0x8004 if index else None)
        raw += bytes(36) + struct.pack("<II", fmt, len(payload)) + payload + bytes(12) + struct.pack("<I", 2)
        raw += string("Z:\\Unconnected\\symbol." + name.lower()) + bytes(28) + string("11.91") + string("11.11")
    return raw


def test_multiline_and_two_embedded_images_survive_open_move_and_print(tmp_path, monkeypatch):
    from dataclasses import replace
    from barcode_label_automation import artist_picture
    from barcode_label_automation.config import load_config
    monkeypatch.setattr(artist_picture, "read_sibling", lambda *_: pytest.fail("unexpected disk lookup"))
    src = tmp_path / "sample.lafx"
    data = embedded_example()
    src.write_bytes(data)
    label = artist.read_label(src)
    assert label.moved("mark1", 1, 0).moved("mark1", -1, 0).data == data
    draft = designer._load_editor_document(src)
    assert "Unconnected" not in json.dumps(draft)
    assert [e["type"] for e in draft["elements"]] == ["multiline_text"] * 2 + ["image"] * 2
    for item in draft["elements"][2:]:
        assert not item["image_path"]
        assert decode_picture(item["artist_picture_png"]).getpixel((5, 6)) == (0, 0, 0, 255)
    with pytest.raises(ValueError, match="미확인"):
        renderer(draft, tmp_path)._validate_output_row({}, row_number=1)
    for item in draft["elements"][:2]:
        assert item["text"] == "한글\r\n\r\nLOT 00070  "
        item["review_confirmed"] = True
    saved = tmp_path / "again.cllabel"
    designer._atomic_write_json(saved, draft)
    app = renderer(designer.load_template_file(saved), tmp_path)
    app._validate_output_row({}, row_number=1)
    assert app.render_preview_image().tobytes() == renderer(draft, tmp_path).render_preview_image().tobytes()
    cfg = load_config(tmp_path / "config.ini")
    cfg = replace(cfg, label=replace(cfg.label, width_mm=72, height_mm=40))
    assert app.render_designer_print_command(cfg, {}, 1)
    assert src.read_bytes() == data


def test_extended_multiline_length_is_bounded():
    data = embedded_example(extended=True)
    assert artist.parse(data).items[0].value == "가" * 260
    with pytest.raises(ValueError):
        artist.parse(data.replace(b"\xff\xfe\xff\xff\x04\x01", b"\xff\xfe\xff\xff\xff\xff", 1))


@pytest.mark.parametrize("bad", [
    lambda raw: raw[:-1],
    lambda raw: raw.replace(b"\x89PNG", b"NONE"),
    lambda raw: raw.replace(b"GIF8", b"NONE"),
    lambda raw: raw.replace(string("11.91"), string("NaN")),
    lambda raw: raw.replace(b"\x04\x80\x06\x00", b"\x01\x80\x06\x00"),
    lambda raw: raw[:raw.index(b"GIF8")-4] + b"\xff"*4 + raw[raw.index(b"GIF8"):],
    lambda raw: embedded_example(animated=True),
])
def test_invalid_embedded_records_never_yield_partial_labels(bad):
    with pytest.raises(ValueError):
        artist.parse(bad(embedded_example()))


@pytest.mark.parametrize("lang,brand", [("slcs", "bixolon"), ("tspl", "tsc"), ("zpl", "zebra")])
@pytest.mark.parametrize("kind", ["GIF", "PNG"])
def test_transparent_artwork_prints_on_white_stock(tmp_path, lang, brand, kind):
    from dataclasses import replace
    from io import BytesIO
    from barcode_label_automation.config import load_config
    from scripts.check_direct_barcodes import extract

    artwork = Image.new("RGBA", (24, 24), (0, 0, 0, 0))
    ImageDraw.Draw(artwork).rectangle((7, 7, 16, 16), fill="black")
    buf = BytesIO()
    artwork.save(buf, kind)
    from barcode_label_automation.artist_picture import read_embedded
    encoded = read_embedded(buf.getvalue(), kind)
    element = dict(type="image", x=1, y=1, width=10, height=10,
                   image_fit="stretch", artist_picture_png=encoded)
    draft = designer.normalize_template(dict(label=dict(width_mm=30, height_mm=30), elements=[element]))
    app = renderer(draft, tmp_path)
    cfg = load_config(tmp_path / "config.ini")
    cfg = replace(cfg, printer=replace(cfg.printer, brand=brand, language=lang),
                  label=replace(cfg.label, width_mm=30, height_mm=30, dpi=203))
    bitmap = extract(lang, app.render_designer_print_command(cfg, {}, 1))
    assert bitmap.getpixel((1, 1)) and not bitmap.getpixel((40, 40))
    assert decode_picture(encoded).getpixel((0, 0)) == (255, 255, 255, 255)
