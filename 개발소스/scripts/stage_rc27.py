"""Prepare a fresh portable build in a separate checkout. Never copy a live customer folder."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

from scripts.next_customer_files import stage_public_files, verify_public_files

ROOT = Path(__file__).resolve().parents[1]
BASE = {
    "ChaeumLAB_RC2.6_1_App.zip": "00cc46c6afe26c7912826095bcc7e88cb6d5774f8a40afa7f62247245008ccbd",
    "ChaeumLAB_RC2.6_2_OCR.zip": "e0dcf47e3703d4ce8d20312eba261e00868d8927e739b7aa167575d8df8f7011",
}


def prepare(source: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError("새 빌드 경로가 필요합니다. 기존 고객 폴더는 유지하세요.")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        for name, expected in BASE.items():
            with (source / name).open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() != expected:
                    raise ValueError(f"기준 파일 불일치: {name}")
                handle.seek(0)
                with ZipFile(handle) as archive:
                    archive.extractall(temp)
        stage = Path(temp) / "ChaeumLAB_RC2.6"
        for exe in stage.glob("*.exe"):
            exe.unlink()
        for name in ("ChaeumLAB-RC2.6.txt", "release_manifest.json", "배포_파일목록.txt", "버전정보.txt"):
            (stage / name).unlink()
        (stage / "ChaeumLAB-RC2.7.txt").write_text("채움LAB v1.00 RC2.7 무설치 검증본\n", encoding="utf-8-sig")
        sample = stage / "checks/sample.cllabel"
        sample.write_bytes(sample.read_bytes().replace(b"RC2.6", b"RC2.7"))
        shutil.copyfile(ROOT / "scripts/rc27_portable_check.cmd", stage / "처음실행_점검.cmd")
        stage_public_files(stage)
        verify_public_files(stage)
        stage.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="Original RC2.6 App and OCR ZIP directory")
    prepare(parser.parse_args().source, ROOT.parent / "고객용_실행폴더")
