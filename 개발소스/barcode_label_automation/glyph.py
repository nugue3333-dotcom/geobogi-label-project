"""Local alternative for clear single-line Latin codes. Never approves a reading."""
from functools import lru_cache
import os
import string
import sys
from pathlib import Path
import cv2
import numpy as np
from PIL import Image,ImageFont,ImageDraw,ImageFilter
ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
FONT = ROOT / "assets/fonts/LiberationSans-Regular.ttf"


def _faces():
    # Windows substitutes stay on the device. Never redistribute system fonts.
    win = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for name, replacement in (
        ("LiberationSans-Regular.ttf", "arial.ttf"),
        ("DejaVuSans.ttf", "consola.ttf"),
        ("LiberationSerif-Regular.ttf", "times.ttf"),
        ("LiberationSans-Bold.ttf", "arialbd.ttf"),
    ):
        face = FONT.with_name(name)
        if face.is_file():
            yield face
        elif os.name == "nt" and (win / replacement).is_file():
            yield win / replacement


def trim(a):
    y,x=np.where(a>100)
    if not x.size:return None
    return a[y.min():y.max()+1,x.min():x.max()+1]

@lru_cache(maxsize=240)
def templates(size,blur,face):
    font=ImageFont.truetype(str(face),size)
    def draw(t):
        im=Image.new('L',(int(font.getlength(t))+size*2,size*3))
        ImageDraw.Draw(im).text((size,size*2),t,255,font=font,anchor='ls')
        if blur:im=im.filter(ImageFilter.GaussianBlur(blur))
        return np.asarray(im)
    items=[]
    for ch in string.ascii_uppercase+string.digits+'-/_+.':
        a=draw(ch)
        y,x=np.where(a>100)
        if not len(x):continue
        l,r=x.min(),x.max()+1
        items.append((ch,a[:,l:r],float(l-size),font.getlength(ch)-l+size,int(r-l)))
    width=max(x[4] for x in items)
    bank=np.zeros((len(items),size*3,width),np.float32)
    for j,(_,glyph,_,_,n) in enumerate(items):
        bank[j,:,:n]=glyph
    return draw,items,bank.reshape(len(items),-1),np.square(bank).sum(axis=(1,2)),np.array([i[4]-1 for i in items])

def _read(crop,face):
    raw=255-np.asarray(crop.convert('L'))
    if min(raw.shape)<5:return ''
    for edge in (0,-1):
        if (raw[edge]>100).sum()<=4 and not (raw[edge+(-1 if edge else 1)]>100).any():raw[edge]=0
    a=trim(raw)
    if a is None:return ''
    h,w=a.shape
    if not 8<=h<=32 or w>800 or w<2*h:return ''
    best=.10
    guess=''
    active=np.flatnonzero((a>100).sum(axis=1)>=max(2,w*.14))
    expected=1.4*(int(active[-1]-active[0])+1 if len(active) else h)
    for size in sorted(range(max(10,round(h*1.4)-8),round(h*1.4)+4),key=lambda x:abs(x-expected)):
        for blur in (0,.8):
            draw,items,bank,energy,ends=templates(size,blur,face)
            ref=trim(draw('H'))
            if ref is None or not -6<=len(ref)-h<=1:continue
            # Search all character positions on a shared baseline.
            base=int(np.where(draw('H')>100)[0].min())
            for dy in (0,-1,1):
                field=np.zeros((size*3,w),np.uint8)
                field[base+dy:base+dy+h]=a
                # A valid path starts at column zero. Discard sizes that cannot match it.
                side=field[:,:int(ends.max())+1].astype(np.float32)
                if side.size != bank.shape[1]:continue
                power=np.cumsum(np.square(side).sum(axis=0))[ends]
                mismatch=power+energy-2*(bank@side.ravel())
                if not np.any(mismatch<.285*np.sqrt(power*energy)):continue
                hits=[]
                for ch,g,l,r,n in items:
                    if n>w:continue
                    scores=cv2.matchTemplate(field,g,cv2.TM_SQDIFF_NORMED)[0]
                    for x in np.flatnonzero(scores<.26):
                        hits.append((int(x),ch,l,r,n,float(scores[x])))
                if not hits:continue
                paths={}
                for x,ch,l,r,n,cost in sorted(hits):
                    origin=x-l
                    opt=(cost,ch) if x==0 else (1e6,'')
                    for k in range(round(origin)-3,round(origin)+4):
                        if k in paths:
                            score,t=paths[k]
                            opt=min(opt,(score+cost+.04*abs(k-origin),t+ch))
                    if opt[0]>100:continue
                    k=round(origin+l+r)
                    if k not in paths or paths[k][0]>opt[0]:paths[k]=opt
                    if x+n==w and 4<=len(opt[1])<=36:
                        rendered=trim(draw(opt[1]))
                        if rendered is None or rendered.shape!=a.shape:continue
                        err=float(np.mean(((rendered.astype(float)-a)/255)**2))
                        if err<best:
                            best,guess=err,opt[1]
                            if err<.00001:return guess
    return guess if best<.014 else ''

def decode(crop):
    for face in _faces():
        try:
            text=_read(crop,face)
            if text:return text
        except OSError:
            continue
    return ''
