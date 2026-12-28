"""Synthetic local regression. Run with app on PYTHONPATH, bundled OCR data and a Tesseract executable."""
from pathlib import Path
import random,string,sys,re,time
from collections import Counter
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from barcode_label_automation import ai_review, ocr_table as table, table_retry, label_designer_app as host
base = Path(sys.argv[1]).resolve()
alphabet=string.ascii_uppercase+string.digits
def render(n,size,spread,face="LiberationSans-Regular.ttf"):
    rand=random.Random(69010+n)
    font=ImageFont.truetype(face,size)
    kor=ImageFont.truetype(str(base/'assets/fonts/NotoSansCJKkr-Regular.otf'),size)
    im=Image.new('RGB',(942,362),'white')
    d=ImageDraw.Draw(im)
    for r in range(9):d.line((10,13+r*42,930,13+r*42),fill='black',width=2)
    for j in range(5):d.line((10+230*j,13,10+230*j,349),fill='black',width=2)
    def code(chars,n):return ''.join(rand.choices(chars,k=n))
    truth={}
    for r in range(8):
        vals=['MX-'+code(alphabet,4)+'/'+code(alphabet,3),'0'+code(alphabet,9),str(rand.randint(10000,999999)),('제조일자','수량','품목번호','국내생산','보관방법','출고검사','주의사항','재고관리')[r]]
        for j,s in enumerate(vals):
            d.text((20+230*j,34+42*r),s,fill='black',font=kor if j==3 else font,anchor='lm')
            truth['r%dc%d'%(r+1,j+1)]=(j,s)
    return (im.filter(ImageFilter.GaussianBlur(spread)) if spread else im),truth

from barcode_label_automation import glyph
from unittest.mock import patch
def run(n,size,spread,font):
    im,truth=render(n,size,spread,font)
    g=table.detect(im)
    vals={}
    a0=table.read_cell
    b0=table_retry.retry
    c0=glyph.decode
    def a(*args):
        nonlocal current
        current=args[1].name
        vals[current]=[a0(*args),'','']
        return vals[current][0]
    def b(*args):
        vals[current][1]=b0(*args)
        return vals[current][1]
    def c(*args):
        vals[current][2]=c0(*args)
        return vals[current][2]
    current=None
    with patch.object(table,'read_cell',a),patch.object(table_retry,'retry',b),patch.object(glyph,'decode',c):
        items,notes=table.transcribe(g,im,dict(width_mm=100,height_mm=100),base)
    results=Counter()
    for k,(j,target) in truth.items():
        one,two,three=vals.get(k,['','',''])
        results.update(dict(n=1,A=int(one==target),AB=int(target in (one,two)),ABC=int(target in (one,two,three)),Cwrong=int(bool(three) and three!=target),serial=int(j==1 and target in (one,two,three))))
        if target not in (one,two,three):print(n,k,'miss',target,one,two,three,flush=True)
    print(n,results,flush=True)
if __name__=='__main__':
    if 'independent' in sys.argv:
        run(200,19,0,'LiberationSans-Bold.ttf')
        run(201,19,0,'LiberationMono-Regular.ttf')
    elif 'hold' in sys.argv:
        run(141,17,0,'DejaVuSans.ttf')
        run(142,17,0,'LiberationSerif-Regular.ttf')
    elif 'new' in sys.argv:
        run(102,18,0,'LiberationSans-Regular.ttf')
        run(103,18,0,'DejaVuSans.ttf')
    else:
        for n,(s,b) in enumerate([(20,0),(16,0),(15,.8)]):run(n,s,b,'LiberationSans-Regular.ttf')
