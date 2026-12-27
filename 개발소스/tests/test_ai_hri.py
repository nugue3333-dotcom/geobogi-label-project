"""R5.3 local caption verification. Synthetic pixels, no external API or printer."""
from copy import deepcopy
import json

from PIL import Image
import pytest

from barcode_label_automation import ai_hri as hri, ai_hri_dialog, ai_review, ai_import
from barcode_label_automation import label_designer_app as host
from barcode_label_automation.template_output import renderer, validate_rows


@pytest.fixture(scope="module")
def synthetic():
    return ai_hri_dialog.practice_data()


@pytest.fixture
def data(synthetic):
    image, row, elements = synthetic
    rows = deepcopy(elements)
    item = next(e for e in rows if e["id"] == row["id"])
    code = next(e for e in rows if e.get("group_id") == row["group_id"] and e["type"] == "barcode")
    return image.copy(), item, code, rows


def test_demo_ref_is_frozen_and_no_side_effect(data):
    image, item, code, elements = data
    before = deepcopy(elements)
    crop, value = hri.comparison(image, item, elements)
    assert value == code["text"] == "4006381333931"
    assert item["text"] == "4O06381333931" and item["ai_hri_conflict"]
    assert crop.width < image.width and crop.height < image.height
    assert elements == before and not any(ai_review.confirmed(e) for e in elements)
    item.update(x=2, y=3, width=30, height=7)
    assert hri.comparison(image, item, elements)[0].tobytes() == crop.tobytes()


@pytest.mark.parametrize("key,value", [
    ("text", "00001"), ("barcode_type", "code39"), ("ai_code_status", "ambiguous"),
    ("review_source", "ocr_estimate"), ("ai_original_stamp", "0"*64),
    ("barcode_recognition", {}), ("barcode_recognition", "bad"), ("field", "COL"),
    ("prefix", "X"), ("id", "different"), ("group_id", "different"),
    ("review_image_path", "different.png"), ("ai_import", False), ("rotation", 90),
    ("ai_clipped", True), ("ai_possible_duplicate", True),
])
def test_reject_changed_or_untrusted_code(data, key, value):
    image, item, code, elements = data
    code[key] = value
    assert hri.comparison(image, item, elements) is None


@pytest.mark.parametrize("key,value", [
    ("part", "value"), ("locked", True), ("ai_hri_ref", {}), ("field", "COL"),
    ("ai_clipped", True), ("id", "modified"), ("ai_import", False), ("suffix", "a"),
])
def test_reject_changed_or_ineligible_caption(data, key, value):
    image, item, code, elements = data
    item[key] = value
    assert hri.comparison(image, item, elements) is None


def test_no_cross_row_copy_even_with_identical_payload(data):
    image, item, code, elements = data
    clone = dict(code, id="same-value-new-id", group_id="second")
    other = dict(item, id="other-caption", group_id="second")
    elements += [clone, other]
    assert hri.comparison(image, item, elements)[1] == code["text"]
    assert hri.comparison(image, other, elements) is None
    item["group_id"], other["group_id"] = other["group_id"], item["group_id"]
    assert hri.comparison(image, item, elements) is None
    assert hri.comparison(image, other, elements) is None


@pytest.mark.parametrize("which", ["code", "caption", "id"])
def test_ambiguous_members_are_never_suggested(data, which):
    image, item, code, elements = data
    dup = dict(item if which == "caption" else code)
    if which != "id":
        dup["id"] = "extra"
    else:
        dup["group_id"] = "different"
    assert hri.comparison(image, item, elements + [dup]) is None


def test_nearby_unrelated_barcode_disables_binding(data):
    image, item, code, elements = data
    item.pop("ai_hri_ref")
    items = elements + [dict(code, id="copy", group_id="another")]
    hri.bind(image, {"width_mm":100, "height_mm":100}, items)
    assert "ai_hri_ref" not in item


