"""Assemble the verified Next installer payload from repository-owned assets."""
from pathlib import Path
import os
import shutil
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from barcode_label_automation.release_manifest import MANIFEST_FILES, NEXT_PACKAGE, write_release_manifest
from scripts.next_customer_files import PDF_GUIDES, TEXT_GUIDES, WORD, stage_public_files
from barcode_label_automation import __version__
payload = ROOT / "installer" / "payload"
payload.mkdir(parents=True, exist_ok=True)
for entry in MANIFEST_FILES:
    if entry.path in ("labels.xlsm", "config.ini", WORD, *TEXT_GUIDES) or Path(entry.path) in PDF_GUIDES:
        continue
    target = payload / entry.path
    candidates = ((ROOT / "dist" / entry.path,) if entry.path.endswith(".exe")
                  else (ROOT / entry.path, ROOT.parent / entry.path))
    source = next((path for path in candidates if path.is_file()), None)
    if source:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    elif entry.required:
        raise FileNotFoundError(entry.path)
for folder in ("assets", "templates", "tools/ocr"):
    shutil.copytree(ROOT / folder, payload / folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("_probe", "_download"))
stage_public_files(payload)
shutil.copy2(ROOT / "config.example.ini", payload / "config.ini")
shutil.copy2(ROOT / "labels.xlsx", payload / "labels.xlsx")
(payload / "ChaeumLAB-RC2.7.txt").write_text(
    "채움랩 RC2.7 2026.12.31.7 | 시험용 " + os.environ.get("GITHUB_SHA", "local") +
    "\n라벨디자이너.exe로 실행하세요. 원본 도안은 복사한 뒤 시험하세요."
    "\nBTW 참고 그림은 인쇄되지 않습니다. 원본과 크기, 문자, 바코드, DB를 대조하세요."
    "\nOCR은 tools/ocr 전체가 필요합니다. 시험 전 기존 데이터와 대기열을 백업하세요.", encoding="utf-8-sig")
write_release_manifest(payload, package_name=NEXT_PACKAGE, package_version=__version__, source_root=ROOT,
                       build_id=os.environ.get("GITHUB_SHA"),
                       test_result=os.environ.get("CHAEUM_BUILD_TEST_RESULT"))

