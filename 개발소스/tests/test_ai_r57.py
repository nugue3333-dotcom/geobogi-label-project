"""Offline field evidence, isolated from any API key, printer or client fixture."""
from collections import Counter
import csv
import json
import os
from pathlib import Path
import sys
import time

from PIL import Image, ImageOps
import pytest
import start_r5
from barcode_label_automation import ai_field as f
from scripts import check_ai_samples as checks


def test_fresh_diagnostics_version(tmp_path, monkeypatch):
    monkeypatch.setattr(start_r5, "local_dir", lambda: tmp_path)
    start_r5.report("passed", "Complete", ["Field"])
    record, = tmp_path.rglob("R59_*.json")
    result = json.loads(record.read_text())
    assert result["version"] == "5.9" and result["passed"] == ["Field"]


def test_self_check_and_cleanup(tmp_path):
    assert f.self_check(tmp_path)
    assert not list(tmp_path.iterdir())


def test_partial_data_never_qualifies_for_full_run(tmp_path):
    assert f.load_counts(tmp_path) == [None] * 30
    f.set_count(tmp_path, 30, 12)
    f.set_count(tmp_path, 1, 7)
    assert f.load_counts(tmp_path) == [7] + [None]*28 + [12]
    assert checks.check_field(tmp_path) == 2
    f.set_count(tmp_path, 30, None)
    assert f.load_counts(tmp_path)[29] is None


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "2"])
def test_invalid_count_preserves_file(tmp_path, value):
    f.set_count(tmp_path, 2, 1)
    with pytest.raises(ValueError):
        f.set_count(tmp_path, 2, value)
    assert f.load_counts(tmp_path)[1] == 1


def test_invalid_external_file_untouched(tmp_path):
    path = tmp_path/"counts.txt"
    path.write_bytes(b"PRIVATE")
    with pytest.raises(ValueError):
        f.set_count(tmp_path, 1, 7)
    assert path.read_bytes() == b"PRIVATE"


def test_registration_preserves_source_and_never_overwrites(tmp_path):
    source = tmp_path/"private.png"
    photo = Image.new("RGB", (100, 80), "white")
    exif = photo.getexif()
    exif[270] = "PRIVATE"
    photo.save(source, exif=exif)
    before = source.read_bytes()
    f.register(tmp_path, "original", 1, source)
    target = tmp_path/"original/01.png"
    assert target.is_file() and source.read_bytes() == before
    with Image.open(target) as copy:
        assert not copy.getexif() and copy.mode == "L"
    with pytest.raises(FileExistsError):
        f.register(tmp_path, "original", 1, source)
    with pytest.raises(ValueError):
        f.register(tmp_path, "..", 1, source)
    assert f.compare(tmp_path, f.load_counts(tmp_path))[0].rescan == "누락"


def test_side_specific_errors(tmp_path):
    root = tmp_path/"original"
    root.mkdir()
    for name in ("01.jpg", "01.PNG", "02.tif"):
        (root/name).write_bytes(b"unreadable")
    pic = Image.new("L", (50, 50))
    pic.save(root/"03.tif", save_all=True, append_images=[pic])
    rows = f.compare(tmp_path, [1]*30)
    assert [r.original for r in rows[:3]] == ["동일 번호 중복", "읽기 실패", "여러 페이지"]
    assert all(r.rescan == "누락" and not r.matched for r in rows)


def test_duplicate_flags_both_rows_even_with_missing_partner(tmp_path):
    def reader(folder, i):
        if i == 3 and folder.name == "rescan":
            raise OSError("PRIVATE")
        signature = (folder.name, 1 if i == 3 else i)
        return signature, Counter({("Code128", "]C0", b"secret"): 1})
    rows = f.compare(tmp_path, [1]*30, reader)
    assert rows[0].reason == rows[2].reason == "같은 이미지 재사용"
    assert sum(r.matched for r in rows) == 28


