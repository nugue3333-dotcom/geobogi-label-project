"""Verify font files delivered by the Windows installer and its PyInstaller applications."""
from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path, PureWindowsPath

from PyInstaller.archive.readers import CArchiveReader


FONT = "assets/fonts/NotoSansCJKkr-Regular.otf"
NOTICE = "assets/fonts/OFL.txt"
# Unmodified Noto Sans CJK, Sans2.004. Compare license text independent of Git's EOL setting.
FONT_DIGEST = "6bcb2a0703aa137e874fc2dffa85f6c21ba9a67fa329e81b8c801663af7e992a"
NOTICE_DIGEST = "6a73f9541c2de74158c0e7cf6b0a58ef774f5a780bf191f2d7ec9cc53efe2bf2"
OLD_FONT = "moneygraphy-rounded.ttf"
OLD_SIZE = 1049748
OLD_DIGEST = "24e07ffaabe939ac0e6d6da90207077a47de6ebeb1df2b8dfdb8deb8e6d1a93e"

GUI_APPS = ("라벨디자이너.exe", "라벨출력관리.exe", "프린터설정.exe")
CLI_APPS = ("라벨출력엔진.exe", "라벨작업실행기.exe", "고객환경점검.exe")


def verify_licensed_pair(font: bytes, notice: bytes, location: Path) -> None:
    if sha256(font).hexdigest() != FONT_DIGEST:
        raise ValueError(f"{location}: incorrect default font")
    if sha256(notice.replace(b"\r\n", b"\n")).hexdigest() != NOTICE_DIGEST:
        raise ValueError(f"{location}: incorrect font redistribution notice")


def verify_install(directory: Path) -> None:
    verify_licensed_pair((directory / FONT).read_bytes(), (directory / NOTICE).read_bytes(), directory)
    # Matching size before hashing also detects a renamed copy without hashing every installed DLL.
    for path in directory.rglob("*"):
        if not path.is_file():
            continue
        if path.name.casefold() == OLD_FONT or (
            path.stat().st_size == OLD_SIZE and sha256(path.read_bytes()).hexdigest() == OLD_DIGEST
        ):
            raise ValueError(f"Obsolete font in installed files: {path}")

    for app in (*GUI_APPS, *CLI_APPS):
        executable = directory / app
        archive = CArchiveReader(str(executable))
        resources = {}
        for member, (_, _, size, _, _) in archive.toc.items():
            name = PureWindowsPath(member)
            if name.name.casefold() == OLD_FONT or (
                size == OLD_SIZE and sha256(archive.extract(member)).hexdigest() == OLD_DIGEST
            ):
                raise ValueError(f"Obsolete font in {app}: {member}")
            resources[name.as_posix().casefold()] = member

        if app in GUI_APPS or FONT.casefold() in resources or NOTICE.casefold() in resources:
            verify_licensed_pair(
                archive.extract(resources[FONT.casefold()]),
                archive.extract(resources[NOTICE.casefold()]),
                executable,
            )
    print("Installed Noto font and OFL notice verified; checked font resources in six executables.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("install_dir", type=Path)
    verify_install(parser.parse_args().install_dir)
