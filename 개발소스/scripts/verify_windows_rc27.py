"""Run inside a clean Windows checkout with CPython 3.12 x64 and requirements.txt."""
import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.stage_rc27 import ROOT, prepare
from scripts.next_customer_files import verify_installed_files


def main(source):
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("Windows x64 and CPython 3.12 x64 required")
    target = ROOT.parent / "고객용_실행폴더"
    os.chdir(ROOT)
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if (subprocess.check_output(["git", "status", "--porcelain"]).strip()
            or any((p / "dist").exists() or list(p.glob("*.exe")) for p in (ROOT, ROOT.parent))):
        raise SystemExit("Use a fresh checkout without local edits or existing builds")
    prepare(source, target)
    subprocess.run([sys.executable, "-m", "scripts.verify_release_tests"], check=True)
    summary = json.loads(Path("outputs/release-tests/result.json").read_text(encoding="utf-8"))
    if summary["status"] != "passed" or summary["failed"] or not summary["passed"]:
        raise SystemExit("Tests did not pass")
    result = f'Windows: {summary["passed"]} passed, {summary["skipped"]} skipped. Review skips before release.'
    subprocess.run(["pwsh", "-NonInteractive", "-NoProfile", "-File", "scripts/build_release_exes.ps1",
                    "-Version", "v1.00 RC2.7", "-BuildId", rev, "-TestResult", result,
                    "-PythonPath", sys.executable], check=True)
    verify_installed_files(target)
    subprocess.run([target / "tools/ocr/tesseract.exe", "--list-langs", "--tessdata-dir",
                    target / "tools/ocr/tessdata"], cwd=target, check=True, timeout=60)
    for mode, ext in (("--smoke-test", "btw"), ("--smoke-test", "lafx"),
                      ("--smoke-test", "cllabel"), ("--ui-smoke-test", "btw")):
        subprocess.run([target / "라벨디자이너.exe", mode, "checks/sample." + ext],
                       cwd=target, check=True, timeout=120)
    print("RC2.7 Windows build and smoke tests passed. Physical validation pending.")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
