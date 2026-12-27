"""From an approved, rectified photograph to editable label candidates.

No DB connection, image path or print instruction from a model is trusted. The
label's dimensions come from the operator's active document. Each import gets
its own IDs so two pages containing e.g. 'g1' never select each other.
"""
from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from dataclasses import dataclass
import math
import re
from uuid import uuid4

from . import ai_gemini as gemini
from .ai_vision import reconcile
from . import ai_geometry as geometry
from . import ai_hri
from .ai_relay import Relay

SYMBOLS = ("qr", "barcode")
WORDS = ("text", "field", "multiline_text")


@dataclass
class Draft:
    elements: list[dict]
    source: str
    notices: list[str]
    geometry: dict | None = None


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError("좌표와 크기는 유한한 수여야 합니다.")
    return float(value)


def _one_of(value, allowed, default):
    return value if isinstance(value, str) and value in allowed else default


def _extract(item, w, h):
    typ = _one_of(item.get("type"), gemini.SUPPORTED_ELEMENT_TYPES, "")
    text = item.get("text", "")
    if not typ or not isinstance(text, str) or len(text) > 4096 or "\x00" in text:
        raise ValueError("도안 개체 또는 문자열 형식을 확인하세요.")
    if "{{" in text or "}}" in text:
        raise ValueError("사진의 문자를 DB 연결식으로 해석할 수 없습니다.")
    if typ in WORDS and not text.strip():
        raise ValueError("값이 비어 있는 문자가 있습니다.")
    if typ == "text" and "\n" in text:
        typ = "multiline_text"
    x, width, fx = gemini._clamp_axis(_number(item["x"]), _number(item["width"]), w)
    y, height, fy = gemini._clamp_axis(_number(item["y"]), _number(item["height"]), h)
    e = dict(type=typ, text=text, x=x, y=y, width=width, height=height, field="",
             font_size=min(48, max(6, round(_number(item.get("font_size", 10))))),
             font_name=_one_of(item.get("font_name"), gemini.SCHEMA_FONT_CHOICES, "Noto Sans CJK KR"),
             align=_one_of(item.get("align"), gemini.ALIGNMENTS, "left"),
             rotation=item.get("rotation") if item.get("rotation") in (0, 90, 180, 270) else 0,
             reverse=item.get("reverse") is True)
    if typ in ("line", "box"):
        e.update(text="", stroke_width=min(5, max(.1, _number(item.get("stroke_width", .3)))))
        return e
    e["role"] = _one_of(item.get("role"), gemini.ROLES, "other")
    e["part"] = "symbol" if typ in SYMBOLS else _one_of(item.get("part"), gemini.PARTS, "note")
    e["review_source"] = "ocr_estimate"
    e["review_confirmed"] = False
    if fx or fy:
        e["ai_clipped"] = True
    if _number(item.get("confidence", 0)) < .7:
        e["ai_low_confidence"] = True
    if typ in SYMBOLS:
        # Unknown remains unresolved unless a unique local reading exists.
        e["barcode_type"] = _one_of(item.get("barcode_type"), gemini.SCHEMA_BARCODE_TYPES, "unknown")
    return e


