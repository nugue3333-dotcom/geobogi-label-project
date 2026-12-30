"""Versioned customer documents and corresponding source in the Next installer."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import shutil
from xml.etree import ElementTree
from zipfile import ZipFile

from barcode_label_automation import __version__
from barcode_label_automation.release_manifest import MANIFEST_FILES


ROOT = Path(__file__).resolve().parents[1]
MANUAL = Path("docs/Next_고객_사용설명서.pdf")
QUICK = Path("docs/Next_빠른시작.docx")
WORD = "채움랩_라벨출력패키지_고객용_매뉴얼.docx"
TEXT_GUIDES = ("README_먼저읽기.txt", "사용안내.txt", "설치_및_사용_메뉴얼.txt")
# Preserve old shortcuts without showing instructions for an older release.
PDF_GUIDES = (MANUAL, Path("한눈에_사용안내.pdf"),
              *(Path(e.path) for e in MANIFEST_FILES if e.path.startswith("docs/고객용_매뉴얼/")))
ZINT = Path("tools/zint")
VENDOR = ROOT / "barcode_label_automation/vendor/zint"
ARCHIVE = "zint-2.16.0-src.tar.gz"
FILES = ("COPYING", "GS1-gs1-LICENSE.txt", "LICENSE", "MINGW-COPYING.txt", "README.md",
         "ZIG-LICENSE.txt", "build_static.py", "manual.txt", "provenance.json", ARCHIVE)


def quick_start_text() -> str:
    """Use the same approved text for the legacy Word and text help entry points."""
    with ZipFile(ROOT / QUICK) as book:
        root = ElementTree.fromstring(book.read("word/document.xml"))
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    lines = ["".join(t.text or "" for t in p.iter(ns + "t")) for p in root.iter(ns + "p")]
    return "\n\n".join(lines) + "\n"


def verify_zint(directory: Path) -> str:
    metadata = json.loads((VENDOR / "provenance.json").read_text(encoding="utf-8"))
    source = directory / ZINT
    if (metadata["source_archive"] != (ZINT / ARCHIVE).as_posix()
            or sha256((source / ARCHIVE).read_bytes()).hexdigest() != metadata["source_sha256"]
            or sha256((VENDOR / "zint.exe").read_bytes()).hexdigest() != metadata["binary_sha256"]):
        raise ValueError("Zint source and binary do not match the approved hashes")
    for name in FILES:
        path = source / name
        if not path.stat().st_size or path.read_bytes() != (ROOT / ZINT / name).read_bytes():
            raise ValueError(f"Missing or changed Zint distribution file: {name}")
    return metadata["binary_sha256"]


def stage_public_files(directory: Path) -> None:
    (directory / ZINT).mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(ROOT / ZINT / name, directory / ZINT / name)
    verify_zint(directory)
    text = quick_start_text()
    install_folder = rf"%LOCALAPPDATA%\Programs\ChaeumLAB\{__version__}"
    if __version__ not in text or install_folder not in text:
        raise ValueError("The quick start guide must match the release and working folder")
    shutil.copyfile(ROOT / QUICK, directory / WORD)
    for name in TEXT_GUIDES:
        (directory / name).write_text(text, encoding="utf-8-sig")
    for guide in PDF_GUIDES:
        (directory / guide).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / MANUAL, directory / guide)


def verify_public_files(directory: Path) -> None:
    expected = (ROOT / MANUAL).read_bytes()
    for name in PDF_GUIDES:
        if (directory / name).read_bytes() != expected:
            raise ValueError(f"Outdated PDF shortcut: {name}")
    if (directory / WORD).read_bytes() != (ROOT / QUICK).read_bytes():
        raise ValueError("Outdated Word guide")
    for name in TEXT_GUIDES:
        if (directory / name).read_text(encoding="utf-8-sig") != quick_start_text():
            raise ValueError(f"Outdated instructions: {name}")
    verify_zint(directory)


def verify_installed_files(directory: Path) -> None:
    from PyInstaller.archive.readers import CArchiveReader

    verify_public_files(directory)
    version = (directory / "버전정보.txt").read_text(encoding="utf-8-sig")
    if f"버전: {__version__}" not in version.splitlines() or "프린터 설정" not in version:
        raise ValueError("Installed version or printer instructions are stale")
    if "Apache License" not in (directory / "tools/ocr/doc/LICENSE").read_text(encoding="utf-8"):
        raise ValueError("Missing Tesseract license")
    binary = json.loads((VENDOR / "provenance.json").read_text(encoding="utf-8"))["binary_sha256"]
    archive = CArchiveReader(str(directory / "라벨디자이너.exe"))
    members = [m for m in archive.toc if PureWindowsPath(m).name.casefold() == "zint.exe"]
    if len(members) != 1 or sha256(archive.extract(members[0])).hexdigest() != binary:
        raise ValueError("Installed barcode CLI does not match the corresponding source")
    print(f"CUSTOMER_FILES_VERIFIED {__version__} integrated guides, OCR license and Zint CLI/source", flush=True)
