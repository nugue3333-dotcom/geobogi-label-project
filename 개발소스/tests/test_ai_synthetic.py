"""Barcode-only regression suite. No API, camera, printer or customer files."""
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from scripts import check_ai_samples as checks


@pytest.mark.parametrize("index", range(30))
def test_corrected_symbol_and_mock_output(index):
    assert checks.synthetic_case(index) <= checks.MAX_ERROR_MM


def test_coverage_and_same_digits():
    samples = [checks._sample(i) for i in range(30)]
    assert len(set(samples)) == 30
    assert Counter(dpi for _, _, dpi in samples) == {203: 15, 300: 15}
    assert all({dpi for k, _, dpi in samples if k == kind} == {203, 300}
               for kind in checks.FORMATS)
    for i in range(0, 30, 5):
        assert samples[i][1] == samples[i + 1][1]
        assert samples[i][0] != samples[i + 1][0]
    assert any(value.startswith("00") for _, value, _ in samples)


def test_field_reader_checks_bytes_format_and_multiplicity(monkeypatch):
    first, second = checks._sample(0), checks._sample(1)
    # Identical digits on EAN-13 and Code 128 must not compare equal.
    one = checks._symbol(*first[:2], 3)
    two = checks._symbol(*second[:2], 3)
    assert checks._codes(one) != checks._codes(two)
    pair = np.hstack((two, two))
    monkeypatch.setattr(Path, "glob", lambda *_: [Path("01.png")])
    monkeypatch.setattr(Image, "open", lambda *_: Image.fromarray(pair))
    _, scan = checks._read_sample(Path("original"), 1)
    assert sum(scan.values()) == 2
    assert scan != checks._codes(two)


@pytest.mark.parametrize("fault", ["none", "count", "payload", "aim", "repeat", "missing", "empty"])
def test_offline_field_counts_without_exposing_data(monkeypatch, capsys, fault):
    def load(folder, number):
        altered = number == 12 and folder.name == "rescan"
        if altered and fault == "missing":
            raise OSError("PRIVATE-PATH")
        token = ("original" if altered and fault == "repeat" else folder.name, number)
        raw = b"PRIVATE-002" if altered and fault == "payload" else b"PRIVATE-001"
        aim = "]C1" if altered and fault == "aim" else "]C0"
        codes = Counter({("Code128", aim, raw): 1})
        return token, (Counter() if fault == "empty" else codes)

    monkeypatch.setattr(checks, "_read_sample", load)
    monkeypatch.setattr(Path, "exists", lambda *_: True)
    monkeypatch.setattr(Path, "read_text", lambda *_a, **_k: ("2\n" if fault == "count" else "1\n") * 30)
    status = checks.check_field(Path("samples"))
    assert status == (0 if fault == "none" else 1)
    assert "PRIVATE" not in capsys.readouterr().out
