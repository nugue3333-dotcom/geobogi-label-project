"""Convert only supported static records. Do not follow external references."""
import json
import label_artist
import bartender_document


def convert(data):
    raw = bytes(data)
    if raw.startswith(b"\r\nBar Tender Format File"):
        result = bartender_document.parse(raw).template()
    else:
        label = label_artist.parse(raw)
        if any(i.locked or not i.printable or i.picture for i in label.items):
            raise ValueError("잠금·출력 제외·그림이 있는 도안은 PC에서 확인하세요.")
        if any(i.kind == "barcode" and i.symbol not in ("code128", "code39") for i in label.items):
            raise ValueError("확인된 Code128과 Code39만 열 수 있습니다. 원본 바코드 규격을 확인하세요.")
        result = label.editable_copy()
    return json.dumps(result, ensure_ascii=False)
