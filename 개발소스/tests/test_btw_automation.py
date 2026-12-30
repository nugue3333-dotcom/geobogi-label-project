"""Synthetic Windows automation responses only. No installed COM server needed."""
import json
from pathlib import Path
import subprocess

import pytest

from barcode_label_automation import btw_automation as bt


def row(kind=5, **changes):
    return dict({'kind': kind, 'X': 1, 'Y': 2, 'Width': 18, 'Height': 7,
                 'value': '0012', 'hidden': False}, **changes)


def data(*rows):
    return {'width': 60, 'height': 30, 'rows': list(rows)}


def test_editable_values():
    template, warnings = bt._convert(data(row(4), row(5, value=' 공백 '), row(9, value='1\r\n2')))
    code, text, rich = template['elements']
    assert code['type'] == 'barcode' and code['barcode_type'] == 'unconfirmed'
    assert code['text'] == '0012' and text['text'] == ' 공백 '
    assert rich['type'] == 'multiline_text' and rich['text'] == '1\n2'
    assert all(o['review_source'] == 'btw' and o['review_confirmed'] is False
               and o['printable'] for o in template['elements'])
    assert any('바코드' in msg for msg in warnings)


@pytest.mark.parametrize('hidden', [None, True, 'False', 0])
def test_nonprinting_unknown_or_hidden(hidden):
    template, warnings = bt._convert(data(row(hidden=hidden)))
    assert not template['elements'][0]['printable']
    assert any('차단' in msg for msg in warnings)


def test_geometry():
    line = dict(kind=2, LineStartX=4, LineStartY=25, LineEndX=4, LineEndY=5, hidden=False)
    template, warnings = bt._convert(data(
        row(X=57, Y=29, Width=None, Height=None), line, row(3), row(8), row(6),
        dict(line, LineEndX=20), dict(line, LineStartY=5, LineEndX=13)))
    text, vertical, box, horizontal = template['elements']
    assert text['x']+text['width'] <= 60 and text['y']+text['height'] <= 30
    assert vertical['type'] == 'line' and vertical['rotation'] == 90 and vertical['height'] == 20
    assert horizontal['rotation'] == 0 and horizontal['width'] == 9 and box['type'] == 'box'
    assert any('3개 제외' in msg for msg in warnings)
    assert any('조정' in msg for msg in warnings)


@pytest.mark.parametrize('record', [row(4, value=12), row(value=''), row(value='{{db}}'),
                                     row(value='\0'), row(4, value='000\n2'),
                                     row(X=None), row(X=float('nan')), row(RotationAngle=23),
                                     row(6), row(3), row(9, value='a'*4097)])
def test_fail_closed_without_a_reviewable_value(record):
    with pytest.raises(ValueError):
        bt._convert(data(record))


@pytest.mark.parametrize('doc', [{}, None, data(), data(*([row()]*513)), dict(data(row()), width=0),
                                 dict(data(row()), height=float('inf'))])
def test_invalid_result(doc):
    with pytest.raises(ValueError):
        bt._convert(doc)


@pytest.fixture
def original(tmp_path, monkeypatch):
    file = tmp_path / "한글 $x ' $.BTW"
    file.write_bytes(b'\r\nBar Tender Format File\r\n\x1aDEMO')
    monkeypatch.setattr(bt, '_powershell', lambda: Path('powershell.exe'))
    return file


@pytest.mark.parametrize('status', ['ok', 'bad_json', 'timeout', 'nonzero', 'oversized'])
def test_temporary_copy_cleanup(original, monkeypatch, status):
    original_data = original.read_bytes()
    temp = []

    def run(args, *, cwd, timeout, stdin, stdout, stderr, **kwargs):
        assert args[-1] == bt._SCRIPT and str(original) not in ' '.join(args)
        assert '.Close(1)' in bt._SCRIPT and '.Quit(' not in bt._SCRIPT
        assert '.Save(' not in bt._SCRIPT and '.Print(' not in bt._SCRIPT
        assert '-NoProfile' in args and '-NonInteractive' in args and 0 < timeout <= 60
        assert stderr == subprocess.DEVNULL and stdin == subprocess.DEVNULL
        copy = Path(cwd) / 'input.btw'
        temp.append(copy)
        assert copy.read_bytes() == original_data and not copy.samefile(original)
        copy.write_bytes(b'changed')
        if status == 'timeout':
            raise subprocess.TimeoutExpired(args, timeout)
        payload = json.dumps(data(row(value='한글')), ensure_ascii=False).encode('utf8')
        if status == 'bad_json':
            payload = b'{'
        elif status == 'oversized':
            payload += b' ' * bt.MAX_BODY
        return subprocess.CompletedProcess(args, int(status == 'nonzero'), payload)

    monkeypatch.setattr(bt.subprocess, 'run', run)
    if status == 'ok':
        template, _ = bt.import_objects(original)
        assert template['elements'][0]['text'] == '한글'
    else:
        with pytest.raises(ValueError):
            bt.import_objects(original)
    assert len(temp) == 1 and not temp[0].parent.exists()
    assert original.read_bytes() == original_data


def test_invalid_source_never_runs(original, monkeypatch):
    monkeypatch.setattr(bt.subprocess, 'run', lambda *a, **k: pytest.fail('unexpected process'))
    with pytest.raises(ValueError):
        bt.import_objects(original.parent)
    original.write_bytes(b'not a label')
    with pytest.raises(ValueError):
        bt.import_objects(original)
