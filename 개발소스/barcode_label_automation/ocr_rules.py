"""Optional per-import table constraints. Never change recognized strings."""
import re
from contextvars import ContextVar

ACTIVE_RULE = ContextVar("ocr_table_rule", default=None)


def parse(raw):
    if not raw.strip():return None
    fields=raw.strip().split('/',2)
    if len(fields)<2 or not all(re.fullmatch('[0-9]{1,3}',s) for s in fields[:2]):
        raise ValueError('열/글자 수/시작 문자 순서로 입력하세요. 예: 2/10/0')
    col,size=map(int,fields[:2])
    prefix=fields[2] if len(fields)==3 else ''
    if not (1<=col<=20 and 1<=size<=128 and len(prefix)<=size):
        raise ValueError('열은 1~20, 글자 수는 1~128, 시작 문자는 지정 길이 이내로 입력하세요.')
    return col,size,prefix

def mismatches(rule,name,value):
    if not rule:return False
    col,size,prefix=rule
    return name.endswith('c'+str(col)) and (len(value)!=size or not value.startswith(prefix))
