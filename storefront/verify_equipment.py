from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit, unquote, parse_qs
import json,re

root=Path(__file__).parent/'dist'
class Doc(HTMLParser):
    def __init__(self,path):
        super().__init__(); self.path=path; self.ids=set(); self.refs=[]; self.errors=[]; self.headings=0; self.feed(path.read_text(encoding='utf-8'))
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if 'id' in a:
            if a['id'] in self.ids:self.errors.append('duplicate id '+a['id'])
            self.ids.add(a['id'])
        if tag=='h1':self.headings+=1
        for key in ['href','src']:
            if key in a:self.refs.append(a[key])
        if tag=='img' and not a.get('alt'):self.errors.append('image missing alt')
docs={p.name:Doc(p) for p in root.glob('*.html')}
errors=[]; checked=0
products=json.loads((root/'products.json').read_text(encoding='utf-8'))
ids={p[0] for p in products}
for doc in docs.values():
    errors += [doc.path.name+': '+e for e in doc.errors]
    if doc.path.name!='product.html' and doc.headings!=1:errors.append(f'{doc.path.name}: h1 count {doc.headings}')
    for ref in doc.refs:
        p=urlsplit(ref)
        if p.scheme or p.netloc:continue
        checked+=1
        target=(doc.path.parent/unquote(p.path)).resolve() if p.path else doc.path
        if not target.is_relative_to(root.resolve()) or not target.is_file():errors.append(f'{doc.path.name}: missing {ref}');continue
        if p.fragment and (target.name not in docs or unquote(p.fragment) not in docs[target.name].ids):errors.append(f'{doc.path.name}: missing anchor {ref}')
        if p.path and target.name=='product.html' and parse_qs(p.query).get('id',[None])[0] not in ids:errors.append(f'{doc.path.name}: unknown product {ref}')
for p in products:
    if not (root/'assets'/p[4]).is_file():errors.append('missing product image: '+p[4])
index=(root/'index.html').read_text(encoding='utf-8')
for phrase in ['id="software"','엑셀 상품 DB 연결','도안 가져오기와 적용','여러 브랜드 장비 활용']:
    if phrase not in index:errors.append('missing software content '+phrase)
for p in root.glob('*.css'):
    css=p.read_text(encoding='utf-8')
    if css.count('{')!=css.count('}'):errors.append(f'{p.name}: CSS braces')
result={'status':'pass' if not errors else 'fail','pages':len(docs),'internal_links_and_assets':checked,'reference_models':len(products),'errors':errors}
print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(bool(errors))
