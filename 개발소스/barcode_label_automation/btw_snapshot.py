"""Read saved values for two additional BTW record families. No evaluation or path lookup."""
import base64
import io
import struct
import textwrap
import zlib
from collections import defaultdict

from PIL import Image, ImageOps

from .bartender_document import (
    EMPTY, MAX_BODY, MAX_FILE, MM, Item, _check, _definition, _name, _string, _tag, _unpack,
)
from .bartender_preview import read_preview_stream

VALUE = _tag('(???) ???-????') + EMPTY + b'\xff'*4
BOX = _tag('Box Options')
ROOT = b'\x01\0\0\0' + EMPTY + bytes(4) + b'\x01\x02\0\0\0'


def _value(data, start):
    _check(data.startswith(EMPTY[:3], start))
    n = data[start+3]
    p = start+4
    if n == 255:
        n, = struct.unpack_from('<H', data, p)
        p += 2
    _check(0 < n <= 2048 and p+2*n <= len(data))
    text = data[p:p+2*n].decode('utf-16le').strip().replace('\r\n', '\n').replace('\r', '\n')
    _check(text and all(c.isprintable() or c == '\n' for c in text))
    _check('{' not in text and '}' not in text and text.count('\n') < 32)
    return text, p+2*n


def _cached(data, start, end, *, external=False):
    _check(data.count(VALUE, start, end) == 1)
    text, pos = _value(data, data.index(VALUE, start, end)+len(VALUE))
    _check(pos < end and data[pos] == 1)
    if external or data.startswith(EMPTY,pos+1):
        _check(data.startswith(EMPTY, pos+1))
    else:
        other, stop = _value(data, pos+1)
        _check(other == text and stop <= end)
    return text


def _bound(data, key, limit, *, external=False):
    pair = _tag(key) + b'\x03\x80' + _tag(key)
    _check(data.count(pair, 0, limit) == 1)
    start = data.index(pair, 0, limit)+len(pair)
    _check(data.startswith(bytes(4)+EMPTY, start))
    marker = data.index(VALUE, start, min(start+2048, limit))
    _check(data[marker-2:marker] == b'\xff\x00')
    end = _cache_end(data, marker, external, limit)
    return _cached(data, start, end, external=external)


def _cache_end(data, marker, external, limit):
    _, pos = _value(data, marker+len(VALUE))
    end = pos+5 if external else _value(data, pos+1)[1]
    _check(end <= limit)
    return end


def _place(obj, x, y, w, h):
    _check(min(x, y) >= 0 and min(w, h) >= 39)
    obj.update(x=round(x*MM, 3), y=round(y*MM, 3), width=round(w*MM, 3), height=round(h*MM, 3))
    return obj


def _text(value, size, bold=False):
    return dict(type='multiline_text' if '\n' in value else 'text', text=value,
                font_name='Noto Sans CJK KR', font_size=size, field='', align='center',
                bold=bold, fit_text_to_box=True, review_source='btw', review_confirmed=False)


def _frame(data, marker, legacy=False):
    shift = 40 if legacy else 41
    _, p = _name(data, marker+len(BOX)+shift)
    _check(data[p:p+8] == bytes(4)+b'\xff'*4)
    return p+8


