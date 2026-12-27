"""Developer-only quality check for the hash-verified 100 mm sample. Offline by default."""
import argparse
from collections import Counter
import json
import os
import secrets
import sys

from barcode_label_automation import ai_import, ai_vision
from .relay_admin import _PilotProbe, sample, secret

ORDER = ("R4-100", "P-0072", "00013298", "20261226", "CL-0105", "CTN-032", "4006381333931")
EXPECTED = Counter(ORDER)


def score(items):
    codes = sorted((e for e in items if e["type"] in ("barcode", "qr")), key=lambda e: e["y"])
    texts = tuple(e["text"] for e in codes)
    actual = Counter(texts)
    missing = sum((EXPECTED-actual).values())
    extra = sum((actual-EXPECTED).values())
    wrong_type = sum(e.get("barcode_type") != "code128" for e in codes)
    unverified = sum(e.get("review_source") != "code_read" for e in codes)
    return dict(symbols=len(codes), matches=len(ORDER)-missing, missing=missing, extra=extra,
                duplicates=len(texts)-len(actual), wrong_type=wrong_type,
                leading_zeros=actual["00013298"] == 1, unverified=unverified,
                order_correct=texts == ORDER, codes_ok=texts == ORDER and not (wrong_type or unverified))


def evaluate(image, raw):
    if (raw.get("version") != 1 or raw["label"]["width_mm"] != 100
            or raw["label"]["height_mm"] != 100):
        raise ValueError("unexpected label")
    draft = ai_import.analyze(image, dict(width_mm=100,height_mm=100), mock_response=raw)
    claimed = Counter(e.get("text") for e in raw["elements"] if e.get("type") in ("barcode","qr"))
    return dict(raw_matches=sum((claimed & EXPECTED).values()), raw_symbols=sum(claimed.values()),
                elements=len(draft.elements), groups=len({e["group_id"] for e in draft.elements if e.get("group_id")}),
                notices=len(draft.notices), **score(draft.elements))


def main(argv=None):
    parser = argparse.ArgumentParser(description="100 mm 합성 도안의 바코드 7개를 검사합니다.", allow_abbrev=False)
    parser.add_argument("--approve-one-call", action="store_true",
                        help="전용 HTTPS 시험 서버에 합성 이미지 1장을 전송합니다. 공급자 비용이 발생할 수 있습니다.")
    args = parser.parse_args(argv)
    try:
        image = sample()
        local = score(ai_vision.reconcile(image, [], 100, 100)[0])
        if not local["codes_ok"] or not args.approve_one_call:
            result = dict(mode="offline", images_sent=0, **local)
        else:
            if os.environ.get("CL_CREDITS") != "pilot":
                raise ValueError
            relay = _PilotProbe(os.environ["CL_RELAY_ORIGIN"],
                                secret("CL_PROBE_TOKEN","시험 이용 코드  "), job=secrets.token_hex(16))
            result = dict(mode="pilot", images_sent=1, **evaluate(image,relay.run(image)))
        print(json.dumps(result, sort_keys=True))
        return 0 if result["codes_ok"] else 1
    except Exception:
        print("검사 실패 · 합성 자료, 시험 서버 설정, 이용권과 응답을 확인하세요. 자동 재전송하지 않습니다.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
