"""Assemble the verified Next installer payload from repository-owned assets."""
from pathlib import Path
import os
import shutil
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from barcode_label_automation.release_manifest import MANIFEST_FILES, write_release_manifest
from barcode_label_automation import __version__
payload = ROOT / "installer" / "payload"
payload.mkdir(parents=True, exist_ok=True)
for entry in MANIFEST_FILES:
    if entry.path in ("labels.xlsm", "config.ini"):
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
shutil.copy2(ROOT / "한눈에_사용안내.pdf", payload / "한눈에_사용안내.pdf")
shutil.copy2(ROOT / "config.example.ini", payload / "config.ini")
shutil.copy2(ROOT / "labels.xlsx", payload / "labels.xlsx")
manual = Path("docs/Next_고객_사용설명서.pdf")
shutil.copy2(ROOT / manual, payload / manual)
write_release_manifest(payload, package_version=__version__, source_root=ROOT,
                       build_id=os.environ.get("GITHUB_SHA"),
                       test_result=os.environ.get("CHAEUM_BUILD_TEST_RESULT"))
