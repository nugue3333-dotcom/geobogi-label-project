"""Offline only. Check saved edits in both import paths and all three printer streams."""
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import re
import runpy
import sys
from tempfile import TemporaryDirectory

from PIL import Image
import zxingcpp

from barcode_label_automation import label_designer_app as app
from barcode_label_automation.barcode_catalog import BARCODE_TYPES, SAMPLE_VALUES, sample_options
from barcode_label_automation.config import load_config
from barcode_label_automation.foreign_barcode import resolved_symbol


def extract(lang, payload):
    if lang == "slcs":
        start = payload.index(b"BM", payload.index(b"BMP") + 3)
        return Image.open(BytesIO(payload[start:])).convert("1")
    if lang == "tspl":
        match = re.search(rb"BITMAP \d+,\d+,(\d+),(\d+),0,", payload)
        width, height = map(int, match.groups())
        return Image.frombytes("1", (width*8, height), payload[match.end():match.end()+width*height])
    match = re.search(rb"\^GFA,\d+,\d+,(\d+),([A-F0-9]+)", payload)
    width = int(match[1])
    raw = bytes.fromhex(match[2].decode())
    return Image.frombytes("1", (width*8, len(raw)//width), bytes(i ^ 255 for i in raw))


def check(designer, template, cfg, directory, key):
    # Isolate the imported barcode on identical stock, with room for the longest test.
    # This exercises editing, not automatic recognition of all 80 native encodings.
    source = next(e for e in template["elements"] if e["type"] == "barcode")
    item = resolved_symbol(source, key, SAMPLE_VALUES[key], **sample_options(key))
    item.update(x=3, y=3, width=92, height=50)
    doc = app.normalize_template(dict(version=1, label=dict(width_mm=100, height_mm=60), elements=[item]))
    designer.template = doc
    designer.width_var.set("100")
    designer.height_var.set("60")
    designer.elements = doc["elements"]
    designer.confirm_recognized_values({str(item["id"]): item["text"]})
    target = directory / "copy.cllabel"
    app._atomic_write_json(target, designer.template_payload())
    saved = app.load_template_file(target)
    designer.template, designer.elements = saved, saved["elements"]
    e, = designer.elements
    assert e["barcode_type"] == key and e["text"] == SAMPLE_VALUES[key]
    assert all(e["barcode_options"][k] == v for k, v in sample_options(key).items())
    designer._validate_output_row({}, row_number=1)
    frames = []
    for lang, brand in (("slcs", "bixolon"), ("tspl", "tsc"), ("zpl", "zebra")):
        printer = replace(cfg.printer, brand=brand, language=lang)
        config = replace(cfg, printer=printer, label=replace(cfg.label, width_mm=100, height_mm=60, dpi=203))
        payload = designer.render_designer_print_command(config, {}, 1)
        frame = extract(lang, payload)
        width = app.mm_to_dots(92, 203)
        assert width <= frame.width < width+8 and frame.height == app.mm_to_dots(50, 203)
        frame = frame.crop((0, 0, width, frame.height))
        assert frame.getextrema() == (0, 255)
        frames.append(frame.tobytes())
    assert len(set(frames)) == 1, f"Printer bitmap mismatch for {key}"
    hits = zxingcpp.read_barcodes(frame.convert("L"))
    return [(str(hit.format), hit.text) for hit in hits]


def run(root, directory):
    helpers = runpy.run_path(str(root / "tests/test_dual_open.py"))
    labels = {"lafx": helpers["artist_example"](), "btw": helpers["named_example"]()}
    cfg = load_config(root / "config.example.ini")
    results = {}
    for suffix, raw in labels.items():
        src = directory / f"test.{suffix}"
        src.write_bytes(raw)
        designer = app.LabelDesignerApp(directory, initial_template_path=src, register_file_association=False)
        try:
            template = designer.template
            results[suffix] = {key: check(designer, template, cfg, directory, key) for key in BARCODE_TYPES}
            print(f"{suffix}: {len(results[suffix])} saved and reopened edits, three printer streams each")
            assert src.read_bytes() == raw
        finally:
            designer.destroy()
    assert results["lafx"] == results["btw"]
    return results


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        rows = run(Path(__file__).resolve().parents[1], Path(temp))
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")
