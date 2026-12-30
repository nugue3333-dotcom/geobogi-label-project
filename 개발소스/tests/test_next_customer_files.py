from pathlib import Path

import pytest

from barcode_label_automation import __version__
from barcode_label_automation.release_manifest import NEXT_PACKAGE, format_version_info
from scripts import next_customer_files as files


def test_installer_materials_and_help_shortcuts_are_current(tmp_path: Path) -> None:
    files.stage_public_files(tmp_path)
    files.verify_public_files(tmp_path)
    for guide in files.TEXT_GUIDES:
        contents = (tmp_path / guide).read_text(encoding="utf-8-sig")
        for required in (__version__, "설치 및 사용 안내", "ChaeumLAB_100_Offline_Setup.exe",
                         ".cllabel", "Ctrl + S", "Ctrl + R", "Ctrl + P",
                         "자동으로 가져오지 않습니다", "프린터 설정",
                         rf"%LOCALAPPDATA%\Programs\ChaeumLAB\{__version__}"):
            assert required in contents
        assert "프린터설정.exe" not in contents
    assert len(files.PDF_GUIDES) >= 5
    assert files.verify_zint(tmp_path)
    assert (tmp_path / files.ZINT / "COPYING").read_bytes() == (files.VENDOR / "COPYING").read_bytes()
    assert {p.name for p in (tmp_path / files.ZINT).iterdir()} == set(files.FILES)
    info = format_version_info(package_name=NEXT_PACKAGE, generated_at="now", package_version=__version__)
    assert f"버전: {__version__}" in info.splitlines()
    assert "라벨디자이너 → 설정 → 프린터 설정" in info


@pytest.mark.parametrize("path", (files.ZINT / files.ARCHIVE, files.ZINT / "COPYING",
                                  files.ZINT / "build_static.py", files.PDF_GUIDES[-1],
                                  Path(files.WORD), Path("사용안내.txt")))
def test_installer_rejects_stale_guides_or_damaged_source(tmp_path: Path, path: Path) -> None:
    files.stage_public_files(tmp_path)
    (tmp_path / path).write_bytes(b"stale or incomplete")
    with pytest.raises(ValueError):
        files.verify_public_files(tmp_path)
