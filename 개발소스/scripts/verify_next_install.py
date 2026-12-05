"""Verify a disposable Windows installation and its saved data."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess

from openpyxl import load_workbook


def run(app: Path, command: list[str | Path], *, timeout: int = 90) -> None:
    subprocess.run([str(arg) for arg in command], cwd=app, timeout=timeout, check=True)
    print(f"{Path(command[0]).name}: {command[1]} passed", flush=True)


def verify(setup: Path, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=False)
    install = [setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={directory}"]
    run(directory, install, timeout=180)
    for name in ("라벨디자이너", "프린터설정", "라벨출력관리"):
        run(directory, [directory / (name + ".exe"), "--ui-smoke-test"])
    run(directory, [directory / "고객환경점검.exe", "--base-dir", directory, "--no-support-package",
                    "--report-path", directory.parent / "next-preflight.txt"])
    runner = directory / "라벨작업실행기.exe"
    args = ["--quiet", "--install-dir", directory]
    run(directory, [runner, "DryRun", *args])
    source = directory / "labels.xlsx"
    book = load_workbook(source)
    book.active["B2"] = "QA 라벨"
    book.save(source)
    book.close()
    config = directory / "config.ini"
    config.write_bytes(config.read_bytes() + b"\n; QA customer edit\n")
    protected = {path: path.read_bytes() for path in (config, source, directory / "barcode_db.xlsx",
                                                      directory / "print_queue.xlsx")}
    run(directory, [runner, "Backup", *args])
    backups = list((directory / "out").glob("chaeumlab_customer_backup_*.zip"))
    if len(backups) != 1:
        raise RuntimeError(f"Expected one backup ZIP, found {len(backups)}")
    backup = backups[0]
    config.write_bytes(config.read_bytes() + b"; QA edit after backing up\n")
    run(directory, [runner, "Restore", *args, "--backup-zip", backup])
    if any(path.read_bytes() != content for path, content in protected.items()):
        raise RuntimeError("Restore changed customer data")
    run(directory, install, timeout=180)
    if any(path.read_bytes() != content for path, content in protected.items()):
        raise RuntimeError("Reinstallation changed customer data")
    print("Backup, restore, and reinstall preserved the workbook, queue, database and config.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--setup", type=Path, required=True)
    parser.add_argument("--install-dir", type=Path, required=True)
    args = parser.parse_args()
    verify(args.setup.resolve(), args.install_dir.resolve())
