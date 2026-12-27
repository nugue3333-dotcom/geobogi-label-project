"""The model and the local decoder are independently observable."""
import json
import pytest
from scripts import check_relay_draft as check


@pytest.fixture
def symbols():
    return [dict(type="barcode", text=value, x=32, y=9+12*i, width=57, height=7,
                 review_source="code_read", barcode_type="code128", confidence=.98)
            for i, value in enumerate(check.ORDER)]


def test_offline_default(monkeypatch, capsys):
    monkeypatch.setattr(check._PilotProbe, "run", lambda *_:pytest.fail("network"))
    assert check.main([]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["images_sent"] == 0 and data["matches"] == 7 and data["codes_ok"]


def test_loss_duplicate_and_symbology(symbols):
    assert check.score(symbols)["codes_ok"]
    symbols[2]["text"] = "13298"
    symbols[-1]["barcode_type"] = "ean13"
    symbols.append(symbols[1])
    result = check.score(symbols)
    assert result["matches"] == 6 and not result["leading_zeros"] and not result["codes_ok"]
    assert result["duplicates"] == result["missing"] == result["wrong_type"] == 1
    assert result["extra"] == 2


def test_order_and_source_required(symbols):
    symbols[0]["y"] = 22
    assert not check.score(symbols)["codes_ok"]
    symbols[0]["y"] = 9
    symbols[0]["review_source"] = "ocr_estimate"
    assert not check.score(symbols)["codes_ok"]


def test_bad_model_claim_reconciled_once(symbols, monkeypatch, capsys):
    symbols[2]["text"] = "13298"
    calls = []
    def once(self, image):
        calls.append(1)
        return dict(version=1, coordinate_unit="mm", label=dict(width_mm=100,height_mm=100), elements=symbols)
    monkeypatch.setattr(check._PilotProbe, "run", once)
    monkeypatch.setenv("CL_RELAY_ORIGIN", "https://pilot.example")
    monkeypatch.setenv("CL_PROBE_TOKEN", "clt_" + "t"*43)
    monkeypatch.setenv("CL_CREDITS", "pilot")
    assert check.main(["--approve-one-call"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["raw_matches"] == 6 and result["codes_ok"] and result["matches"] == 7
    assert calls == [1] and "00013298" not in str(result)
