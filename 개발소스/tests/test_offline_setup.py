"""Synthetic setup data. Both the old ZIP and a missing ZIP must be irrelevant."""
import hashlib
import json
import lzma
import sys
import zlib

import pytest

from scripts import offline_setup as installer


def package(folder, monkeypatch):
    font = b"font"
    app = b"app"
    compressed = zlib.compress(font)
    data = {"designer.exe": app, "assets/fonts/NotoSansCJKkr-Regular.otf": font,
            "guide": b"notes", "tools/ocr/tessdata/kor.traineddata": b"model"}
    files = {key: [len(value), hashlib.sha256(value).hexdigest()] for key, value in data.items()}
    index = dict(files=files, apps={"designer.exe": [[0, 3]]}, font=[3, len(compressed)],
                 others=["guide"], ocr=["tools/ocr/tessdata/kor.traineddata"])
    raw = json.dumps(index).encode()
    monkeypatch.setattr(installer, "INDEX_SHA", hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(sys, "executable", str(folder / "setup.exe"))
    (folder / "setup_index.json").write_bytes(raw)
    (folder / "program.bin").write_bytes(app + compressed)
    (folder / "ocr.xz").write_bytes(lzma.compress(b"model"))
    (folder / "other.xz").write_bytes(lzma.compress(b"notes"))
    return data


@pytest.mark.parametrize("stale", [True, False])
def test_installer_never_reads_adjacent_zip(tmp_path, monkeypatch, stale):
    data = package(tmp_path, monkeypatch)
    if stale:
        (tmp_path / "ChaeumLAB_100_OCR.zip").write_bytes(b"stale")
    target = tmp_path / "Programs" / "app"
    installer.install(tmp_path, target, lambda _: None)
    for name, value in data.items():
        assert (target / name).read_bytes() == value
    (target / "guide").write_bytes(b"customer edits")
    with pytest.raises(FileExistsError):
        installer.install(tmp_path, target, lambda _: None)
    assert (target / "guide").read_bytes() == b"customer edits"


@pytest.mark.parametrize("name,payload", [("program.bin", b"bad"), ("ocr.xz", lzma.compress(b"wrong")),
                                         ("other.xz", lzma.compress(b"notesx")), ("setup_index.json", b"{}")])
def test_corruption_does_not_leave_partial_install(tmp_path, monkeypatch, name, payload):
    package(tmp_path, monkeypatch)
    if name == "program.bin":
        payload += (tmp_path / name).read_bytes()[3:]
    (tmp_path / name).write_bytes(payload)
    target = tmp_path / "Programs" / "app"
    with pytest.raises(ValueError):
        installer.install(tmp_path, target, lambda _: None)
    assert not target.exists() and not list(target.parent.glob("*"))
