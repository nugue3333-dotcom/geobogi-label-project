"""Build RC1 from the checked R5.9 runtime and current sources, never the operator directory."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from customer_setup import EXE, INDEX, inventory
from stage_customer import stage, splice

SOURCE = Path(__file__).resolve().parents[1]


def launchers(target, *, operator=False):
    version = "6.6" if operator else "6.4"
    edition = "Operator" if operator else "RC1"
    title = f"R{version} {edition}"
    src = SOURCE/"developer/winbuild"
    zig = [os.environ["ZIG"]] if "ZIG" in os.environ else [sys.executable, "-m", "ziglang"]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copyfile(src/"brand.ico", work/"brand.ico")
        manifest = (src/"r5.manifest").read_text(encoding="utf-8").replace("5.9", version).replace("LabelPilot", "Designer"+edition)
        (work/"r5.manifest").write_text(manifest, encoding="utf-8")
        launcher = (src/"launcher.c").read_text(encoding="utf-8").replace("start_r5.py", "customer_setup.py").replace("R5.9", title)
        launcher = splice(launcher, '    if(!wcscmp(args,L"--check"))', "    return rc;", '''    if(!wcscmp(args,L"--self-test")) argv[argc++]=L"--self-test";
    else if(*args) return 2;
    int rc=run(argc,argv);
    if(rc && rc!=3 && argc==6) return failure(L"RELEASE_TITLE 실행 파일을 확인하세요.");
''').replace('RELEASE_TITLE', title)
        if "customer_setup.py" not in launcher or "--gemini" in launcher:
            raise ValueError("Unexpected launcher")
        (work/"launcher.c").write_text(launcher, encoding="utf-8")
        for name, description in ((EXE, "Designer"), ("Setup.exe", "Setup")):
            rc = (src/"launcher.rc").read_text(encoding="utf-8").replace("5,9,0,0", version.replace(".", ",")+",0,1").replace(
                "5.9.0.0", version+".0.1").replace("5.9", version).replace(f"Label Designer - R{version} Internal Test",
                description+" - "+title).replace("ChaeumLAB_R5_9.exe", name)
            (work/"launcher.rc").write_text(rc, encoding="utf-8")
            subprocess.run([*zig, "rc", "/fo", "launcher.res", "--", "launcher.rc"], cwd=work, check=True)
            subprocess.run([*zig, "cc", "-target", "x86_64-windows-gnu", "-municode", "-Wl,--subsystem,windows",
                            "-O2", "-s", "launcher.c", "launcher.res", "-o", str(target/name)], cwd=work, check=True)


def copy_runtime(pilot, target):
    expected = {}
    for row in (pilot/"developer/SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, name = row.split("  ", 1)
        expected[name] = digest
    package = "barcode_label_automation"
    for name in ("runtime", "assets", "tools", "licenses", "app/"+package+"/resources", "app/"+package+"/vendor/zint"):
        for file in (pilot/name).rglob("*"):
            if file.is_file():
                relative = file.relative_to(pilot)
                if hashlib.sha256(file.read_bytes()).hexdigest() != expected[relative.as_posix()]:
                    raise ValueError(relative)
                dest = target/relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, dest)
        for file in expected:
            if file.startswith(name+"/") and not (target/file).is_file():
                raise FileNotFoundError(file)


def build(pilot, target):
    target.mkdir(parents=True, exist_ok=False)
    stage(SOURCE, target/"app")
    copy_runtime(pilot, target)
    launchers(target)
    manifest = inventory(target, source=True)
    (target/INDEX).write_text(json.dumps(manifest, sort_keys=True, indent=2), encoding="utf-8")
    (target/"먼저읽기.txt").write_text("""채움LAB 라벨디자이너 R6.4 RC1 · Windows 10/11 x64 · 서명 전 시험본
1. 압축 전체를 짧은 경로에 풀고 Setup.exe를 실행합니다. 일반 사용자 계정으로 설치합니다.
2. 시작 메뉴 ChaeumLAB R6.4 RC1을 엽니다. 이전 도안은 원본을 보관하고 복사본으로 시험합니다.
3. 파일 → 현재 도안 백업으로 .clproject를 저장합니다. 검수 사진도 포함되므로 외부 공유에 주의하세요.
4. 파일 → 백업에서 새 도안 복원으로 가져옵니다. 엑셀 원본, 발행 이력, 프린터 설정은 옮겨지지 않습니다.
5. 사진 도안 변환은 기본 로컬 OCR입니다. 운영 중계 주소가 없는 시험본입니다. API 키를 입력하지 마세요.
AI 이용권은 초안 적용 성공 시 1회 사용합니다. 미리보기 취소와 반복 출력은 무료입니다. 연결이 끊기면 같은 이용 코드로 로그인하거나 파일 → AI 이용권 조회에서 처리 결과를 확인하세요.\n6. 인식 값 전체 확인과 배치 검수를 각각 진행합니다. 실제 출력 전 규격, 해상도, 번호 중복을 확인하세요.
7. 제거하려면 프로그램을 닫고 원래 압축을 푼 폴더에서 Setup.exe를 다시 실행한 뒤 아니요와 제거 확인을 선택합니다.
설치 위치   %LOCALAPPDATA%\\Programs\\ChaeumLAB\\Designer-R64-RC1
도안 위치   %LOCALAPPDATA%\\ChaeumLAB\\Designer-R64-RC1\\templates
프로그램 폴더에 파일을 추가하거나 변경하면 제거가 중단됩니다. 사용자 도안 폴더는 제거 대상에서 제외됩니다.
이 시험본에는 별도 출력관리·작업실행기 및 관리자 도구가 없습니다. 현장 승인 전 양산에 사용하지 마세요.
""", encoding="utf-8-sig")
    with ZipFile(target.with_suffix(".zip"), "x", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(target.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(target.parent))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