def _rich(data, start, image, w, h):
    # Only one title and one HTML frame backed by a single saved text field.
    _check(data.count(_definition(b'RichTextData')) == 1)
    _check(data.count(_definition(b'TextData')) == 1)
    _check(not any(_definition(cls) in data for cls in (b'PictureData', b'BarcodeData', b'LineData', b'BoxData')))
    second = data.index(_definition(b'RichTextData'))
    title_frame = data.index(BOX, start, second)
    _check(_frame(data, title_frame, True) == second)
    title = _cached(data, start, title_frame)
    body_frame = data.index(BOX, second)
    end = _frame(data, body_frame, True)
    _check(data.startswith(b'\x01\x00\xff\xff', end))
    _check(data.count(_definition(b'ScriptDs'), second, body_frame) == 1)
    _check(data.count(_definition(b'ExternalFileDs'), 0, start) == 1)
    pointer = data.index(_definition(b'ScriptDs'), second)
    keys = []
    p = pointer
    while (p := data.find(EMPTY[:3], p+1, body_frame)) >= 0:
        if data[p-4:p] != b'\x01\0\0\0' or data[p+3] in (0,255):
            continue
        key, stop = _string(data, p)
        if data.startswith(bytes(5)+b'\xff\xff', stop) and data.count(_tag(key)+b'\x03\x80'+_tag(key), 0, start):
            keys.append(key)
    _check(len(keys) == 1)
    value = _bound(data, keys[0], start, external=True)
    _check('<' not in value and '>' not in value)
    # The thumbnail supplies layout only. It never supplies field values.
    ink = ImageOps.invert(image.convert('L')).point(lambda c: 255 if c > 100 else 0)
    ink = ink.crop((3,3,image.width-3,image.height-3))
    runs = []
    for y, active in enumerate(ink.getprojection()[1]):
        if active:
            if not runs or y > runs[-1][1]+2:
                runs.append([y,y])
            runs[-1][1] = y
    _check(2 <= len(runs) <= 16)
    result = []
    for text, lines in [(title,runs[:1]), (value,runs[1:])]:
        top, bottom = lines[0][0], lines[-1][1]+1
        left, _, right, _ = ink.crop((0,top,ink.width,bottom)).getbbox()
        if len(lines) > 1:
            _check(' '.join(text.split()) == text)
            text = '\n'.join(textwrap.wrap(text, width=max(8,round((right-left)/((bottom-top)/len(lines)*.49))),
                                          break_long_words=False, break_on_hyphens=False))
        item = _text(text, 10 if not result else 9, not result)
        item['align'] = 'left'
        result.append(_place(item,(left+3)*w/image.width,(top+2)*h/image.height,
                             min(image.width-left-4, (right-left)*1.14)*w/image.width,
                             (bottom-top+2)*h/image.height))
    return result


def _photo(data, p, frame):
    tag = _tag('jpg')
    offset = data.rindex(tag, p, frame)+len(tag)
    size, = struct.unpack_from('<I', data, offset)
    raw = data[offset+4:frame-42]
    _check(len(raw) == size and raw[:3] == b'\xff\xd8\xff' and raw[-2:] == b'\xff\xd9')
    with Image.open(io.BytesIO(raw), formats=['JPEG']) as im:
        _check(0 < im.width*im.height <= 4000000 and max(im.size) <= 8192)
        buf = io.BytesIO()
        pixels = im.convert('RGB')
        pixels.info.clear()
        pixels.save(buf,'PNG')
    encoded = base64.b64encode(buf.getvalue()).decode('ascii')
    _check(len(encoded) <= 2000000)
    return dict(type='image',text='embedded.png',artist_picture_png=encoded,
                image_fit='contain',image_path='',printable=True)


