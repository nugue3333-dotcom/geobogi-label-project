"""Explicit, trusted-file-only import via locally installed BarTender.

The caller must get consent before invoking this module. Opening a document and
reading DesignObject.Value may run its scripts or evaluate external data.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

from .bartender_document import MAX_BODY, MAX_FILE

# The script receives no filename, object value or other interpolated command.
# BtObjectType: line=2, box=3, barcode=4, text=5, rich text=9.
# Height/Width may be unavailable for ordinary text, even when X/Y are valid.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
function Property($item, $name) {
    try { return $item.$name } catch { return $null }
}
$doc = $null
try {
    $app = New-Object -ComObject BarTender.Application
    $path = [IO.Path]::GetFullPath('input.btw')
    $doc = $app.Formats.Open($path, $false, '')
    $doc.MeasurementUnits = 3
    if ($doc.MeasurementUnits -ne 3) { throw 'units' }
    $page = $doc.PageSetup
    $items = $doc.Objects
    $count = [int]$items.Count
    if ($count -lt 1 -or $count -gt 512) { throw 'count' }
    $rows = @(for ($i=1; $i -le $count; $i++) {
        try {
            $item = $items.Item($i)
            $kind = [int]$item.Type
            $row = @{kind=$kind; hidden=(Property $item 'DoNotPrint')}
            if ($kind -eq 2) {
                foreach ($key in 'LineStartX','LineStartY','LineEndX','LineEndY') {
                    $row[$key] = Property $item $key
                }
            } elseif ($kind -in 3,4,5,9) {
                foreach ($key in 'X','Y','Width','Height','RotationAngle') {
                    $row[$key] = Property $item $key
                }
                if ($kind -in 4,5,9) {
                    $v = Property $item 'Value'
                    if ($v -is [string] -and $v.Length -le 4096) { $row.value = $v }
                    $row.size = Property $item 'FontSize'
                    $row.bold = Property $item 'FontBold'
                }
            }
            if ($kind -in 2,3) { $row.stroke = Property $item 'LineThickness' }
            $row
        } catch { @{kind=-1} }
    })
    $result = @{width=$page.LabelWidth; height=$page.LabelHeight; rows=$rows}
    $json = ConvertTo-Json -InputObject $result -Depth 4 -Compress
    if ([Text.Encoding]::UTF8.GetByteCount($json) -gt 4194304) { throw 'length' }
} finally {
    if ($null -ne $doc) { [void]$doc.Close(1) }
}
[Console]::Write($json)
"""

_ERROR = "BarTender 개체를 읽을 수 없습니다. Windows의 Automation 또는 Enterprise 설치와 문서를 확인하세요."


def _number(value):
    if type(value) not in (int, float) or not -10000 <= value <= 10000:
        raise ValueError(_ERROR)
    return float(value)


def _element(row, width, height):
    if not isinstance(row, dict) or type(row.get('kind')) is not int:
        raise ValueError(_ERROR)
    kind = row['kind']
    obj = {'rotation': 0, 'printable': row.get('hidden') is False}
    estimated = False
    if kind == 2:
        x1, y1, x2, y2 = (_number(row.get(k)) for k in ('LineStartX','LineStartY','LineEndX','LineEndY'))
        x, y, w, h = min(x1, x2), min(y1, y2), abs(x1-x2), abs(y1-y2)
        if w == 0 and h >= 1:
            x, w = x - .5, 1
            obj['rotation'] = 90
        elif h == 0 and w >= 1:
            y, h = y - .5, 1
        else:
            raise ValueError(_ERROR)
        obj['type'] = 'line'
    elif kind in (3, 4, 5, 9):
        x, y = _number(row.get('X')), _number(row.get('Y'))
        angle = _number(row.get('RotationAngle') or 0) % 360
        if angle not in (0, 90, 180, 270):
            raise ValueError(_ERROR)
        obj['rotation'] = int(angle)
        w, h = _number(row.get('Width') or 0), _number(row.get('Height') or 0)
        if kind == 3:
            obj['type'] = 'box'
            if min(w, h) <= 0:
                raise ValueError(_ERROR)
        else:
            text = row.get('value')
            if (not isinstance(text, str) or not text.strip() or len(text) > 4096
                    or '{' in text or '}' in text
                    or any(not ch.isprintable() and ch not in '\r\n' for ch in text)):
                raise ValueError(_ERROR)
            if kind == 4 and ('\r' in text or '\n' in text):
                raise ValueError(_ERROR)
            text = text.replace('\r\n', '\n').replace('\r', '\n')
            size = max(4, min(144, _number(row.get('size') or 10)))
            obj.update(type='multiline_text' if '\n' in text else 'text', text=text,
                       field='', font_name='Noto Sans CJK KR', font_size=size,
                       bold=row.get('bold') is True, fit_text_to_box=True, align='left',
                       review_source='btw', review_confirmed=False)
            if kind == 4:
                obj.update(type='barcode', barcode_type='unconfirmed', align='center')
            estimated = min(w, h) <= 0
            if w <= 0:
                w = 35 if kind == 4 else max(5, max(map(len, text.split('\n'))) * size * .25)
            if h <= 0:
                h = 12 if kind == 4 else size * .45 * (text.count('\n') + 1)
    else:
        raise ValueError(_ERROR)

    if kind in (2, 3):
        obj.update(arrange='behind', stroke_width=max(.1, min(5, _number(row.get('stroke') or .3))))
    # COM reports anchor coordinates, not a guaranteed top-left bounding box.
    w1, h1 = min(width, max(1, w)), min(height, max(1, h))
    x1, y1 = max(0, min(width - w1, x)), max(0, min(height - h1, y))
    obj.update(x=round(x1, 3), y=round(y1, 3), width=round(w1, 3), height=round(h1, 3))
    return obj, estimated or (x1, y1, w1, h1) != (x, y, w, h)


