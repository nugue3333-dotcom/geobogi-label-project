"""Restore only operator-selected artwork. All fixtures are synthetic."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw
import pytest

from barcode_label_automation import ai_layout, ai_proof, ai_restore, ai_review, ai_ui
from barcode_label_automation import label_designer_app as host
from barcode_label_automation.portable_project import export_portable_project, import_portable_project
from scripts.make_ai_demo import sample

LABEL = {"width_mm": 100, "height_mm": 60}


def fixture():
    photo = Image.new("RGB", (1000, 600), "#dddddd")
    photo.info["private"] = "discard"
    draw = ImageDraw.Draw(photo)
    draw.ellipse((60, 100, 145, 180), outline="black", width=11)
    draw.line((30, 400, 969, 400), fill="#bcbcbc")
    draw.line((510, 350, 510, 579), fill="#a0a0a0")
    return photo


def mark(items=()):
    return ai_restore.select(fixture(), LABEL, list(items), "image", (160, 190), (50, 90))


def test_zoom_and_letterboxing():
    geometry = ((20, 15, 200, 100), (50, 20, 100, 50), (400, 200), (1200, 600))
    assert ai_restore.source_point((120, 65), *geometry) == (300, 135)
    assert ai_restore.source_point((220, 115), *geometry) == (450, 210)
    assert ai_restore.source_point((19, 40), *geometry) is None


@pytest.mark.parametrize("dpi", [203, 300])
def test_preview_matches_portable_export(tmp_path, dpi):
    rows = mark()
    original = deepcopy(rows)
    photo = fixture()
    page, skipped = ai_proof.render(LABEL, rows, tmp_path, dpi)
    assert not skipped and page.convert("L").getextrema() == (0, 255)
    assert not list(tmp_path.iterdir())
    reference, saved = ai_restore.persist(tmp_path, photo, rows)
    assert rows == original
    assert "_restore_png" not in json.dumps(saved)
    for path in (reference, saved[0]["image_path"]):
        with Image.open(tmp_path/path) as asset:
            assert not asset.info and not asset.getexif()
    path = tmp_path/"test.clproject"
    export_portable_project(host.normalize_template(dict(label=LABEL, elements=saved)), tmp_path, path)
    base = tmp_path/"reopened"
    source, _ = import_portable_project(path, base)
    restored = host.load_template_file(source)["elements"]
    assert restored[0]["ai_restored"]
    assert (base/restored[0]["image_path"]).is_file()
    from barcode_label_automation.template_output import renderer
    work = renderer(dict(label=LABEL, elements=restored), base)
    x, y, w, h = (round(restored[0][k]*dpi/25.4) for k in ("x", "y", "width", "height"))
    actual = work._render_element_bitmap(restored[0], {}, w, h, transparent=True)
    assert actual.convert("RGB").tobytes() == page.crop((x, y, x+w, y+h)).tobytes()


def test_pending_values_are_unchanged():
    row = dict(host._element("text", "012", 30, 10, 10, 5), ai_import=True,
               review_source="ocr_estimate", review_confirmed=False, group_id="g")
    initial = deepcopy(row)
    changed = mark([row])
    assert changed[:-1] == [initial] and not ai_review.confirmed(row)
    assert not changed[-1].get("review_confirmed")
    assert changed[-1]["x"] == 5 and changed[-1]["height"] == 10
    with pytest.raises(ValueError, match="겹"):
        mark(changed)


@pytest.mark.parametrize("kind", ["barcode", "text", "qr", "field", "multiline_text"])
def test_existing_ink_is_protected(kind):
    with pytest.raises(ValueError, match="겹"):
        mark([host._element(kind, "", 9, 10, 3, 3)])


def test_untracked_decodable_code_cannot_be_frozen():
    image, _ = sample()
    unit = image.width // 100
    with pytest.raises(ValueError, match="코드는"):
        ai_restore.select(image, dict(LABEL, height_mm=100), [], "image",
                          (30*unit, 8*unit), (94*unit, 17*unit))


@pytest.mark.parametrize("kind,a,b", [
    ("image", (-1, 20), (20, 30)), ("image", (0, 0), (999, 599)),
    ("image", (30, 30), (30, 50)), ("image", (400, 200), (450, 250)),
    ("horizontal", (20, 225), (960, 245)), ("unknown", (35, 30), (56, 90)),
    ("vertical", (505, 300), (506, 550)),
])
def test_reject_invalid_regions(kind, a, b):
    with pytest.raises(ValueError):
        ai_restore.select(fixture(), LABEL, [], kind, a, b)


def test_single_rule_and_grid_order():
    image = fixture()
    args = ("horizontal", (30, 390), (970, 410))
    rows = ai_restore.select(image, LABEL, [], *args)
    assert rows[0]["y"] + .5 == pytest.approx(40.05)
    with pytest.raises(ValueError):
        ai_restore.select(image, LABEL, rows, *args)
    rows = ai_restore.select(image, LABEL, rows, "vertical", (500, 350), (520, 580))
    assert [e["rotation"] for e in rows] == [90, 0]
    assert not ai_layout.layout_issues(rows)
    ImageDraw.Draw(image).line((30, 405, 969, 405), fill="black")
    ImageDraw.Draw(image).line((30, 400, 969, 400), fill="black")
    with pytest.raises(ValueError):
        ai_restore.select(image, LABEL, [], *args)


def test_moved_graphic_requires_layout_review():
    rows = mark() + [host._element("text", "A", 10, 11, 5, 5)]
    issue, = ai_layout.layout_issues(rows)
    assert not issue.approved
    ai_layout.approve_layout_issue(rows, issue)
    ai_layout.validate_layout(rows)
    rows[0]["image_path"] = "different.png"
    with pytest.raises(ValueError):
        ai_layout.validate_layout(rows)


def test_cleanup_after_save_failure(tmp_path, monkeypatch):
    directory = tmp_path/"assets/images"
    directory.mkdir(parents=True)
    (directory/"prior.png").write_bytes(b"prior")
    original = Path.open

    def fail(path, *args, **kwargs):
        if path.name.startswith("mark_"):
            raise OSError
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", fail)
    with pytest.raises(OSError):
        ai_restore.persist(tmp_path, fixture(), mark())
    assert list(directory.iterdir()) == [directory/"prior.png"]


def test_preview_reopens_and_cancel_writes_nothing(tmp_path, monkeypatch):
    steps = iter((None, False))
    monkeypatch.setattr(ai_ui, "_preview", lambda *_: next(steps))
    assert not ai_ui._confirm(SimpleNamespace(base_dir=tmp_path), fixture(), LABEL,
                              SimpleNamespace(elements=mark()))
    assert not list(tmp_path.iterdir())


def test_text_ink_size_and_coverage_use_independent_pixel_scales():
    original = Image.new("L", (1000, 600), 226)
    page = Image.new("L", (500, 300), 255)
    ImageDraw.Draw(original).rectangle((100, 110, 199, 159), fill=30)
    ImageDraw.Draw(original).point((80, 80), fill=0)
    ImageDraw.Draw(page).rectangle((50, 55, 89, 74), outline=0)
    a, b = ai_restore.ink_metrics(original, page, LABEL, (215, 170), (75, 70))
    assert a == (10, 5, 1)
    assert b[:2] == (8, 4) and 0 < b[2] < .2


def test_text_measurement_requires_ink_on_both_sides():
    with pytest.raises(ValueError):
        ai_restore.ink_metrics(fixture(), Image.new("L", (500, 300), 255), LABEL,
                               (50, 90), (160, 190))


def test_practice_allows_recovering_omitted_graphic(tmp_path, monkeypatch):
    seen = []

    def demo(parent, image, label, elements, base_dir):
        unit = image.width // 100
        restored = ai_restore.select(image, label, elements, "image", (31*unit, 93*unit), (42*unit, 97*unit))
        assert len(restored) == len(elements)+1
        for dpi in (203, 300):
            _, marked, _, skipped = ai_proof.views(image, label, restored, base_dir, dpi)
            assert not skipped
            area = marked.crop(tuple(round(n*marked.width/100) for n in (33, 93, 41, 96)))
            assert all(color != (222, 35, 32) for _, color in area.getcolors(area.width*area.height))
        seen.append(True)
    monkeypatch.setattr(ai_proof, "show", demo)
    ai_proof.practice(SimpleNamespace(base_dir=tmp_path))
    assert seen == [True] and not list(tmp_path.iterdir())
