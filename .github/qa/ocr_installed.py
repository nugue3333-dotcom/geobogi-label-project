from pathlib import Path
import os,subprocess,json
from PIL import Image,ImageDraw,ImageFont
root=Path(os.environ['RUNNER_TEMP'])
app=root/'Installed'
out=root/'ocr'
out.mkdir(exist_ok=True)
proc=subprocess.run([root/'setup/Setup.exe','/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',f'/DIR={app}'],timeout=180)
assert proc.returncode==0
engine=app/'tools/ocr/tesseract.exe'
samples=['Бомбочка для ванны','Способ применения: тёплой водой','Русский текст ABC',
'Номинальная масса: 180 г / Made in Korea','ABC 180 g LOT A00123',
'EAN 8801234567890 EXP 2026-12-04','ABC АВС 123','Catch The Rainbow / Состав: Sodium Bicarbonate']
results=[]
for i,expected in enumerate(samples):
    for size in (20,42):
        font=ImageFont.truetype(str(app/'assets/fonts/NotoSansCJK-Regular.ttc'),size)
        image=Image.new('RGB',(int(font.getlength(expected))+40,size*2+20),'white')
        ImageDraw.Draw(image).text((20,5),expected,font=font,fill='black')
        sample=out/f'{i}-{size}.png'
        image.save(sample)
        for lang in ('rus+eng','eng+rus','eng'):
            p=subprocess.run([engine,sample,'stdout','--tessdata-dir',engine.parent/'tessdata','-l',lang,'--psm','7'],capture_output=True,timeout=20)
            actual=p.stdout.decode('utf8').strip()
            exact=''.join(actual.split())==''.join(expected.split())
            result=dict(expected=expected,actual=actual,language=lang,size=size,exact=exact,exit=p.returncode)
            results.append(result)
            if not exact: print('OCR-DIFF',json.dumps(result,ensure_ascii=False),flush=True)
for lang in ('rus+eng','eng+rus','eng'):
    rows=[r for r in results if r['language']==lang]
    print('OCR-SCORE',lang,sum(r['exact'] for r in rows),len(rows),flush=True)
(out/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
assert all(r['exit']==0 for r in results)