def _convert(data):
    if not isinstance(data, dict):
        raise ValueError(_ERROR)
    width, height = (_number(data.get(key)) for key in ('width', 'height'))
    rows = data.get('rows')
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 512
            or min(width, height) < 1 or max(width, height) > 1600):
        raise ValueError(_ERROR)
    elements = []
    estimated = 0
    for row in rows:
        try:
            obj, adjusted = _element(row, width, height)
        except ValueError:
            continue
        estimated += adjusted
        elements.append(obj)
    if not any(obj.get('review_source') for obj in elements):
        raise ValueError("읽을 수 있는 문자나 바코드가 없습니다. 미리보기 변환을 사용하세요.")
    warnings = ['현재 값만 가져왔습니다. DB 연결·스크립트·서식은 유지되지 않습니다. 위치와 회전을 대조하세요.']
    if estimated:
        warnings.append(f'크기 또는 위치를 추정·조정한 개체 {estimated}개')
    if len(rows) > len(elements):
        warnings.append(f'지원하지 않거나 읽지 못한 개체 {len(rows)-len(elements)}개 제외')
    if any(obj['type'] == 'barcode' for obj in elements):
        warnings.append('바코드 종류와 실제 인코딩 값을 지정·확인하세요.')
    if any(not obj['printable'] for obj in elements):
        warnings.append('비인쇄 개체 또는 인쇄 여부를 읽지 못한 개체의 인쇄를 차단했습니다.')
    label = dict(width_mm=round(width, 3), height_mm=round(height, 3))
    return dict(version=1, label=label, elements=elements), warnings


def _powershell():
    if sys.platform != 'win32':
        raise ValueError(_ERROR)
    system = Path(os.environ.get('SystemRoot', ''))
    exe = system / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    if not exe.is_absolute() or not exe.is_file():
        raise ValueError(_ERROR)
    return exe


def import_objects(path: Path) -> tuple[dict, list[str]]:
    """Read a temporary copy after explicit user approval. Never save or print."""
    exe = _powershell()
    try:
        info = path.lstat()
        if (path.suffix.casefold() != '.btw' or not stat.S_ISREG(info.st_mode)
                or info.st_size > MAX_FILE
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(_ERROR)
        with path.open('rb') as source:
            raw = source.read(MAX_FILE + 1)
        if (not raw.startswith(b'\r\nBar Tender Format File\r\n') or b'\x1a' not in raw[:8192]
                or len(raw) > MAX_FILE):
            raise ValueError(_ERROR)
        with tempfile.TemporaryDirectory(prefix='btw-copy-') as folder:
            (Path(folder) / 'input.btw').write_bytes(raw)
            result = subprocess.run(
                [str(exe), '-NoLogo', '-NoProfile', '-NonInteractive', '-STA', '-Command', _SCRIPT],
                cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            if result.returncode or len(result.stdout) > MAX_BODY:
                raise ValueError(_ERROR)
            data = json.loads(result.stdout.decode('utf-8-sig'))
    except subprocess.TimeoutExpired:
        raise ValueError("BarTender 응답 시간이 초과되었습니다. 열려 있는 대화상자를 확인하세요.") from None
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        raise ValueError(_ERROR) from None
    return _convert(data)
