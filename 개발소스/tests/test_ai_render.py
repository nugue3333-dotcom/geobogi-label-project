"""Dry-run the three command builders and reread the label bitmap. No printer I/O."""
import json
from types import SimpleNamespace as Settings

from PIL import Image, ImageDraw
import pytest

from barcode_label_automation import label_designer_app as host
from barcode_label_automation.ai_import import analyze
from barcode_label_automation.ai_vision import rectify
from barcode_label_automation.template_output import renderer, validate_rows, render_command
from scripts.check_ai_samples import _scene, _sample, _codes


def _settings(dpi, language):
    return Settings(
        printer=Settings(language=language, command_encoding="cp949", print_method="direct_thermal",
                         print_orientation="normal", media_handling="tear_off", print_speed=4, print_density=10),
        label=Settings(dpi=dpi, gap_mm=3, media_type="gap"),
        barcode=Settings(qr_model=2, qr_ecc="M", qr_cell_size=4, datamatrix_cell_size=4,
                         pdf417_columns=5, pdf417_rows=30, pdf417_security_level=2),
    )


@pytest.mark.parametrize("index", range(30))
def test_saved_draft_commands_and_print_bitmap(index, tmp_path):
    photo, _, (width, height), candidate, _ = _scene(index)
    _, _, dpi = _sample(index)
    image = rectify(photo, width, height)[0]
    label = {"width_mm": width, "height_mm": height}
    candidate.update(confidence=.95)
    draft = analyze(image, label, mock_response={"elements": [candidate]})
    doc = host.normalize_template({"label": label, "elements": draft.elements})
    app = renderer(doc, tmp_path)
    app.load_selected_properties = app.redraw = lambda: None
    app.confirm_recognized_values({e["id"]: e["text"] for e in app.elements})
    saved = tmp_path / "render.cllabel"
    saved.write_text(json.dumps(app.template_payload()), encoding="utf-8")
    stored = host.load_template_file(saved)
    assert not validate_rows(stored, [{}], tmp_path, dpi=dpi)
    for language in ("tspl", "zpl", "slcs"):
        command = render_command(stored, {}, _settings(dpi, language), tmp_path, 1)
        assert isinstance(command, bytes) and command
    bitmap = Image.new("RGB", (round(dpi * width / 25.4), round(dpi * height / 25.4)), "white")
    working = renderer(stored, tmp_path)
    for element in working.elements:
        working._draw_element_to_image(bitmap, ImageDraw.Draw(bitmap), element, dpi / 25.4)
    assert _codes(bitmap) == _codes(image)