@pytest.mark.parametrize("other, expected, reason", [
    (("EAN13", "]C0", b"001"), 1, "종류"),
    (("Code128", "]C1", b"001"), 1, "AIM"),
    (("Code128", "]C0", b"01"), 1, "데이터"),
    (("Code128", "]C0", b"001 "), 1, "데이터"),
    (("Code128", "]C0", b"001"), 2, "양쪽 기준"),
    (("Code128", "]C0", b"001"), None, "입력 필요"),
])
def test_no_approximate_match(other, expected, reason):
    before = Counter({("Code128", "]C0", b"001"): 1})
    assert reason in f._difference(before, Counter({other: 1}), expected)


def test_changed_distribution_with_equal_total():
    a, b = ("QR", "]Q1", b"A"), ("QR", "]Q1", b"B")
    assert "반복" in f._difference(Counter([a, a, b]), Counter([a, b, b]), 3)


def test_csv_excludes_identifiers(tmp_path):
    def reader(folder, i):
        if i == 1:
            raise RuntimeError("PRIVATE")
        return (folder, i), Counter({("Code128", "]C0", b"=PRIVATE"): 1})
    rows = f.compare(tmp_path, [1]*30, reader)
    target = tmp_path/"summary.csv"
    f.write_csv(target, rows)
    data = target.read_text(encoding="utf-8-sig")
    assert "PRIVATE" not in data and str(tmp_path) not in data
    assert len(list(csv.reader(data.splitlines()))) == 31
    with pytest.raises(FileExistsError):
        f.write_csv(target, rows)


def test_30_synthetic_pairs_and_bad_rescan(tmp_path):
    for name in f.SIDES:
        (tmp_path/name).mkdir()
    (tmp_path/"counts.txt").write_text("1\n"*30, encoding="utf-8-sig")
    for i in range(30):
        kind, value, dpi = checks._sample(i)
        photo = Image.fromarray(checks._symbol(kind, value, 3 if dpi == 203 else 4))
        photo.save(tmp_path/f"original/{i+1:02d}.png")
        ImageOps.expand(photo, border=17, fill=255).save(tmp_path/f"rescan/{i+1:02d}.png")
    assert checks.check_field(tmp_path) == 0
    Image.new("L", (200, 200), 255).save(tmp_path/"rescan/21.png")
    assert checks.check_field(tmp_path) == 1
    rows = f.compare(tmp_path, f.load_counts(tmp_path))
    assert sum(row.matched for row in rows) == 29 and rows[20].reason == "재촬영 미판독"


@pytest.mark.skipif(sys.platform != "win32" and not os.environ.get("DISPLAY"), reason="desktop required")
def test_desktop_field_window(tmp_path, monkeypatch):
    from barcode_label_automation import ai_field_ui as ui
    root = ui.tk.Tk()
    try:
        work = ui.Workbench(root)
        folder = tmp_path/"현장 시험"
        folder.mkdir()
        work.open_folder(folder)
        assert len(work.table.get_children()) == 30
        photo = Image.fromarray(checks._symbol("code128", "000123", 3))
        a, b = tmp_path/"before.png", tmp_path/"after.png"
        photo.save(a)
        ImageOps.expand(photo, border=18, fill=255).save(b)
        selected = iter((str(a), str(b)))
        monkeypatch.setattr(ui.filedialog, "askopenfilename", lambda **kw: next(selected))
        monkeypatch.setattr(ui.simpledialog, "askinteger", lambda *args, **kw: 1)
        work.buttons[0].invoke()
        work.buttons[1].invoke()
        work.buttons[2].invoke()
        work.buttons[3].invoke()
        work.buttons[4].invoke()
        limit = time.monotonic() + 20
        while work.busy and time.monotonic() < limit:
            root.update()
            time.sleep(.01)
        assert not work.busy and sum(r.matched for r in work.rows) == 1
        assert "1/30" in work.status.get()
        target = tmp_path/"대조.csv"
        monkeypatch.setattr(ui.filedialog, "asksaveasfilename", lambda **kw: str(target))
        work.buttons[5].invoke()
        assert "판독 일치" in target.read_text(encoding="utf-8-sig")
    finally:
        root.destroy()
