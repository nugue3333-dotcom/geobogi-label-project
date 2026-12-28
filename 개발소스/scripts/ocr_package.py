"""Build-time model staging and read-only, offline installer acceptance."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile
import time
import urllib.request


REVISION = "87416418657359cb625c412a48b6e1d6d41c29bd"
UPSTREAM = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/" + REVISION
CATALOG = Path(__file__).resolve().parents[1] / "barcode_label_automation/ocr_models.json"
LICENSE = "LICENSE.tessdata_fast"
LICENSE_BLOB = "d645695673349e3947e8e5ae42332d0ac3164cd7"


FONT_URL = "https://raw.githubusercontent.com/notofonts/noto-fonts/ffebf8c1ee449e544955a7e813c54f9b73848eac"
FONTS = {
    "hinted/ttf/NotoSansArabic/NotoSansArabic-Regular.ttf": "ce21d4f5ac8765b51b9eedb1bb5c0069ee8115a4",
    "hinted/ttf/NotoSansHebrew/NotoSansHebrew-Regular.ttf": "5b43c56fa688b0ff9302a82cbebb1dae1201cf7f",
    "hinted/ttf/NotoSansThai/NotoSansThai-Regular.ttf": "47c3fa8d536c10c2fd170e0cfe215fbbf0815e08",
    "hinted/ttf/NotoSansLao/NotoSansLao-Regular.ttf": "02148887ba0f3dd56bc02fda0d0be0dad3de07e2",
    "hinted/ttf/NotoSansDevanagari/NotoSansDevanagari-Regular.ttf": "d9167f632b699b82eb81e0e0ad1ddb89bcdbd6c3",
    "hinted/ttf/NotoSansBengali/NotoSansBengali-Regular.ttf": "3e66c1a9ea885b999ce9736aa3b509cc51935fff",
    "hinted/ttf/NotoSansGujarati/NotoSansGujarati-Regular.ttf": "6fd1b2fee38f43a1f5587a651b238f98703f5cf2",
    "hinted/ttf/NotoSansGurmukhi/NotoSansGurmukhi-Regular.ttf": "196ae9fc62eb64ee05e981498d0f361fa7f782f5",
    "hinted/ttf/NotoSansKannada/NotoSansKannada-Regular.ttf": "c24dd3a5f3b98e3016527dfb0b088193c992ab83",
    "hinted/ttf/NotoSansKhmer/NotoSansKhmer-Regular.ttf": "964efbe8ed08c3183d28c0c8092f250f24d3fced",
    "hinted/ttf/NotoSansMalayalam/NotoSansMalayalam-Regular.ttf": "49312218c4b22396446706e76745c4027f6ae0ff",
    "hinted/ttf/NotoSansMyanmar/NotoSansMyanmar-Regular.ttf": "3d7178c35ba81b213270068d278fe70a530422ff",
    "hinted/ttf/NotoSansOriya/NotoSansOriya-Regular.ttf": "dab2fac1a343308e09dccf68b5d3cba4816376fe",
    "hinted/ttf/NotoSansSinhala/NotoSansSinhala-Regular.ttf": "c00949bda80793674c5996a9e40d44f8762bbd03",
    "hinted/ttf/NotoSansTamil/NotoSansTamil-Regular.ttf": "e64d13fe042ce2705eba95658c481552044f3476",
    "hinted/ttf/NotoSansTelugu/NotoSansTelugu-Regular.ttf": "9ee772d19118901a0ac93f3f7efe1d6b2c0b61f8",
    "hinted/ttf/NotoSansArmenian/NotoSansArmenian-Regular.ttf": "6c5d32a839ed9fe9b4e32fc008ca5066d5642933",
    "hinted/ttf/NotoSansGeorgian/NotoSansGeorgian-Regular.ttf": "5d494defad4e0c2e45052d508503e1f0e815b8f2",
    "hinted/ttf/NotoSansEthiopic/NotoSansEthiopic-Regular.ttf": "d7ed43e9f1fa0cf82a16db6866fdcac040e4338b",
    "hinted/ttf/NotoSansCherokee/NotoSansCherokee-Regular.ttf": "5a903371abc0d802a621f51ab5e8ba951519e729",
    "hinted/ttf/NotoSansCanadianAboriginal/NotoSansCanadianAboriginal-Regular.ttf": "f6dfa25aaef2ae635a49683c461820cfcfef821c",
    "hinted/ttf/NotoSansSyriac/NotoSansSyriac-Regular.ttf": "1ceaba73f1b71607145605fb32b3cea2e92b1f1a",
    "hinted/ttf/NotoSansThaana/NotoSansThaana-Regular.ttf": "6c4d6d7a7593222227685bb198ec886969e4ffa4",
    "hinted/ttf/NotoSerifTibetan/NotoSerifTibetan-Regular.ttf": "3c3e0198ee2d60c0d8eb373603e982588e64d2d7",
    "LICENSE": "c82d72e422e2d08c5ab439b6bac7c2177ea0c565"
}

def font_paths(folder):
    target = folder.resolve().parents[2] / "assets/fonts/multilingual"
    for source, digest in FONTS.items():
        yield source, target / Path(source).name, digest


def catalog() -> dict[str, str]:
    models = json.loads(CATALOG.read_text(encoding="utf-8"))
    if (len(models) != 161 or "osd.traineddata" not in models
            or sum(k.startswith("script/") for k in models) != 37
            or any(not re.fullmatch(r"(script/)?[a-zA-Z_]+\.traineddata", name)
                   or not re.fullmatch("[a-f0-9]{40}", digest)
                   for name, digest in models.items())):
        raise ValueError("Invalid OCR model catalog")
    return models


def blob_id(path: Path) -> str:
    # Match Git's object ID. Customer release manifests independently use SHA-256.
    h = sha1(f"blob {path.stat().st_size}\0".encode(), usedforsecurity=False)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def stage_one(path: Path, remote: str, digest: str, upstream=UPSTREAM) -> None:
    if path.is_file() and blob_id(path) == digest:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        tmp = None
        try:
            with NamedTemporaryFile(dir=path.parent, delete=False) as output:
                tmp = Path(output.name)
                with urllib.request.urlopen(f"{upstream}/{remote}", timeout=90) as response:
                    shutil.copyfileobj(response, output)
            if blob_id(tmp) != digest:
                raise ValueError(f"Unexpected contents: {remote}")
            tmp.replace(path)
            return
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)


def fetch(folder: Path) -> None:
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = [pool.submit(stage_one, folder / name, name, digest)
                for name, digest in catalog().items()]
        jobs.append(pool.submit(stage_one, folder / LICENSE, "LICENSE", LICENSE_BLOB))
        for source, path, digest in font_paths(folder):
            jobs.append(pool.submit(stage_one, path, source, digest, FONT_URL))
        for job in jobs:
            job.result()


def verify(folder: Path) -> None:
    expected = catalog()
    actual = {file.relative_to(folder).as_posix() for file in folder.rglob("*")
              if file.suffix.lower() == ".traineddata" and file.is_file()}
    if actual != expected.keys():
        raise ValueError(f"OCR model list mismatch: {sorted(actual ^ expected.keys())}")
    for name, digest in {**expected, LICENSE: LICENSE_BLOB}.items():
        path = folder / name
        if (path.is_symlink() or not path.resolve().is_relative_to(folder.resolve())
                or blob_id(path) != digest):
            raise ValueError(f"OCR file mismatch: {name}")


def probe(folder: Path) -> None:
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont

    engine = folder.resolve().parent / "tesseract.exe"
    font = ImageFont.truetype("arial.ttf", 34)
    sample = Image.new("L", (1100, 580), "white")
    draw = ImageDraw.Draw(sample)
    for row in range(10):
        draw.text((20, 10 + 54 * row), f"Mixed product labels for testing rotation {row}", font=font, fill=0)

    def run(image, lang, *options):
        data = BytesIO()
        image.save(data, format="PNG")
        command = [str(engine), "stdin", "stdout", "--tessdata-dir", ".", "-l", lang, *options]
        result = subprocess.run(command, cwd=folder, input=data.getvalue(), capture_output=True, timeout=25)
        if result.returncode or b"Failed loading language" in result.stderr:
            raise RuntimeError(f"Cannot load {lang}: {result.stderr[:300]!r}")
        return result.stdout

    if b"Script:" not in run(sample, "osd", "--psm", "0"):
        raise RuntimeError("OSD failed to report script")
    line = sample.crop((0, 0, 850, 57))
    for name in catalog():
        if name != "osd.traineddata":
            run(line, name.removesuffix(".traineddata"), "--oem", "1", "--psm", "7")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tessdata", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fetch", action="store_true", help="Build only. Fetch pinned models.")
    mode.add_argument("--probe", action="store_true", help="Test installed Windows engine offline.")
    args = parser.parse_args()
    if args.fetch:
        fetch(args.tessdata)
    verify(args.tessdata)
    for _, path, digest in font_paths(args.tessdata):
        if not path.is_file() or blob_id(path) != digest:
            raise ValueError(f"Font mismatch: {path.name}")
    if args.probe:
        probe(args.tessdata)
    print("Verified 161 OCR artifacts and upstream license.")
