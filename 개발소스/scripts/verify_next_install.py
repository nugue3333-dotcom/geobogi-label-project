"""Verify a disposable Windows installation and its saved data."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
MANUAL = Path("docs/Next_고객_사용설명서.pdf")


def run(app: Path, command: list[str | Path], *, timeout: int = 90) -> None:
    subprocess.run([str(arg) for arg in command], cwd=app, timeout=timeout, check=True)
    print(f"{Path(command[0]).name}: {command[1]} passed", flush=True)


def verify_help_menus(directory: Path) -> None:
    sys.path.insert(0, str(ROOT))
    from barcode_label_automation.label_designer_app import LabelDesignerApp
    from barcode_label_automation.label_manager_app import LabelManagerApp
    from barcode_label_automation.settings_app import SettingsApp

    manual = directory / MANUAL
    if manual.read_bytes() != (ROOT / MANUAL).read_bytes():
        raise RuntimeError("Installed Help PDF differs from the customer manual")

    # Observe the Windows file association handoff without starting a PDF viewer.
    applications = (
        ("라벨디자이너", lambda: LabelDesignerApp(directory, register_file_association=False)),
        ("출력 관리", lambda: LabelManagerApp(directory)),
        ("프린터 설정", lambda: SettingsApp(directory / "config.ini")),
    )
    for name, create_app in applications:
        app = create_app()
        try:
            with patch("os.startfile") as open_file:
                if isinstance(app, LabelDesignerApp):
                    menu, entry = app.suite_menu_bar._menu_entries[("도움말(H)", "고객용 매뉴얼")]
                else:
                    menu = app.suite_menus["도움말"]
                    entry = "고객용 매뉴얼"
                menu.invoke(entry)
            if open_file.call_count != 1 or Path(open_file.call_args.args[0]) != manual:
                raise RuntimeError(f"{name}: Help did not open the installed customer manual")
            print(f"{name}: Help opens the installed customer manual", flush=True)
        finally:
            app.destroy()


def default_label_handlers() -> dict[str, str | None]:
    import winreg
    result = {}
    for extension in (".btw", ".lafx"):
        try:
            result[extension] = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, extension)
        except FileNotFoundError:
            result[extension] = None
    return result


def verify_edit_commands(directory: Path, previous: dict[str, str | None]) -> None:
    import winreg
    if default_label_handlers() != previous:
        raise RuntimeError("Installation replaced the default BTW or LAFX application")
    designer = directory / "라벨디자이너.exe"
    expected = f'"{designer}" "%1"'
    for extension in previous:
        key = rf"SystemFileAssociations\{extension}\shell\ChaeumLAB.Next.RC2.7.Edit"
        title = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, key)
        command = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, key + r"\command")
        if (title != "채움랩 RC2.7으로 편집" or not designer.is_file()
                or command.casefold() != expected.casefold()):
            raise RuntimeError(f"Unsafe or broken {extension} Explorer edit verb: {command}")
        print(f"Verified {extension}: quoted edit-only Explorer command, default handler unchanged", flush=True)


def verify(setup: Path, directory: Path) -> None:
    sys.path.insert(0, str(ROOT))
    from scripts.next_customer_files import verify_installed_files

    defaults = default_label_handlers()
    directory.mkdir(parents=True, exist_ok=False)
    install = [setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={directory}"]
    run(directory, install, timeout=180)
    verify_edit_commands(directory, defaults)
    verify_installed_files(directory)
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
    fonts = directory / "assets" / "fonts"
    obsolete = fonts / "MONEYGRAPHY-ROUNDED.TTF"
    customer_font = fonts / "customer-test.ttf"
    obsolete.write_bytes(b"Obsolete installed font fixture")
    customer_font.write_bytes(b"Customer font fixture")
    (directory / MANUAL).write_bytes(b"Older installed manual fixture")
    (directory / "사용안내.txt").write_bytes(b"Older quick help")
    (directory / "tools/zint/COPYING").write_bytes(b"Outdated notice")
    run(directory, install, timeout=180)
    verify_edit_commands(directory, defaults)
    verify_installed_files(directory)
    if any(path.read_bytes() != content for path, content in protected.items()):
        raise RuntimeError("Reinstallation changed customer data")
    if obsolete.exists() or customer_font.read_bytes() != b"Customer font fixture":
        raise RuntimeError("Reinstallation did not remove only the obsolete app font")
    print("Backup, restore, and reinstall preserved the workbook, queue, database and config.", flush=True)
    verify_help_menus(directory)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--setup", type=Path, required=True)
    parser.add_argument("--install-dir", type=Path, required=True)
    args = parser.parse_args()
    verify(args.setup.resolve(), args.install_dir.resolve())

