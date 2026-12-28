from io import BytesIO
from pathlib import Path

import pytest

from scripts import ocr_package as ocr


def test_catalog_contract():
    from barcode_label_automation.ocr_languages import NAMES

    entries = ocr.catalog()
    assert set(NAMES) | {"osd"} == {k.removesuffix(".traineddata") for k in entries}
    assert len(entries) == 161
    assert {"osd", "kor", "eng", "chi_sim", "chi_tra", "rus", "jpn", "script/Latin"} <= {
        Path(name).with_suffix("").as_posix() for name in entries
    }
    assert {"equ.traineddata", "frk.traineddata"}.isdisjoint(entries)


def test_verify_only_accepts_exact_set(tmp_path, monkeypatch):
    model = tmp_path / "script/Latin.traineddata"
    model.parent.mkdir()
    model.write_bytes(b"model")
    license_file = tmp_path / ocr.LICENSE
    license_file.write_bytes(b"license")
    monkeypatch.setattr(ocr, "LICENSE_BLOB", ocr.blob_id(license_file))
    expected = ocr.blob_id(model)
    monkeypatch.setattr(ocr, "catalog", lambda: {"script/Latin.traineddata": expected})
    ocr.verify(tmp_path)
    extra = tmp_path / "eng.traineddata"
    extra.write_bytes(b"incorrect")
    with pytest.raises(ValueError, match="list mismatch"):
        ocr.verify(tmp_path)
    extra.unlink()
    model.write_bytes(b"other")
    with pytest.raises(ValueError, match="file mismatch"):
        ocr.verify(tmp_path)
    model.unlink()
    with pytest.raises(ValueError, match="list mismatch"):
        ocr.verify(tmp_path)


def test_atomic_staging_preserves_previous_model(tmp_path, monkeypatch):
    model = tmp_path / "eng.traineddata"
    model.write_bytes(b"current")
    monkeypatch.setattr(ocr.urllib.request, "urlopen", lambda *a, **k: BytesIO(b"corrupt"))
    with pytest.raises(ValueError, match="Unexpected contents"):
        ocr.stage_one(model, model.name, ocr.catalog()[model.name])
    assert model.read_bytes() == b"current"
    assert list(tmp_path.iterdir()) == [model]
