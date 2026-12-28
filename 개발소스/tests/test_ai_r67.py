"""Staged table workflow, using a synthetic grid with a merged last row."""
from pathlib import Path
import subprocess
import sys

SOURCE = Path(__file__).resolve().parents[1]


def test_table_import(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE/"scripts"))
    from build_operator import stage_operator
    from stage_customer import stage
    stage(SOURCE,tmp_path/"free")
    assert not (tmp_path/"free/barcode_label_automation/operator_table.py").exists()
    out=tmp_path/"operator"
    stage_operator(SOURCE,out)
    script="""
import os, sys, json
from types import SimpleNamespace
from io import BytesIO
sys.path.insert(0,os.getcwd())
from PIL import Image, ImageDraw
from barcode_label_automation import ai_import, ai_gemini as api, operator_table as table, operator_key
from barcode_label_automation import label_designer_app as host
from barcode_label_automation.ai_layout import layout_issues
label=dict(width_mm=100,height_mm=100)
im=Image.new('RGB',(600,340),'white')
d=ImageDraw.Draw(im)
d.line((9,14,590,14),fill='red',width=2)
for y in range(60,311,50):
    d.line((50,y,550,y),fill='black',width=2)
for x in range(50,551,100):
    d.line((x,60,x,260 if x in (350,450) else 310),fill='black',width=2)
for i in range(5):
    for j in range(3 if i==4 else 5):
        if (i,j)!=(2,1):
            d.text((60+100*j,70+i*50),'0012',fill='black')
d.text((60,85),'002',fill='black')
notes=[]
page=table.prepare(im,100,100,notes)
assert page.size==(600,600)
grid=table.detect(page)
assert len(grid.cells)==22 and len(grid.rules)==1
assert len(grid.ys)==6 and len(grid.xs)==6
thick=table.detect(page.resize((1200,1200),Image.Resampling.NEAREST))
assert [c.name for c in thick.cells]==[c.name for c in grid.cells]
assert grid.cells[-1].box[2]-grid.cells[-1].box[0]>290
assert table.detect(Image.new('RGB',(600,600),'white')) is None
assert not table.parse({'cells':[{'id':'r1c1','text':'a'},{'id':'r1c1','text':'b'}]},grid)
assert not table.parse({'cells':[{'id':'r3c2','text':'invented'}]},grid)
assert not table.clean('{{field}}')
key=operator_key.Session('test-only')
calls=[]
class Reply(BytesIO):
    status=200
def answer(req,timeout):
    calls.append(req.get_method())
    body=json.loads(req.data)
    assert body['generationConfig']['responseSchema']['required']==['cells']
    assert 'r5c3' in body['contents'][0]['parts'][0]['text']
    assert 'r5c4' not in body['contents'][0]['parts'][0]['text']
    if len(calls)==3:
        raise TimeoutError()
    data={'elements':[{'type':'box'}]} if len(calls)==2 else {'cells':[{'id':'r1c2','text':'0007'}]}
    return Reply(json.dumps(dict(candidates=[dict(finishReason='STOP',
        content=dict(parts=[dict(text=json.dumps(data))]))])).encode())
api.request.build_opener=lambda *_:SimpleNamespace(open=answer)
table.read_cell=lambda im,c,base:'line one\\nline two' if c.name=='r1c1' else '0012'
def run(yes,session=key):
    return ai_import.analyze(page,label,allow_cloud=yes,connection=session)
assert run(False).source=='로컬 OCR' and not calls
assert run(True,None).source=='로컬 OCR' and not calls
draft=run(True)
assert draft.source=='Gemini + 로컬 OCR'
all_items=[host._normalize_element(e) for e in draft.elements]
assert not layout_issues(all_items)
words=[e for e in all_items if e.get('review_source')]
assert len(words)==22 and all(e['review_confirmed'] is False for e in words)
assert words[0]['type']=='multiline_text' and words[1]['text']=='0007'
assert run(True).source=='로컬 OCR'
assert run(True).source=='로컬 OCR' and calls==['POST']*3
table.read_cell=lambda *_:''
try:
    run(True)
except ValueError as exc:
    assert '적용을 중단' in str(exc)
else:
    raise AssertionError('Incomplete draft accepted')
assert calls==['POST']*4
"""
    subprocess.run([sys.executable,"-B","-X","utf8","-c",script],cwd=out,check=True,timeout=90)
