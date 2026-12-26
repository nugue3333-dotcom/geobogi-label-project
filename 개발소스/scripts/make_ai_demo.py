"""Build a deterministic, non-customer test fixture with seven independent codes.

No model call. A mock claim deliberately calls the final Code 128 EAN-13.
The overlap variant moves three mock text candidates over the final symbol.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont
import numpy as np
import zxingcpp as zx

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from barcode_label_automation.ai_import import analyze

S = 16
LABEL = {"width_mm": 100, "height_mm": 100}
ROWS = [
    ("MODEL", "model", "R4-100"),
    ("PART NO.", "part_number", "P-0072"),
    ("LOT", "lot", "00013298"),
    ("DATE", "date", "20261226"),
    ("PRODUCT", "product", "CL-0105"),
    ("CARTON", "other", "CTN-032"),
    ("SERIAL NO.", "serial", "4006381333931"),
]


def sample():
    sheet = Image.new("RGB", (100*S, 100*S), "white")
    draw = ImageDraw.Draw(sheet)
    draw.rectangle((S,S,99*S,99*S),outline="black",width=3)
    fields = [dict(type="box", text="", x=1, y=1, width=98, height=98, stroke_width=.2, confidence=.98)]
    def caption(value,x,y,w,h,role="other",part="note",group="",points=9,center=False):
        font = ImageFont.load_default(size=round(points*25.4*S/72))
        l,t,r,b = draw.textbbox((0,0),value,font=font)
        left = x*S - l + ((w*S-r+l)/2 if center else 0)
        draw.text((round(left),round((y+h/2)*S-(b+t)/2)),value,font=font,fill="black")
        fields.append(dict(type="text",text=value,x=x,y=y,width=w,height=h,role=role,part=part,
                           group_id=group,font_size=points,align="center" if center else "left",confidence=.99))
    caption("CHAEUM LAB   /   R4   /   TEST ONLY", 4, 2, 92, 5, points=12)
    for i,(label,role,value) in enumerate(ROWS):
        g="field"+str(i)
        y=9+12*i
        caption(label,4,y+1,25,5,role,"title",g,10)
        code=zx.create_barcode(value,zx.BarcodeFormat.Code128)
        line=np.asarray(zx.write_barcode_to_image(code,scale=1,add_quiet_zones=False))[0]
        bars=np.tile(np.repeat(line,int(60*S/len(line))), (7*S,1))
        sheet.paste(Image.fromarray(bars), (32*S,y*S))
        width=bars.shape[1]/S
        fields.append(dict(type="barcode",text=value,role=role,part="symbol",group_id=g,
                           barcode_type="ean13" if i==6 else "code128",x=32,y=y,width=width,height=7,
                           human_readable=False,confidence=.98))
        caption(value,32,y+7.5,width,3,role,"hri",g,8,True)
    for name,x,w in (("CE",33,8),("N.W./G.W.",46,17),("(RoHS)",68,13)):
        caption(name,x,93,w,3,role="weight" if x==46 else "compliance",points=8)
    return sheet, {"elements":fields}


def create(destination):
    sheet,raw=sample()
    destination=Path(destination)
    img=Path("assets/images/r4_demo.png")
    clean,problem=Path("R4_sample.cllabel"),Path("R4_overlap.cllabel")
    if any((destination/p).exists() for p in (img,clean,problem)):
        raise FileExistsError("같은 이름의 데모가 있습니다. 새 폴더를 지정하세요.")
    (destination/img).parent.mkdir(parents=True,exist_ok=True)
    sheet.save(destination/img)
    for filename in (clean,problem):
        if filename==problem:
            for e in raw["elements"][-3:]:
                e["y"]=85
        candidate=analyze(sheet,LABEL,mock_response=raw)
        codes=[e for e in candidate.elements if e["type"]=="barcode"]
        if len(codes)!=7 or [e["ai_code_status"] for e in codes]!=["matched"]*6+["corrected"]:
            raise RuntimeError("합성 코드 대조 실패")
        for e in candidate.elements:
            if e.get("review_source"):
                e["review_image_path"]=img.as_posix()
        doc={"version":1, "label":LABEL,"elements":candidate.elements}
        with (destination/filename).open("x",encoding="utf-8") as stream:
            json.dump(doc,stream,ensure_ascii=False,indent=2)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination",type=Path)
    create(cli.parse_args().destination)
    print("합성 샘플 생성 완료 · 7개 코드, 모의 응답, 실제 출력 없음")