def _grid(data, first, count, w, h):
    pos = first
    lines, entries, ids = [], [], {}
    for index in range(count):
        ref, = struct.unpack_from('<H', data, pos)
        if ref == 65535:
            kind = next(k for k in (b'TextData',b'LineData',b'PictureData')
                        if data.startswith(_definition(k),pos))
            _check(kind not in ids)
            ids[kind] = None
            pos += len(_definition(kind))
        else:
            _check(ref > 32768)
            pos += 2
            kind = next((k for k,v in ids.items() if v == ref), None)
            if kind is None:
                kind = next(reversed(ids))
                _check(ids[kind] is None)
                ids[kind] = ref
        x,y,a,b,mode = struct.unpack_from('<5i',data,pos)
        _check(a == b == 0 and mode in (0,3) and 0 <= x < w and 0 <= y < h)
        page,p = _string(data,pos+20)
        _check(page.startswith('Root.Folder') and page.endswith('.DataSourceGeneral.DataSource'))
        anchor, = struct.unpack_from('<I',data,p+19)
        _check(0<=anchor<=8)
        _,p = _name(data,p+41)
        if kind == b'LineData':
            length,x1,y1,x2,y2,_,pen = struct.unpack_from('<7i',data,p)
            _check((x1 == x2) != (y1 == y2) and (x1 == x2) == (mode == 3))
            _check(abs(x1-x2)+abs(y1-y2) == length >= 40 and 1 <= pen <= 50)
            _check(20 <= min(x1,x2) <= max(x1,x2) <= w-20 and 20 <= min(y1,y2) <= max(y1,y2) <= h-20)
            _check(abs(2*x-x1-x2)<=1 and abs(2*y-y1-y2)<=1)
            lines.append(Item(str(index),'line',min(x1,x2),min(y1,y2),abs(x1-x2),abs(y1-y2),pen))
            pos = p+67
            continue
        frame = data.index(BOX,p)
        pos = _frame(data,frame)
        if kind == b'PictureData':
            _check(mode == 0 and sum(e[2]['type']=='image' for e in entries)<4)
            obj = _photo(data,p,frame)
        else:
            _,q = _string(data,p+1)
            _check(data[q:q+6] == bytes(4)+b'\1\0')
            key,_ = _string(data,q+8)
            if key:
                _check(VALUE not in data[p:frame])
                value = _bound(data,key,first)
            else:
                value = _cached(data,p,frame)
            size,_,_,angle,orientation,weight = struct.unpack_from('<6i',data,frame-181)
            _check(-2000 <= size <= -60 and angle == orientation == mode*900)
            obj = _text('\n'.join(value) if mode else value, -size/20, weight>=600)
            if mode:
                _check('\n' not in value and len(value)<20)
        entries.append((x,y + (0 if mode else (45,0,-45)[anchor//3]),obj,mode))
    _check(lines and entries)
    # A valid table need not contain a picture. Check the trailing object list
    # even when all records happen to be text or lines.
    total, = struct.unpack_from('<H',data,pos)
    _check(total == count)
    order = struct.unpack_from(f'<{count}H',data,pos+2)
    _check(len(set(order)) == count and min(order)>1)
    _check(data.startswith(_definition(b'BackgroundData'), pos+2+count*2+32))
    _check(data.count(BOX, first, data.index(_definition(b'BackgroundData'),pos)) == len(entries))
    _check(any(obj.get('review_source') for _,_,obj,_ in entries))
    result = _cells(lines, entries)
    _check(len(result)==count)
    return result


def _cells(lines, entries):
    # Snap archive anchors near rules into the next cell. Split stacked runs.
    result = [line.element() for line in lines]
    groups = defaultdict(list)
    for x,y,obj,mode in entries:
        xs = sorted({i.x for i in lines if not i.w and i.y-10 <= y <= i.y+i.h+10})
        ys = sorted({i.y for i in lines if not i.h and i.x-10 <= x+30 <= i.x+i.w+10})
        left,right = max(a for a in xs if a <= x+30), min(a for a in xs if a > x+30)
        top,bottom = max(a for a in ys if a <= y), min(a for a in ys if a > y)
        groups[left,top,right,bottom].append((x,y,obj,mode))
    for (l,t,r,b), members in groups.items():
        pad = 16
        for x,y,obj,vertical in members:
            if vertical:
                result.append(_place(obj,l+pad,t+pad,90,b-t-2*pad))
                l += 100
        objects = sorted([(x,y,o) for x,y,o,v in members if not v],key=lambda e:(e[1],e[0]))
        photos = [(x,y,o) for x,y,o in objects if o['type']=='image']
        for x,y,o in sorted(photos,key=lambda e:e[0]):
            side = min(b-t-2*pad,(r-l)//4)
            _check(x < l+side or x > r-side)
            if x < l+side:
                u = l+pad
                l += side+2*pad
            else:
                u = r-side-pad
                r -= side+2*pad
            result.append(_place(o,u,t+(b-t-side)/2,side,side))
        texts = [o for x,y,o in objects if o['type']!='image']
        for j,o in enumerate(texts):
            if photos and len(o['text']) > 45 and ' ' in o['text']:
                o.update(type='multiline_text',text='\n'.join(textwrap.wrap(o['text'],39,break_long_words=False)))
            row = (b-t)/len(texts)
            height = min(row-18, o['font_size']*18*len(o['text'].splitlines()))
            result.append(_place(o,l+pad,t+row*j+(row-height)/2,r-l-2*pad,height))
    return result


def snapshot(path):
    with path.open('rb') as f:
        raw = f.read(MAX_FILE+1)
    _check(len(raw) <= MAX_FILE)
    image = read_preview_stream(io.BytesIO(raw))
    legacy = b'ArchiveVersion=88634' in raw[:8192].split(b'\x1a',1)[0]
    if legacy:
        _check('sheet_cell_mm' in image.info)
        start = raw.index(b'\x1a')+28
        n = raw[start]
        pos = start+1+2*n+4
        if n == 255:
            pos = start+3+2*struct.unpack_from('<H',raw,start+1)[0]+4
        for _ in range(2):
            pos += 4+struct.unpack_from('<I',raw,pos)[0]
        stream = zlib.decompressobj()
        data = stream.decompress(raw[pos+2:],MAX_BODY+1)
        _check(len(data)<=MAX_BODY and stream.eof and not stream.unused_data)
    else:
        _,data = _unpack(raw)
    marker = _tag('BackgroundPicturePage')
    _check(data.count(marker)==1)
    pw,ph,_,top,bottom,left,right,w,h,rows,cols = struct.unpack_from('<11i',data,data.index(marker)-87)
    _check(min(left,right,top,bottom)>=0 and min(h,w)>=400 and max(h,w)<=38000)
    _check(pw == left+right+w*cols and ph == top+bottom+h*rows and abs(image.width*h/(image.height*w)-1)<.015)
    first = data.index(_definition(b'TextData'))
    _check(data[first-19:first-2] == ROOT)
    count, = struct.unpack_from('<H',data,first-2)
    if legacy:
        _check(count==2)
        elements = _rich(data,first,image,w,h)
    else:
        _check(rows==cols==1 and 1<=count<=128)
        elements = _grid(data,first,count,w,h)
    for i,obj in enumerate(elements):
        obj['id'] = f'BT-{i+1}'
    return dict(version=1,label=dict(width_mm=round(w*MM,3),height_mm=round(h*MM,3)),elements=elements)


def editable_snapshot(path):
    try:
        return snapshot(path)
    except (IndexError, ValueError, StopIteration, struct.error, zlib.error, OSError,
            SyntaxError, OverflowError, Image.DecompressionBombError) as error:
        raise ValueError('저장된 개체나 데이터가 지원 범위와 다릅니다.') from error

def failure_details(path):
    """No paths, label values, or script bodies in diagnostics."""
    import hashlib
    import re
    try:
        with path.open('rb') as f:
            data = f.read(MAX_FILE+1)
    except OSError:
        return "RC2.1 · 파일 읽기 실패 · 로컬 복사본과 접근 권한을 확인하세요."
    if len(data)>MAX_FILE:
        return "RC2.1 · 16 MiB 읽기 한도 초과"
    line = f"RC2.1 · {len(data):,} bytes · {hashlib.sha256(data).hexdigest()[:10]}"
    head,sep,_ = data[:8192].partition(b'\x1a')
    if not data.startswith(b'\r\nBar Tender Format File\r\n'):
        return line+"\n표준 BTW 시작 서명을 찾지 못했습니다."
    match = re.search(rb'CompatibleVersion=([A-Za-z0-9. _-]{1,40}); ArchiveVersion=([0-9]{1,9})',head)
    if not sep or not match:
        return line+"\n저장 버전 정보를 읽을 수 없습니다."
    version,archive = (x.decode('ascii') for x in match.groups())
    line += f"\n호환 저장 형식 {version} · 내부 번호 {archive}"
    if archive not in ('88734','88634','113002'):
        return line+"\n직접 편집을 지원하지 않는 저장 형식입니다."
    if archive=='88734':
        try:
            _,body = _unpack(data)
        except (ValueError,IndexError,struct.error,zlib.error):
            return line+"\n2016 문서의 머리글·그림 또는 압축 형식이 지원 구조와 다릅니다."
        known = {b'TextData':'문자',b'LineData':'선',b'PictureData':'그림',
                 b'BoxData':'상자',b'RichTextData':'서식 문자',b'ScriptDs':'스크립트'}
        types = [v for k,v in known.items() if _definition(k) in body]
        if re.search(rb'\xff\xff\x01\x00..Bc[A-Za-z0-9_]+Data',body,re.S):
            types.append('바코드')
        if types:
            line += "\n감지된 구조 · " + ", ".join(types)
    return line+"\n개체·배치 또는 저장값을 모두 복원할 수 없어 직접 편집을 중단했습니다."


def reference_available(path):
    """Offer only explicit, nonprinting access after validating archive and PNGs."""
    try:
        if path.suffix.lower() != '.btw':
            return False
        with path.open('rb') as f:
            raw=f.read(MAX_FILE+1)
        _check(len(raw)<=MAX_FILE)
        header=raw[:8192].split(b'\x1a',1)[0]
        if b'ArchiveVersion=88734' in header:
            _,body=_unpack(raw)
        elif b'ArchiveVersion=113002' in header:
            _,body=_unpack(raw,archive=113002,version=b'2022 R1')
        else:
            return False
        _check(body.count(_tag('BackgroundPicturePage'))==1)
        im = read_preview_stream(io.BytesIO(raw))
        lo,hi = im.convert('L').getextrema()
        return min(im.size)>=24 and lo<200 and hi-lo>30
    except (OSError,ValueError,IndexError,zlib.error,struct.error,Image.DecompressionBombError):
        return False