def parse_draft(raw, width_mm, height_mm, *, image_size=None, trace=None):
    if not isinstance(raw, dict) or not isinstance(raw.get("elements"), list) or not 1 <= len(raw["elements"]) <= 200:
        raise ValueError("AI 결과에 유효한 개체 목록이 없습니다.")
    unit,factors=geometry.convert(raw,width_mm,height_mm,image_size)
    if trace is not None:
        trace.clear()
        trace.update(coordinate_unit=unit,claims=[])
    groups = defaultdict(list)
    elements, notices = [], []
    for item in raw["elements"]:
        if not isinstance(item, dict):
            raise ValueError("AI 응답 형식 오류")
        measured,box,mm=geometry.scale(item,unit,factors,width_mm,height_mm)
        e = _extract(measured, width_mm, height_mm)
        if trace is not None and e["type"] in SYMBOLS:
            trace["claims"].append(dict(raw=box,mm=mm,box=geometry.coords(e),clipped=bool(e.get("ai_clipped"))))
        group = item.get("group_id")
        if "role" in e and isinstance(group, str) and re.fullmatch(r"[\w.-]{1,64}", group):
            groups[group].append(e)
        elements.append(e)
    skipped = 0
    for members in groups.values():
        roles = {e["role"] for e in members} - {"other"}
        if len(members) < 2:
            continue
        if len(roles) > 1 or sum(e["part"] == "symbol" for e in members) > 1:
            skipped += 1
            continue
        group_id = uuid4().hex
        for e in members:
            e["group_id"] = group_id
            if roles:
                e["role"] = next(iter(roles))
    if skipped:
        notices.append(f"서로 다른 항목이 섞인 그룹 {skipped}개를 분리했습니다.")
    if isinstance(raw.get("notes"), list) and raw["notes"]:
        # Do not copy untrusted notes (which may contain identifiers) into logs or files.
        notices.append("AI가 생략하거나 확정하지 못한 내용이 있습니다. 원본과 모든 항목을 대조하세요.")
    return elements, notices


def _crosscheck_hri(elements, notices):
    codes = defaultdict(list)
    for element in elements:
        if element.get("group_id") and element.get("type") in SYMBOLS:
            codes[element["group_id"]].append(element)
    conflicts = 0
    for item in elements:
        group = codes.get(item.get("group_id"), ())
        if item.get("part") != "hri" or not group:
            continue
        if len(group) != 1:
            item["ai_hri_conflict"] = True
            conflicts += 1
            continue
        code = group[0]
        if code.get("review_source") != "code_read":
            continue
        if item["text"] != code["text"]:
            item["ai_hri_conflict"] = True
            conflicts += 1
    if conflicts:
        notices.append(f"바코드 아래 표기와 해독값이 다른 곳이 {conflicts}개입니다. 원본 표기와 개별 대조하세요.")


def _mark_possible_repeats(elements, notices):
    """Preserve both readings. Flag nested word/line fragments for individual review."""
    words = [e for e in elements if e.get("type") in WORDS]
    for a, b in combinations(words, 2):
        u, v = ("".join(str(e.get("text", "")).split()).casefold() for e in (a, b))
        if not u or not v or (u not in v and v not in u):
            continue
        dx = min(a["x"]+a["width"], b["x"]+b["width"]) - max(a["x"], b["x"])
        dy = min(a["y"]+a["height"], b["y"]+b["height"]) - max(a["y"], b["y"])
        if min(dx, dy) > 0 and dx*dy >= .8*min(e["width"]*e["height"] for e in (a,b)):
            a["ai_possible_duplicate"] = b["ai_possible_duplicate"] = True
    if any(e.get("ai_possible_duplicate") for e in words):
        notices.append("같은 영역에서 겹치는 문자 후보가 있습니다. 공백과 중복을 대조한 뒤 불필요한 개체를 삭제하세요.")