def test_modified_and_missing_source_never_offer_copy(data):
    image, item, code, elements = data
    x, y, _, _ = item["ai_hri_ref"]["box"]
    image.putpixel((x, y), tuple(255-n for n in image.getpixel((x,y))))
    for pic in (None, image, Image.new("RGB", (1,1))):
        assert hri.comparison(pic, item, elements) is None


@pytest.mark.parametrize("box", [[-1,1,2,3], [1,1,2], [1,2,1,3], [True,1,2,3], [1,2,"3",4]])
def test_whitelist_rejects_bad_boxes(data, box):
    image, item, code, elements = data
    item["ai_hri_ref"]["box"] = box
    assert "ai_hri_ref" not in host._normalize_element(item)


@pytest.mark.parametrize("left,right,fragment", [
    (" 01", "01", "공백"), ("A", "a", "1번째"), ("001", "01", "2번째"),
    ("AB", "ABC", "끝"), ("같음", "같음", "같습니다"), ("123", "12", "3번째"),
])
def test_first_difference(left, right, fragment):
    assert fragment in hri.difference(left, right)


def test_reopening_preserves_review_and_single_confirmation_only(tmp_path, data):
    image, row, code, elements = data
    doc = host.normalize_template({"label": {"width_mm":100, "height_mm":100}, "elements":elements})
    dest = tmp_path/"test.cllabel"
    dest.write_text(json.dumps(doc), encoding="utf8")
    app = renderer(host.load_template_file(dest), tmp_path)
    app.load_selected_properties = app.redraw = lambda: None
    item = next(e for e in app.elements if e["id"] == row["id"])
    _, new = hri.comparison(image, item, app.elements)
    old = deepcopy(app.elements)
    with pytest.raises(ValueError, match="개별"):
        app.confirm_recognized_values({item["id"]:new})
    assert old == app.elements and validate_rows(doc, [{}], tmp_path)
    app.confirm_recognized_values({item["id"]:new}, individual=True)
    assert item["text"] == new and ai_review.confirmed(item)
    assert [e for e in app.elements if e is not item] == [e for e in old if e["id"] != item["id"]]
    saved = host.normalize_template(app.template_payload())
    reopened = next(e for e in saved["elements"] if e["id"] == row["id"])
    assert ai_review.confirmed(reopened) and reopened["ai_hri_conflict"]
    assert hri.comparison(image, reopened, saved["elements"])[1] == new
    reopened["group_id"] = "regrouped"
    assert not ai_review.confirmed(reopened)


def test_even_previously_matching_caption_cannot_be_edited_in_bulk(data):
    _, item, code, _ = data
    item.pop("ai_hri_conflict")
    item["text"] = code["text"]
    ai_review.check_confirmation(item, item["text"], individual=False)
    with pytest.raises(ValueError, match="개별"):
        ai_review.check_confirmation(item, "changed", individual=False)


def test_reread_uses_only_pixels_and_preserves_spaces(monkeypatch, tmp_path, data):
    image, item, _, elements = data
    crop, _ = hri.comparison(image, item, elements)
    calls = []
    def local(tile, *, base_dir, args, timeout_seconds):
        assert host._OCR_LANGUAGE.get() == "eng" and base_dir == tmp_path
        assert timeout_seconds <= 4 and tile.width <= 1636
        calls.append(args)
        return ("00a  \n" if len(calls)==1 else " 0Aa\n"), tile.size
    language = host._OCR_LANGUAGE.get()
    monkeypatch.setattr(host, "_run_tesseract_stdout", local)
    assert hri.reread(crop, tmp_path) == ("00a  ", " 0Aa")
    assert calls == [["--psm","7"], ["--psm","13"]]
    assert host._OCR_LANGUAGE.get() == language
    assert not hri.reread(crop, tmp_path, lambda: True) and len(calls) == 2


