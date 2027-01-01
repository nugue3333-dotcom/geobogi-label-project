"""Offline script selection. Never pass an arbitrary UI value to Tesseract."""
from contextlib import contextmanager
from contextvars import ContextVar
from io import BytesIO
import os
import re
import subprocess
from .ocr_languages import NAMES

AUTO = "자동 (혼합)"
DEFAULT = "kor+eng"
AUTO_ACTIVE = ContextVar("auto_ocr", default=False)
_BUDGET = ContextVar("region_probes", default=0)
LANGUAGES = {
    "한국어": DEFAULT, "영어": "eng", "러시아어": "rus", "러시아어 + 영어": "eng+rus",
    "일본어": "jpn", "중국어 (간체)": "chi_sim", "중국어 (번체)": "chi_tra",
}
LANGUAGES.update({f"{name} · {code}": code for code, name in sorted(NAMES.items(), key=lambda p:p[1])
                  if code not in LANGUAGES.values()})
SCRIPTS = {code[7:]: code for code in NAMES if code.startswith("script/")}
SCRIPTS.update(Hangul=DEFAULT, Korean=DEFAULT, Japanese="jpn", Hiragana="jpn", Katakana="jpn",
               Han="chi_sim", Cyrillic="eng+rus", Thai="tha", Hebrew="heb", Greek="ell",
               Vietnamese="vie", Arabic="script/Arabic", Bengali="ben", Tamil="tam")


def available(folder):
    if folder is None:
        return dict(LANGUAGES)
    models = {p.relative_to(folder).as_posix().removesuffix(".traineddata")
              for p in folder.rglob("*.traineddata") if p.is_file() and p.stat().st_size}
    return {label: code for label, code in LANGUAGES.items()
            if set(code.split("+")) <= models}


def detect(image, base_dir):
    from . import label_designer_app as host
    engine = host._resolve_tesseract_executable(base_dir)
    if not engine:
        return None
    folder = host._tesseract_data_dir(engine, base_dir)
    if not folder or not (folder / "osd.traineddata").is_file():
        return None
    sample = image.copy()
    sample.thumbnail((1700, 1700))
    stream = BytesIO()
    sample.convert("L").save(stream, format="PNG")
    try:
        result = subprocess.run(
            [str(engine.resolve()), "stdin", "stdout", "--tessdata-dir", ".", "-l", "osd",
             "--psm", "0", "-c", "min_characters_to_try=12"],
            input=stream.getvalue(), capture_output=True, timeout=4, cwd=folder,
            env={**os.environ, "TESSDATA_PREFIX": "."},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = result.stdout.decode("utf8", "replace")
    match = re.search(r"Script: (\w+)\s+Script confidence: ([0-9]+(?:\.[0-9]+)?)", out)
    if result.returncode or not match or float(match[2]) < 1.5:
        return None
    code = SCRIPTS.get(match[1])
    if code and all((folder / (name+".traineddata")).is_file() for name in code.split("+")):
        return code
    return None


def select_region(image, base_dir, fallback_language):
    if not AUTO_ACTIVE.get() or not _BUDGET.get() or image.width < 55 or image.height < 9:
        return fallback_language
    _BUDGET.set(_BUDGET.get()-1)
    selected = detect(image, base_dir)
    # Do not discard Korean or Russian on the strength of a short Latin run.
    if selected == "script/Latin" and fallback_language in (DEFAULT, "eng+rus"):
        return fallback_language
    return selected or fallback_language


@contextmanager
def session(image, base_dir, language):
    from . import label_designer_app as host
    auto = language == "auto"
    actual = (detect(image, base_dir) or DEFAULT) if auto else language
    if actual not in LANGUAGES.values():
        raise ValueError("지원하지 않는 인식 언어입니다.")
    if auto:
        from .ocr_line import choose_language
        actual = choose_language(image, base_dir, actual)
    token = host._OCR_LANGUAGE.set(actual)
    active = AUTO_ACTIVE.set(auto)
    probes = _BUDGET.set(12)
    try:
        yield actual
    finally:
        _BUDGET.reset(probes)
        AUTO_ACTIVE.reset(active)
        host._OCR_LANGUAGE.reset(token)


def line_read(image, base_dir, language):
    from . import label_designer_app as host
    if language not in LANGUAGES.values():
        raise ValueError("인식 언어를 확인하세요.")
    token = host._OCR_LANGUAGE.set(language)
    try:
        return host._ocr_text_from_box(image, base_dir=base_dir, psm="7")
    finally:
        host._OCR_LANGUAGE.reset(token)


from functools import lru_cache
from unicodedata import category


@lru_cache(maxsize=48)
def coverage(path, index):
    from fontTools.ttLib import TTFont, TTLibError
    try:
        with TTFont(path, fontNumber=index, lazy=True) as face:
            return frozenset(face.getBestCmap() or {})
    except (OSError, TTLibError, ValueError, KeyError):
        return frozenset()


def required_chars(item):
    if item.get("review_source") not in ("ocr_estimate", "ocr_fallback"):
        return set()
    return {ord(c) for c in str(item.get("text", "")) if not c.isspace() and category(c) != "Cf"}


def pick_font(item, registry):
    required = required_chars(item)
    if not required or max(required) < 128:
        return
    choice = registry.get(item.get("font_name"))
    if choice and required <= coverage(choice.path, choice.index):
        return
    for name, face in registry.items():
        if face.path.parent.name == "multilingual" and required <= coverage(face.path, face.index):
            item["font_name"] = name
            return


def verify_fonts(items, registry, resolve):
    from PIL import features
    for item in items:
        if not item.get("printable", True):
            continue
        required = required_chars(item)
        if not required or max(required) < 128:
            continue
        face = registry().get(resolve(str(item.get("font_name", ""))))
        if not face or not required <= coverage(face.path, face.index):
            raise ValueError("인식 문자에 맞는 글꼴을 선택하세요. 글자가 누락될 수 있어 인쇄를 중단했습니다.")
        if any(0x590 <= cp <= 0x109F or 0x1780 <= cp <= 0x17FF for cp in required):
            if not features.check_feature("raqm"):
                raise ValueError("문자 방향·결합 처리를 지원하지 않는 환경입니다. 인쇄를 중단했습니다.")