def analyze(image, label, *, allow_cloud=False, local_ocr=None, mock_response=None, connection=None):
    """Process a single image. Missing permission, key, network or invalid AI -> on-device OCR."""
    w, h = _number(label["width_mm"]), _number(label["height_mm"])
    if min(w, h) < 1 or max(w, h) > 300:
        raise ValueError("도안 변환 규격은 1~300 mm입니다.")
    elements, notices, source = None, [], "로컬 OCR"
    trace={}
    def parse_response(response):
        size=gemini.sent_size(image) if isinstance(response,dict) and response.get("coordinate_unit")=="px" else None
        return parse_draft(response,w,h,image_size=size,trace=trace)
    if mock_response is not None:
        elements, notices = parse_response(mock_response)
        source = "모의 응답"
    elif allow_cloud is True:
        try:
            if connection is None:
                raw = gemini.call_gemini(image, w, h, approved=True)
            else:
                if isinstance(connection, Relay):
                    raw = connection.analyze(image, w, h, approved=True)
                else:
                    raw = gemini.call_gemini(image, w, h, approved=True, api_key=connection.key,
                                             model_id=connection.model, single_request=True)
                if (raw.get("version") != 1 or raw["label"]["width_mm"] != w
                        or raw["label"]["height_mm"] != h):
                    raise ValueError("AI 응답의 규격을 확인하세요.")
            elements, notices = parse_response(raw)
            source = "Gemini"
        except (gemini.GeminiUnavailable,geometry.CoordinateError) as exc:
            notices.append(f"{exc} 로컬 OCR로 전환했습니다.")
        except (KeyError, ValueError, OverflowError, TypeError):
            notices.append("AI 결과 형식이 맞지 않아 로컬 OCR로 전환했습니다.")
    if elements is None:
        trace.clear()
        if local_ocr is None:
            raise ValueError("로컬 인식 엔진이 연결되지 않았습니다.")
        elements = local_ocr(image, label)
        if any(e.get("type") in WORDS for e in elements):
            notices.append("로컬 인식 문자에서 띄어쓰기·줄바꿈·앞자리 0을 확인하세요.")
    # Run the independent reader even when no codes were reported by the model.
    elements, messages = reconcile(image, elements, w, h,trace=trace)
    notices.extend(messages)
    if source == "Gemini":
        local_only = sum(e.get("ai_code_status") == "local_only" for e in elements)
        unverified = sum(e.get("type") in SYMBOLS and e.get("review_source") != "code_read"
                         for e in elements)
        if local_only and unverified:
            notices.insert(0, f"코드 중복 주의 · 로컬 단독 판독 {local_only}개와 미확정 후보 {unverified}개가 있습니다. "
                              "원본의 위치와 개수를 대조한 뒤 중복 후보를 제외하세요.")
    if not elements:
        raise ValueError("도안 후보가 없습니다. 이미지 선명도와 로컬 OCR 설치를 확인하세요.")
    if source == "로컬 OCR" and any(e.get("ai_separated") for e in elements):
        notices.append("반복 코드 인식 결과에서 빠진 문자·표시·구분선이 있는지 원본과 대조하세요.")
    stripe_count = sum(bool(e.get("ai_stripe_text")) for e in elements)
    if stripe_count:
        notices.append(f"줄무늬 영역 {stripe_count}곳을 문자로 분류했습니다. 바코드 누락 여부를 개별 확인하세요.")
    _crosscheck_hri(elements, notices)
    _mark_possible_repeats(elements, notices)
    for e in elements:
        e["id"] = uuid4().hex
        if e.get("type") not in SYMBOLS + WORDS:
            continue
        e.update(ai_import=True, review_confirmed=False)
        e.setdefault("review_source", "ocr_estimate")
        if e["type"] in SYMBOLS:
            e["part"] = "symbol"
            if e.get("review_source") == "code_read":
                from .ai_review import value_stamp
                e["ai_original_stamp"] = value_stamp(e)
            elif e.get("barcode_type") == "unknown":
                # Never present an unknown code as Code 128. A non-renderable
                # placeholder is blocked by both value and output validation.
                e["text"] = e.get("text") or "미해독"
        e.setdefault("role", "other")
        e.setdefault("part", "note")
    for attr, name in (("ai_clipped", "크기 또는 경계 보정"), ("ai_low_confidence", "낮은 신뢰도")):
        count = sum(1 for e in elements if e.get(attr))
        if count:
            notices.append(f"{name} {count}건을 개별 대조하세요.")
    ai_hri.bind(image, label, elements)
    return Draft(elements, source, list(dict.fromkeys(notices)),trace)
