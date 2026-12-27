"""Explicit coordinate frames and anonymous in-memory diagnostics for R5.2.

Only numeric geometry, counts and fixed enums may enter a diagnostic.
Never use a value, a row number or a group ID to select a reading.
"""
from __future__ import annotations
from collections import Counter
from math import isfinite

XYWH = ('x', 'y', 'width', 'height')
UNITS = ('mm', 'normalized_1000', 'px')
REASONS = {
    'matched':'위치·종류·값 일치', 'corrected':'위치 연결 후 판독값 적용',
    'disjoint':'겹치는 판독 영역 없음', 'weak_overlap':'면적 기준 미달',
    'no_reads':'로컬 판독 없음', 'multiple_reads':'여러 판독 영역과 겹침',
    'competing_claims':'한 판독에 후보 여러 개', 'ratio':'너비·높이 비율 벗어남',
    'unsupported':'지원하지 않는 코드', 'retail':'UPC-A와 EAN-13 구분 필요',
    'released':'반복 코드 분리', 'clipped':'경계 또는 최소 크기 보정',
    'manual':'사용자 위치 연결'
}

class CoordinateError(ValueError):
    """Only fixed messages suitable for display."""

def convert(raw, width, height, image_size):
    unit=raw.get('coordinate_unit','mm')
    if unit not in UNITS or any(k in raw for k in ('unit','coordinate_system','bbox_format')):
        raise CoordinateError('좌표 단위가 불명확합니다.')
    if unit=='px':
        dims=raw.get('image_width_px'),raw.get('image_height_px')
        if (not image_size or any(type(v) is not int or v<=0 for v in dims)
                or dims!=tuple(image_size)):
            raise CoordinateError('픽셀 좌표의 기준 크기가 전송 이미지와 다릅니다.')
        sx,sy=width/dims[0],height/dims[1]
    elif unit=='normalized_1000':
        sx,sy=width/1000.,height/1000.
    else:
        sx,sy=1.,1.
    return unit,(sx,sy,sx,sy)

def _from_corners(item, unit, xywh):
    corners = item["box_2d"]
    if (unit != "normalized_1000" or not isinstance(corners, list) or len(corners) != 4
            or any(type(v) not in (int, float) or not 0 <= v <= 1000 for v in corners)):
        raise CoordinateError("모서리 좌표의 단위 또는 범위가 잘못되었습니다.")
    top, left, bottom, right = corners
    w, h = right-left, bottom-top
    if min(w,h) < 0 or (min(w,h)==0 and item.get("type")!="line"):
        raise CoordinateError("모서리 좌표의 순서가 잘못되었습니다.")
    # Only accept redundant fields that describe the same rectangle.
    # Allow a single normalized unit for rounding, never a nearest-row search.
    canonical = [left, top, w, h]
    forms = [canonical, [left, top, right, bottom], [top, left, h, w],
             [top, left, bottom, right], [top, left, w, h]]
    if not any(all(abs(a-b)<=1 for a,b in zip(xywh, form)) for form in forms):
        raise CoordinateError("모서리와 위치·크기 좌표가 서로 다릅니다.")
    return canonical


def scale(item, unit, factors, width, height):
    if any(k in item for k in ('coordinate_unit','unit','coordinate_system','bbox_format')):
        raise CoordinateError('개별 항목에 다른 좌표 단위가 있습니다.')
    box=[item.get(k) for k in XYWH]
    if any(type(n) not in (int,float) or abs(n)>10_000_000 or not isfinite(n) for n in box):
        raise CoordinateError('숫자가 아닌 좌표 또는 범위를 벗어난 좌표입니다.')
    canonical = _from_corners(item, unit, box) if "box_2d" in item else box
    mm=[round(v*f,8) for v,f in zip(canonical,factors)]
    x,y,w,h=mm
    if (w<0 or h<0 or (item.get('type')!='line' and min(w,h)<=0)
            or x+w<0 or y+h<0 or x>width or y>height
            or (item.get('type')!='line' and (x>=width or y>=height or x+w<=0 or y+h<=0))):
        raise CoordinateError('라벨을 벗어난 좌표가 있습니다. 좌표 단위와 기준 크기를 확인하세요.')
    return {**item,**dict(zip(XYWH,mm))},box,mm

def coords(item):
    return [round(float(item[k]),4) for k in XYWH]

def record(trace, claims, reads, matches, reasons, boxes, released):
    if trace is None:
        return
    order=sorted(range(len(reads)),key=lambda i:(reads[i].box[1],reads[i].box[0],i))
    index={idx:pos+1 for pos,idx in enumerate(order)}
    trace['local_mm']=[[round(float(v),4) for v in reads[i].box] for i in order]
    trace.setdefault('coordinate_unit','mm')
    rows=trace.setdefault('claims',[])
    if not rows:
        rows.extend(dict(raw=b,mm=b,box=b,clipped=False) for b in boxes)
    if len(rows)!=len(claims):
        raise ValueError('진단할 코드 후보 수가 일치하지 않습니다.')
    for i,(item,found) in enumerate(zip(claims,matches)):
        row=rows[i]
        reason='released' if id(item) in released else reasons[i]
        row.update(candidate=i+1,overlaps=sorted(index[n] for n in found),reason=reason)
        if reason in ('matched','corrected'):
            row['paired_with']=index[found[0]]
    trace['reasons']=dict(Counter(row['reason'] for row in rows))

def summary(trace):
    if not trace: return ''
    return ' · '.join(f'{REASONS[k]} {v}건' for k,v in trace.get('reasons',{}).items())

def report(trace):
    head={'px':'전송 픽셀','mm':'mm','normalized_1000':'정규화 0~1000'}[trace['coordinate_unit']]
    lines=[f'입력 단위  {head}    |    좌상단 x, y, 너비, 높이 순', '']
    def box(values):
        return '  '.join(f'{v:.3f}'.rstrip('0').rstrip('.') for v in values)
    for row in trace['claims']:
        targets=', '.join('L'+str(k) for k in row['overlaps']) or '없음'
        lines.extend([f"A{row['candidate']}   {REASONS[row['reason']]}    |    면적 통과 {targets}",
                      '  입력   '+box(row['raw']), '  mm     '+box(row['mm']),
                      '  적용 전  '+box(row['box'])+('  [경계 보정]' if row['clipped'] else ''),''])
    lines.append('로컬 판독 영역 (mm)')
    lines.extend(f'L{i}   '+box(b) for i,b in enumerate(trace['local_mm'],1))
    return '\n'.join(lines)
