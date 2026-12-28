"""Synthetic local regression. Run with app on PYTHONPATH, bundled OCR data and a Tesseract executable."""
from pathlib import Path
import random,string,sys,re,time
from collections import Counter
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from barcode_label_automation import ai_review, ocr_table as table, table_retry, label_designer_app as host
base = Path(sys.argv[1]).resolve()
alphabet=string.ascii_uppercase+string.digits
def render(n,size,spread):
    rand=random.Random(69010+n)
    font=ImageFont.truetype('LiberationSans-Regular.ttf',size)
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

def fixed(im,c,j):
    # Schema supplied in advance. Fixed fields do not use the actual strings.
    hints=['MX-AB12/345','ABC123','123','가나다']
    if j!=1:return table_retry.retry(im,c,hints[j],base)
    import numpy as np
    from PIL import ImageOps
    gray=im.crop(c.box).convert('L')
    ys,xs=np.where(np.asarray(gray)<165)
    if not len(xs):return ''
    p=gray.crop((int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)))
    p=ImageOps.expand(p.resize((2*p.width,2*p.height),Image.Resampling.LANCZOS),14,255)
    t=host._OCR_LANGUAGE.set('eng')
    try:
        res=host._run_tesseract_stdout(p,base_dir=base,args=['--psm','7','-c','tessedit_char_whitelist='+alphabet+'-'],timeout_seconds=6,prepared_input=True)
    finally:host._OCR_LANGUAGE.reset(t)
    return table.clean(res[0]) if res else ''
def test():
    total=Counter()
    cols=[Counter() for _ in range(4)]
    for n,(size,spread) in enumerate(((20,0),(16,0),(15,0.8))):
        im,truth=render(n,size,spread)
        g=table.detect(im)
        cells={c.name:c for c in g.cells} if g else {}
        sheet=Counter()
        for k,(j,answer) in truth.items():
            a=b=f=''
            if k in cells:
                c=cells[k]
                a=table.read_cell(im,c,base)
                b=table_retry.retry(im,c,a,base)
                f=fixed(im,c,j)
            suspect=ai_review.ambiguous_id(a) or ai_review.ambiguous_id(b)
            stat=Counter(added=int(suspect and a==b and a!=answer), review=int(suspect and a==b),n=1,det=int(k in cells),a=int(a==answer),b=int(b==answer),oracle=int(answer in (a,b)),schema=int(f==answer),
                         any3=int(answer in (a,b,f)),newbad=int(a==answer and b!=answer),
                         found=int(a!=answer and b==answer),blind=int(a==b and a!=answer),empty=int(not (a or b)))
            total.update(stat)
            cols[j].update(stat)
            sheet.update(stat)
        print(size,spread,dict(sheet),flush=True)
    for j,col in enumerate(cols): print(j,dict(col))
    print('total',dict(total))
if __name__=='__main__':test()
