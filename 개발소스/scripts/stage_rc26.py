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
    "ChaeumLAB_RC2.5_1_App.zip": "6c7232d01ff68196aa885a8bbf6bf65df078e147a110d7c94f2329dac30e2b78",
    "ChaeumLAB_RC2.5_2_OCR.zip": "776d6308dbde57524dc3e3ab4a10bec8983054baf8ce4895a19e1e41ca248489",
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
        stage = Path(temp) / "ChaeumLAB_RC2.5"
        for exe in stage.glob("*.exe"):
            exe.unlink()
        for name in ("ChaeumLAB-RC2.5.txt", "release_manifest.json", "배포_파일목록.txt", "버전정보.txt"):
            (stage / name).unlink()
        (stage / "ChaeumLAB-RC2.6.txt").write_text("채움LAB v1.00 RC2.6 무설치 검증본\n", encoding="utf-8-sig")
        sample = stage / "checks/sample.cllabel"
        sample.write_bytes(sample.read_bytes().replace(b"RC2.2", b"RC2.6"))
        shutil.copyfile(ROOT / "scripts/rc26_portable_check.cmd", stage / "처음실행_점검.cmd")
        stage_public_files(stage)
        verify_public_files(stage)
        stage.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="Original RC2.5 App and OCR ZIP directory")
    prepare(parser.parse_args().source, ROOT.parent / "고객용_실행폴더")
