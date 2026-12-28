"""R7.0 local ruled-table OCR for the Windows designer."""
from __future__ import annotations

from dataclasses import dataclass
import re
from statistics import median

from PIL import Image, ImageOps



@dataclass(frozen=True)
class Cell:
    name: str
    box: tuple[int, int, int, int]
    lines: int
    centered: bool


@dataclass(frozen=True)
class Grid:
    xs: list[int]
    ys: list[int]
    cells: list[Cell]
    vertical: list[tuple[int, int, int]]
    rules: list[tuple[int, int, int]]


def runs(indices):
    if not len(indices):
        return
    start = last = int(indices[0])
    for i in indices[1:]:
        if i > last + 1:
            yield start, last + 1
            start = int(i)
        last = int(i)
    yield start, last + 1


def detect(image):
    """Require intersecting, sustained horizontal and vertical rules and multiple populated rows."""
    if min(image.size) < 80 or image.width*image.height > 16_777_216:
        return None
    try:
        import numpy as np
        import cv2
    except ImportError:
        return None
    ink = (np.asarray(image.convert("L")) < 190).astype("uint8")
    h, w = ink.shape
    hor = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, max(21,w//9)),np.uint8))
    ver = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((max(19,h//11),1),np.uint8))
    def bounds(mask):
        return {(a+b-1)//2: (a,b) for a,b in runs(np.flatnonzero(mask)) if b-a <= 10}
    x_bounds = bounds(ver.sum(axis=0) >= h*.25)
    xs = list(x_bounds)
    if not 4 <= len(xs) <= 21 or xs[-1]-xs[0]<w*.40:
        return None
    y_bounds = bounds(hor[:, xs[0]:xs[-1]].mean(axis=1) > .89)
    # An underline or company rule above the grid is not a row.
    ys = [y for y in y_bounds if all(ver[max(y-3,0):y+4,x].any() for x in (xs[0],xs[-1]))]
    if len(ys)<5 or ys[-1]-ys[0]<h*.25 or min(np.diff(xs))<10 or min(np.diff(ys))<9:
        return None
    if len(ys)>41 or (len(xs)-1)*(len(ys)-1)>160:
        raise ValueError("표가 너무 큽니다. 행을 나눠서 불러오세요.")
    cells, vertical, rules = [], [], []
    def region(name, box, outer=False):
        x,y,r,b=box
        crop=ink[y:b,x:r]
        if not outer:
            # Interpolated edges can be one pixel wider in a single row.
            x += int(crop[:,0].mean()>.8)
            r -= int(crop[:,-1].mean()>.8)
            y += int(crop[0].mean()>.8)
            b -= int(crop[-1].mean()>.8)
            box=(x,y,r,b)
            crop=ink[y:b,x:r]
        bands=list(runs(np.flatnonzero(crop.sum(axis=1)>0)))
        if not bands or crop.sum()<5:
            return
        cols=np.flatnonzero(crop.sum(axis=0))
        if outer:
            box=(max(0,x+int(cols[0])-1),y,min(w,x+int(cols[-1])+2),b)
        left, right=int(cols[0]),r-x-1-int(cols[-1])
        centered=not outer and abs(left-right) <= max(4,(r-x)*.08)
        line_count=max(1,sum(end-start>=4 for start,end in bands))
        cells.append(Cell(name,box,line_count,centered))

    separators=[]
    for row,(t,b) in enumerate(zip(ys,ys[1:])):
        walls=[x for x in xs if ver[t+2:b-2,x].mean()>.75]
        if not walls or walls[0]!=xs[0] or walls[-1]!=xs[-1]:
            return None
        separators.append(walls)
        for l,r in zip(walls,walls[1:]):
            # A wide rule can extend past a two-pixel inset and look like text.
            box=(max(l+2,x_bounds[l][1]),max(t+2,y_bounds[t][1]),
                 min(r-1,x_bounds[r][0]),min(b-1,y_bounds[b][0]))
            if box[2]-box[0]<3 or box[3]-box[1]<3:
                return None
            region(f"r{row+1}c{xs.index(l)+1}",box)
    if len(cells)<max(8,len(separators)*1.3):
        return None
    for x in xs:
        for a,b in runs([i for i,walls in enumerate(separators) if x in walls]):
            vertical.append((x,ys[a],ys[b]))
    for y0,y1 in ((0,y_bounds[ys[0]][0]),(y_bounds[ys[-1]][1],h)):
        for a,b in runs(np.flatnonzero(ink[y0:y1].sum(axis=1)>0)+y0):
            cols=np.flatnonzero(hor[a:b].sum(axis=0))
            if len(cols)>w*.4 and b-a<=6:
                rules.append((int(cols[0]),int(cols[-1]),a))
            elif b-a>=5:
                region(f"margin{a}",(0,a,w,b),True)
    if len(cells)>180:
        raise ValueError("표 밖의 내용이 많습니다. 표 영역만 선택하세요.")
    # Mixed barcode labels must retain the ordinary symbol recognition workflow.
    import zxingcpp
    if zxingcpp.read_barcodes(image.convert("L")):
        return None
    return Grid(xs,ys,cells,vertical,rules)


def clean(value):
    if not isinstance(value,str) or len(value)>1024 or "{{" in value or "}}" in value:
        return ""
    if re.search(r"[\x00-\x09\x0b\x0c\x0e-\x1f]",value):
        return ""
    return "\n".join(line.strip() for line in value.splitlines() if line.strip())


def read_cell(image, cell, base_dir):
    from . import label_designer_app as host
    gray=image.crop(cell.box).convert("L")
    if cell.name.startswith("r"):
        # Short rule ends at a merge can extend a pixel past a cell border.
        import numpy as np
        ink=np.asarray(gray)<165
        for edge in (0,-1):
            if ink.shape[0]>6 and ink[edge].sum()<=5 and not ink[edge+(-1 if edge else 1)].any():
                ink[edge]=False
        ys,xs=np.where(ink)
        if len(xs):
            gray=gray.crop((int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1))
    scale=3 if max(gray.size)<700 else 2 if max(gray.size)<1400 else 1
    crop=ImageOps.expand(gray.resize((gray.width*scale,gray.height*scale),
                         Image.Resampling.LANCZOS),border=18,fill=255)
    # Avoid a different second auto-zoom for each amount in the host OCR helper.
    crop=ImageOps.expand(crop,border=(max(0,(902-crop.width)//2),0),fill=255)
    def read():
        result=host._run_tesseract_stdout(crop,base_dir=base_dir,
                args=["--psm","6" if cell.lines>1 else "7"],timeout_seconds=5)
        return clean(result[0]) if result else ""
    text=read()
    # For Latin part lists, the combined language recognizer often turns letters into digits.
    if (host._OCR_LANGUAGE.get()=="kor+eng" and text.isascii()
            and (re.search("[A-Za-z]",text) or cell.lines>1)):
        token=host._OCR_LANGUAGE.set("eng")
        try:
            latin=read()
            if latin and len(latin.splitlines())>=len(text.splitlines()):
                return latin
        finally:
            host._OCR_LANGUAGE.reset(token)
    return text


def render(grid,image,label,values):
    sx,sy=label["width_mm"]/image.width,label["height_mm"]/image.height
    # A tall row may have four product lines but only one price line.
    line_height=median(sorted(b-a for a,b in zip(grid.ys,grid.ys[1:]))[:max(1,len(grid.ys)//2)])*sy
    out=[]
    def line(x,y,w,h,rotation):
        out.append(dict(type="line",x=x,y=y,width=w,height=h,rotation=rotation,
                        stroke_width=.16,arrange="behind",text=""))
    for x,t,b in grid.vertical:
        line(max(0,min(x*sx-.5,label["width_mm"]-1)),t*sy,1,(b-t)*sy,90)
    for l,r,y in [(grid.xs[0],grid.xs[-1],y) for y in grid.ys]+grid.rules:
        line(l*sx,max(0,min(y*sy-.5,label["height_mm"]-1)),(r-l)*sx,1,0)
    for c in grid.cells:
        text=values.get(c.name)
        if not text:
            continue
        l,t,r,b=c.box
        w,h=(r-l)*sx,(b-t)*sy
        if min(w,h)<1:
            raise ValueError("1 mm보다 작은 칸이 있습니다. 용지를 확대해 주세요.")
        pad=min(.3,(w-1)/2)
        text_height=h if c.name.startswith("margin") else min(h,max(1,line_height*len(text.splitlines())))
        y=t*sy+(h-text_height)/2
        out.append(dict(type="multiline_text" if "\n" in text else "text",text=text,
                        x=l*sx+pad,y=y,width=w-2*pad,height=text_height,align="center" if c.centered else "left",
                        font_size=6,fit_text_to_box=True,
                        review_source="ocr_estimate",review_confirmed=False,
                        ocr_source_region=[l/image.width,t/image.height,r/image.width,b/image.height]))
    return out


def ambiguous_id(value):
    return bool(re.fullmatch(r"[A-Z0-9]{8,24}", value) and re.search("[A-Z]", value)
                and re.search("[O0I1]", value) and (re.search("[0-9]", value) or value[0] in "OI"))


def try_table(source, label, base_dir, *, max_elements=120, rule=None):
    """Never truncate an imported table or lose the original source pixel coordinates."""
    from .ocr_rules import ACTIVE_RULE

    if rule is None:
        rule = ACTIVE_RULE.get()
    grid = detect(source)
    if rule and (not grid or rule[0] >= len(grid.xs)):
        raise ValueError("검사할 열을 찾을 수 없습니다. 표 경계와 열 번호를 확인하세요.")
    if not grid:
        return None
    count = len(grid.cells) + len(grid.vertical) + len(grid.ys) + len(grid.rules)
    if count > max_elements:
        raise ValueError(f"표의 개체 {count}개가 한도 {max_elements}개를 초과합니다. 행을 나눠서 인식하세요.")
    return transcribe(grid, source, label, base_dir, rule)


def transcribe(grid, image, label, base_dir, rule=None):
    from . import label_designer_app as host
    from .multilingual import AUTO_ACTIVE, select_region
    from .ocr_rules import mismatches
    from .table_retry import retry

    values, readings, caution = {}, {}, set()
    source_lang = host._OCR_LANGUAGE.get()
    for cell in grid.cells:
        name = cell.name
        lang = source_lang
        if AUTO_ACTIVE.get():
            lang = select_region(image.crop(cell.box), base_dir, source_lang)
        token = host._OCR_LANGUAGE.set(lang)
        try:
            first = read_cell(image, cell, base_dir)
            other = shape = ""
            if name.startswith("r") and lang in ("kor+eng", "eng"):
                other = retry(image, cell, first, base_dir)
                sample = first or other
                if (cell.lines == 1 and sample.isascii() and len(sample) <= 42
                        and sample.count(" ") <= 2):
                    from .glyph import decode
                    shape = decode(image.crop(cell.box))
        finally:
            host._OCR_LANGUAGE.reset(token)
        # An unread cell must be corrected or the import cancelled.
        values[name] = first or other or shape or "미판독"
        if (not first or mismatches(rule, name, first) or ambiguous_id(first)
                or (other and other != first) or (shape and shape != first)
                or len(first.splitlines()) != cell.lines or edge_only(image, cell)):
            caution.add(name)
        readings[name] = (cell, first, other, shape, lang, rule)

    out = []
    words = iter(grid.cells)
    for item in render(grid, image, label, values):
        if item["type"] == "line":
            out.append(host._normalize_element(item))
            continue
        cell = next(words)
        reading = readings[cell.name]
        lang = reading[4]
        item["ocr_language"] = lang
        if lang in host._OCR_CJK_FONTS:
            item["font_name"] = host._OCR_CJK_FONTS[lang]
        if cell.name in caution:
            item["ocr_min_confidence"] = 0
        normalized = host._normalize_element(item)
        normalized["_retry"] = reading
        out.append(normalized)
    return out


def edge_only(image, cell):
    import numpy as np
    ink = np.asarray(image.crop(cell.box).convert("L")) < 190
    return min(ink.shape)>=10 and ink.any() and not ink[1:-1,1:-1].any()
