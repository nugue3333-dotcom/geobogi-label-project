"""Value-review policy for imported drafts. Never approves a collision."""
from __future__ import annotations

from hashlib import sha256
import json
import re

from .ai_gemini import ROLES, PARTS

CODES = ("barcode", "qr")
FLAGS = ("ai_stripe_text", "ai_separated", "ai_clipped", "ai_low_confidence", "ai_hri_conflict", "ai_possible_duplicate")
LOCAL_READS = ("matched", "local_only", "corrected", "manual")
STATUS = {
    "manual": "수동 위치 연결", "matched": "원본 일치", "corrected": "해독값 우선", "local_only": "로컬 판독",
    "unread": "미해독", "ambiguous": "연결 불명", "unsupported": "지원 불가",
}


def value_stamp(e):
    """Expire confirmation after a change to content, symbology or data binding."""
    values = [str(e.get(k, "")) for k in ("type", "text", "field", "prefix", "suffix", "barcode_type")]
    values += [e.get(k) or None for k in ("gs1_elements", "serialization", "udi_data", "barcode_recognition")]
    if e.get("ai_hri_ref"):
        values += [e.get("id"), e.get("group_id"), e["ai_hri_ref"]]
    return sha256(json.dumps(values, sort_keys=True, allow_nan=False).encode()).hexdigest()


def confirmed(e):
    if e.get("review_confirmed") is not True:
        return False
    return not e.get("ai_import") or e.get("ai_value_stamp") == value_stamp(e)


def keep_metadata(src, dst):
    """Explicit whitelist. Called from the .cllabel normalizer, after host defaults."""
    if src.get("ai_restored") is True and dst.get("type") in ("image", "line"):
        dst["ai_restored"] = True
    saved = src.get("layout_review")
    if isinstance(saved, dict):
        pairs = {k: v for k, v in saved.items() if isinstance(k, str) and isinstance(v, str)
                 and re.fullmatch("[a-f0-9]{64}", v)}
        if pairs:
            dst["layout_review"] = pairs
    if src.get("ai_import") is not True:
        return
    dst["ai_import"] = True
    dst["review_source"] = src.get("review_source") or "ocr_estimate"
    for key, choices, default in (("role", ROLES, "other"), ("part", PARTS, "note")):
        name = str(src.get(key))
        dst[key] = name if name in choices else default
    if dst["part"] == "hri" and dst.get("type") == "text":
        from .ai_hri import reference
        ref = reference(src.get("ai_hri_ref"))
        if ref:
            dst["ai_hri_ref"] = ref
    for key in FLAGS:
        if src.get(key) is True:
            dst[key] = True
    for key in ("ai_original_stamp", "ai_value_stamp"):
        if isinstance(src.get(key), str) and re.fullmatch("[a-f0-9]{64}", src[key]):
            dst[key] = src[key]
    if src.get("type") in CODES:
        status = str(src.get("ai_code_status"))
        dst["ai_code_status"] = status if status in STATUS else "unread"
        claim = src.get("ai_claim")
        if isinstance(claim, dict):
            dst["ai_claim"] = {k: str(claim.get(k, ""))[:4096] for k in ("text", "barcode_type")}
    dst["review_confirmed"] = confirmed(dst)


def _check_symbol(e):
    if e.get("type") not in CODES:
        return
    if (e.get("ai_code_status") not in LOCAL_READS or e.get("review_source") != "code_read"
            or not (e.get("barcode_recognition") or {}).get("raw_hex")):
        raise ValueError("바코드를 확정할 수 없습니다. 원본을 다시 인식하거나 해당 후보를 삭제하고 스캔한 값과 종류로 다시 만드세요.")
    if value_stamp(e) != e.get("ai_original_stamp"):
        raise ValueError("바코드 종류 또는 값이 원본 판독과 다릅니다. 원본을 다시 인식하거나 검증한 새 개체로 교체하세요.")


