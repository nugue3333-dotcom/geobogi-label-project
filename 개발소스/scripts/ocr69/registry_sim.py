"""Offline simulation ONLY. Test registered ID suggestions with collisions and absent records."""
from bench69 import render,base,table,table_retry,Counter
def key(s):
    return s.translate(str.maketrans({'O':'0','I':'1'}))
def test():
    index={}
    sheets=[]
    for n,(size,blur) in enumerate(((20,0),(16,0),(15,0.8))):
        im,truth=render(40+n,size,blur)
        sheets.append((im,truth))
        for i in range(8):
            value=truth[f'r{i+1}c2'][1]
            twin='O'+value[1:]
            known=[value] if i<4 else [value,twin] if i<6 else [] if i==6 else [twin]
            for code in known:index.setdefault(key(code),set()).add(code)
    stats=[Counter() for _ in range(4)]
    for im,truth in sheets:
        g=table.detect(im)
        for i in range(8):
            category=0 if i<4 else 1 if i<6 else 2 if i==6 else 3
            stat=stats[category]
            name=f'r{i+1}c2'
            expected=truth[name][1]
            c=next(c for c in g.cells if c.name==name)
            a=table.read_cell(im,c,base)
            b=table_retry.retry(im,c,a,base)
            candidates=set().union(*(index.get(key(x),set()) for x in (a,b)))
            stat.update(dict(n=1,a=int(a==expected),ab=int(expected in (a,b)),unique_right=int(candidates=={expected}),unique_wrong=int(len(candidates)==1 and expected not in candidates),multiple=int(len(candidates)>1),none=int(not candidates)))
    for s in stats:print(dict(s))
test()
