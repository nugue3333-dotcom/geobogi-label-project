"""Exercise installed Windows binaries with synthetic designs. Never use a printer."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

# Fixed, human-authored ground truth. These examples test packaging, characters,
# word spacing and leading zeros. They are not a statistical accuracy benchmark.
CASES = {
    "kor+eng": ("한글 라벨 인쇄", "상품명 한글 001234", "채움랩 바코드 2026"),
    "eng": ("PRINT LABEL 001234", "Made in Korea", "Batch 000725"),
    "rus": ("ПРИВЕТ МИР", "Номер партии 12345", "Срок годности 2026"),
    "eng+rus": ("КОСМЕТИКА BATH 2026", "Номер партии LOT 12345", "Бомбочка для ванны Catch The Rainbow"),
    "jpn": ("日本語 12345", "商品名 12345", "取扱説明書"),
    "chi_sim": ("中文标签 12345", "商品名称 2026", "生产日期"),
    "chi_tra": ("中文標籤 12345", "商品名稱 2026", "生產日期"),
}


FIELD_CASES = (
    "LOT A01B-0007", "2027-01-01", "0012345678905", "수량 24 EA", "제품명 바코드 라벨",
    "제조일자 2026.12.31", "바코드 프린터 TE210", "BATCH 0O1Il5S8B", "NET WT. 0.25 kg",
    "10 x 20 mm", "품번 AB-09-001", "CODE 128 / QR",
)


def specimen(collection: Path, language: str, expected: str) -> Image.Image:
    face = {"jpn": 0, "chi_sim": 2, "chi_tra": 3}.get(language, 1)
    font = ImageFont.truetype(str(collection), size=58, index=face)
    left, top, right, bottom = font.getbbox(expected)
    image = Image.new("RGB", (max(980, right + 130), max(210, bottom - top + 100)), "white")
    ImageDraw.Draw(image).text((64 - left, 64 - top), expected, font=font, fill="black")
    return image


def verify_analysis(path: Path, preview: Path, engine: Path, language: str, expected: str) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    if language == "auto":
        language = data["ocr_language"]
        if not language or language == "auto":
            raise AssertionError("No OCR model selected")
    if not Path(data["ocr_engine"]).samefile(engine) or data["ocr_language"] != language:
        raise AssertionError(f"Wrong OCR engine or language for {language}")
    elements = data["elements"]
    if (len(elements) != 1 or elements[0]["type"] != "text"
            or elements[0]["text"] != expected or elements[0]["review_source"] != "ocr_estimate"
            or elements[0]["review_confirmed"] is not False
            or elements[0].get("ocr_language") != language
            or len(elements[0].get("ocr_source_region", ())) != 4):
        raise AssertionError(f"Incorrect transcription or unsafe review state: {expected!r} -> {elements!r}")
    with Image.open(preview) as rendered:
        if rendered.convert("L").getextrema()[0] >= 128:
            raise AssertionError("OCR preview is empty")


def verify(target: Path, fixtures: Path) -> None:
    target = target.resolve(strict=True)
    engine = target / "tools/ocr/tesseract.exe"
    collection = target / "assets/fonts/NotoSansCJK-Regular.ttc"
    exe = target / "라벨디자이너.exe"
    environment = os.environ.copy()
    for key in ("GEBOGI_TESSERACT_EXE", "TESSERACT_EXE", "TESSDATA_PREFIX", "PYTHONPATH", "PYTHONHOME"):
        environment.pop(key, None)
    environment["OMP_THREAD_LIMIT"] = "1"
    with TemporaryDirectory(prefix="Sales QA ") as temporary:
        work = Path(temporary) / "고객 자료"
        work.mkdir()
        shutil.copyfile(target / "config.ini", work / "config.ini")

        def run(*args):
            subprocess.run([exe, "--base-dir", work, *args], check=True, timeout=90, cwd=work, env=environment)

        documents = ("test.btw", "test.lafx", "named.btw", "auto.lafx", "guide.lafx", "logo23.lafx", "text24.lafx", "logo27.lafx")
        logo = work / "logo.bmp"
        shutil.copyfile(fixtures / "logo.bmp", logo)
        original_logo = logo.read_bytes()
        for filename in documents:
            source = work / ("도안 " + filename)
            shutil.copyfile(fixtures / filename, source)
            original = hashlib.sha256(source.read_bytes()).digest()
            for flag in ("--smoke-test", "--ui-smoke-test"):
                run(flag, source)
                if (hashlib.sha256(source.read_bytes()).digest() != original
                        or logo.read_bytes() != original_logo or list(work.rglob("*.cllabel"))):
                    raise AssertionError(f"Original or companion image changed, or an extra copy was created: {filename}")
            print(f"Installed edit window + source preservation verified: {filename}", flush=True)
        passed = 0
        failures = []
        for language, examples in [*CASES.items(), ("kor+eng", FIELD_CASES)]:
            for index, expected in enumerate(examples):
                for mode in (language, "auto"):
                    stem = work / f"인식 {passed + len(failures)}-{language}-{mode}-{index}"
                    image, result = stem.with_suffix(".png"), stem.with_suffix(".json")
                    preview = stem.with_suffix(".preview.png")
                    specimen(collection, language, expected).save(image)
                    options = [] if mode == "kor+eng" else ["--ocr-language", mode]
                    run("--analyze-design", image, "--label-width-mm", "100", "--label-height-mm", "30",
                        "--analysis-json", result, "--analysis-preview", preview, *options)
                    try:
                        verify_analysis(result, preview, engine, mode, expected)
                    except AssertionError as exc:
                        failures.append(f"{language}/{mode}/{index}: {exc}")
                        print(failures[-1], flush=True)
                    else:
                        passed += 1
            print(f"Installed OCR checked: {language} ({len(examples)} per mode)", flush=True)
        if failures:
            raise AssertionError(f"Installed OCR: {passed} passed, {len(failures)} failed (see cases above)")
        print(f"INSTALLED_SALES_VERIFIED direct={len(documents)} ocr={passed}", flush=True)


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