def check_confirmation(e, value, *, individual):
    if not e.get("ai_import"):
        return
    if "{{" in value or "}}" in value:
        raise ValueError("사진에서 인식한 문자는 DB 연결식으로 확인할 수 없습니다.")
    _check_symbol(e)
    if e["type"] in CODES and value != e["text"]:
        raise ValueError("판독된 코드는 여기서 바꿀 수 없습니다. 원본을 확인하세요.")
    if e.get("part") == "hri" and value != e.get("text") and not individual:
        raise ValueError("바코드 표기를 수정한 행은 개별 확인하세요.")
    careful = (e.get("ai_code_status") in ("corrected", "local_only", "manual")
               or any(e.get(f) for f in FLAGS))
    if careful and not individual and (not confirmed(e) or value != e["text"]):
        raise ValueError("개별 확인이 필요한 항목이 있습니다. 원본과 대조한 뒤 ‘선택 값 수정·확인’을 먼저 누르세요.")


def validate_value(e):
    if not e.get("ai_import"):
        return
    _check_symbol(e)
    if not confirmed(e):
        raise ValueError("도안 인식 값이 미확인 또는 변경 상태입니다. ‘인식 값 전체 확인’에서 원본과 대조하세요.")


def describe(e, candidates=()):
    if not e.get("ai_import"):
        return ""
    notes = [f'{ROLES.get(e.get("role"), "일반")} · {PARTS.get(e.get("part"), "본문")}']
    if e.get("group_id"):
        notes.append("같은 그룹 " + str(e["group_id"])[:6])
    if e.get("type") in CODES:
        notes.append(f'{STATUS.get(e.get("ai_code_status"), "미확인")} · {e.get("barcode_type", "unknown")}')
        claim = e.get("ai_claim")
        if claim:
            # Only visible within the operator's review dialog, never in a log.
            notes.append(f'AI 추정 {claim.get("barcode_type", "")} / {str(claim.get("text", ""))[:60]}')
    if e.get("ai_stripe_text"):
        notes.append("줄무늬가 있는 문자 후보 · 원본에서 코드 누락 여부 확인")
    if e.get("ai_separated"):
        notes.append("반복 코드 분리 판독 · 행과 위치 확인")
    if e.get("part") == "hri" and e.get("group_id"):
        group = [c for c in candidates if c.get("group_id") == e["group_id"] and c.get("type") in CODES]
        linked = [c for c in group if len(group) == 1 and c.get("ai_code_status") in LOCAL_READS
                  and c.get("review_source") == "code_read"
                  and c.get("ai_original_stamp") == value_stamp(c)]
        if len(linked) == 1:
            code = linked[0]
            value = str(code["text"])
            notes.append(f'같은 그룹 {code["barcode_type"]} 판독값  {value[:64]}' +
                         ("…" if len(value) > 64 else ""))
    if e.get("ai_hri_conflict"):
        notes.append("최초 인식 표기와 해독값이 다름")
    if (e.get("ai_separated") or e.get("part") == "hri") and "x" in e and "y" in e:
        notes.append(f'위치  X {float(e["x"]):g}  Y {float(e["y"]):g} mm')
    if e.get("ai_possible_duplicate"):
        notes.append("중복 후보 · 공백과 겹침 확인")
    if e.get("ai_low_confidence"):
        notes.append("낮은 신뢰도")
    if e.get("ai_clipped"):
        notes.append("크기 보정")
    return " · ".join(notes)


def source_label(e, default):
    if not e.get("ai_import"):
        return default
    if e.get("type") in CODES:
        return STATUS.get(e.get("ai_code_status"), "미확인")
    if e.get("ai_hri_conflict"):
        return "최초 불일치" if confirmed(e) else "표기 불일치"
    return ROLES.get(e.get("role"), "일반")


def state_label(e):
    if confirmed(e):
        return "확인"
    if e.get("ai_import"):
        if e["type"] in CODES and e.get("ai_code_status") not in LOCAL_READS:
            return "재인식"
        if (e.get("ai_code_status") in ("corrected", "local_only", "manual")
                or any(e.get(f) for f in FLAGS)):
            return "개별 확인"
    return "미확인"