@pytest.mark.parametrize("bad", [None, "a\nb", "{{field}}", "Z"*129, "", "\x00", "   "])
def test_missing_or_unsafe_ocr_is_discarded(monkeypatch, tmp_path, bad):
    monkeypatch.setattr(host, "_run_tesseract_stdout",
                        lambda *a, **k: (bad, (50,12)) if bad is not None else None)
    assert not hri.reread(Image.new("L", (60, 14)), tmp_path)


def test_ambiguous_group_signalled_without_leaking_values(data):
    _, item, code, _ = data
    item.pop("ai_hri_conflict")
    notices = []
    ai_import._crosscheck_hri([item, code, dict(code, id="duplicate")], notices)
    assert item.get("ai_hri_conflict") and notices
    assert all(value not in str(notices) for value in (item["text"], code["text"]))


def test_editor_changes_cannot_be_confirmed_in_bulk(data, tmp_path):
    _, row, code, _ = data
    row.pop("ai_hri_conflict")
    app = renderer({"elements": [row, code]}, tmp_path)
    app.load_selected_properties = app.redraw = lambda: None
    with pytest.raises(ValueError, match="개별"):
        app.confirm_recognized_values({row["id"]:row["text"]})
    assert not any(ai_review.confirmed(e) for e in app.elements)
    app.elements[0]["text"] = code["text"]
    assert app.confirm_recognized_values({row["id"]:code["text"]}) == 1


def test_duplicate_ids_do_not_pick_last_entry(data, tmp_path):
    _, row, code, _ = data
    app = renderer({"elements":[row, dict(code, id=row["id"])]}, tmp_path)
    with pytest.raises(ValueError, match="중복"):
        app.confirm_recognized_values({row["id"]:code["text"]}, individual=True)


@pytest.mark.parametrize("action", ["입력 유지", "판독값을 이 행에 입력", "stale"])
def test_review_button_stages_only_after_choice(data, tmp_path, monkeypatch, action):
    from barcode_label_automation import ui_style
    image, item, code, rows = data
    buttons, notices, labels = {}, [], []
    class Widget:
        def __init__(self, *args, **kwargs):
            if "command" in kwargs:
                buttons[kwargs["text"]] = kwargs["command"]
            if "text" in kwargs:
                labels.append(kwargs["text"])
        def ignore(self, *args, **kwargs):
            pass
        pack = grid = configure = bind = insert = transient = title = columnconfigure = ignore
        grab_current = grab_set = destroy = ignore
        def winfo_screenwidth(self):
            return 1024
        def winfo_exists(self):
            return True
        def after(self, delay, function):
            self.pending = function
            return "queued"
        def wait_window(self):
            parent.pending()
            if action == "stale":
                code["text"] = "changed"
                buttons["판독값을 이 행에 입력"]()
            else:
                buttons[action]()
        def set(self, value):
            labels.append(value)
        def start(self):
            self.target()
    class Worker(Widget):
        def __init__(self, target, **kwargs):
            self.target = target
    parent = Widget()
    for module, names in ((ai_hri_dialog.tk, ("Toplevel", "StringVar")),
                          (ai_hri_dialog.ttk, ("Label", "Frame", "Entry", "Separator", "Button")),
                          (ai_hri_dialog.ImageTk, ("PhotoImage",))):
        for name in names:
            monkeypatch.setattr(module, name, Widget)
    monkeypatch.setattr(ui_style, "classic_dialog_window", lambda *a:None)
    monkeypatch.setattr(ai_hri_dialog, "Thread", Worker)
    monkeypatch.setattr(hri, "reread", lambda *a:(item["text"],code["text"]))
    monkeypatch.setattr(ai_hri_dialog.messagebox, "showwarning", lambda *a, **k:notices.append(a))
    initial = deepcopy(item)
    value = ai_hri_dialog.review(parent, image, item, rows, item["text"], tmp_path)
    assert value == (code["text"] if action == "판독값을 이 행에 입력" else None)
    assert bool(notices) == (action == "stale")
    assert any("서로 다릅니다" in label for label in labels)
    assert item == initial and not ai_review.confirmed(item)
