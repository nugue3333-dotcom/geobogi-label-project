"""Build an isolated Windows designer for direct-key testing. Never include a key."""
import ast
import json
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile, ZIP_DEFLATED

from build_customer import SOURCE, copy_runtime, launchers
from customer_setup import inventory
from stage_customer import PACKAGE, splice, stage

INDEX = "R67_files.json"
TITLE = "R6.7 Operator"
GUIDE = """채움LAB R6.7 Operator  |  운영자 전용 · 고객 배포 금지

1. Windows x64에서 전체 압축을 풀고 Setup.exe를 실행합니다.
2. 시작 메뉴에서 ChaeumLAB R6.7 Operator를 엽니다. R6.4와 별도 설치됩니다.
3. 파일 → AI 사진 도안 변환에서 비식별 시험 사진을 불러옵니다.
4. Gemini 키 연결 → 붙여넣기 → 연결 확인을 누릅니다. 이 단계에서는 사진을 보내지 않습니다.
5. 오른쪽 전송 영역과 규격을 확인한 뒤 동의란을 체크하고 AI 변환을 누릅니다.
   Google에 사진과 규격을 전송합니다. 국외 처리와 API 비용이 발생할 수 있습니다.
   한 번 요청한 뒤 미리보기에서 취소해도 비용이 발생할 수 있습니다.
   격자 표는 글자가 있는 칸을 먼저 찾고 셀별로 판독합니다. 모델명과 금액은 반드시 원본과 대조하세요.
6. 원본·초안 비교 → 초안 적용 후 인식 값 전체 확인과 배치 검수를 진행합니다.
   일련번호, 바코드 종류 및 판독값, 잘림을 확인하고 양산에 사용하지 마세요.

키는 현재 실행 중에만 사용합니다. 파일 → Gemini 키 연결에서 연결 해제가 가능합니다.
공유 PC에서는 키를 입력하지 마세요. 클립보드 기록은 프로그램이 지우지 않습니다.
기본 로컬 OCR은 키나 전송 동의 없이 사용할 수 있습니다. 실제 인쇄는 별도입니다.
설치 제거는 압축을 풀었던 폴더의 Setup.exe에서 진행합니다. 도안은 별도 보관됩니다.
"""


def write_module(path, source):
    ast.parse(source, filename=path.name)
    path.write_text(source, encoding="utf-8")


def stage_operator(source, dest):
    # Preserve the tested backup, restore, printing and UI surface of the customer build.
    stage(source, dest)
    package = dest / PACKAGE
    host = package / "label_designer_app.py"
    code = host.read_text(encoding="utf-8")
    code = splice(code, '                ("AI 이용 코드...', '                ("AI 사진 도안 변환...", self.start_ai_import),\n                ("인쇄',
                  '                ("Gemini 키 연결...", self.gemini_test_dialog),\n')
    code = splice(code, '    _relay_mode = True', '    def start_ai_import(', '''    def _configure_photo_ai(self, parent):
        from .operator_key import configure
        return configure(self, parent)

    def gemini_test_dialog(self):
        return self._configure_photo_ai(self)

''')
    code = code.replace("채움LAB  R5 내부 시험용", "채움LAB  R6.7 Operator · 운영자 전용")
    code = code.replace("R6.4 RC1", TITLE).replace(
        "중계 서버가 설정된 경우에만 이용 코드를 입력할 수 있습니다.",
        "사진 창에서 Gemini 키 연결 후 전송에 동의하면 직접 분석합니다. 공급자 비용이 발생할 수 있습니다.")
    if "운영자 전용" not in code or "_credit_mode = True" in code:
        raise ValueError("Unexpected operator shell")
    write_module(host, code)
    shutil.copyfile(Path(__file__).with_name("operator_key.py"), package/"operator_key.py")
    shutil.copyfile(Path(__file__).with_name("operator_table.py"), package/"operator_table.py")
    for filename in ("ai_ui.py", "ai_gemini.py"):
        shutil.copyfile(source/PACKAGE/filename, package/filename)

    ui = package/"ai_ui.py"
    text = ui.read_text(encoding="utf-8")
    text = text.replace('            prepared, messages = rectify(', '            from .operator_table import prepare\n            photo, messages = rectify(')
    text = text.replace('auto=mode == "auto")', 'auto=mode == "auto")\n            prepared = prepare(photo, width, height, messages)')
    text = text.replace('            result = analyze(image, label, allow_cloud=approved, local_ocr=local, connection=session)',
                        """            token = host._OCR_LANGUAGE.set(language)
            try:
                result = analyze(image, label, allow_cloud=approved, local_ocr=local,
                                 connection=session, table_base=base_dir)
            finally:
                host._OCR_LANGUAGE.reset(token)""")
    if "prepared = prepare(photo," not in text or "table_base=base_dir" not in text:
        raise ValueError("Unexpected import UI")
    write_module(ui, text)

    # Direct requests must use an explicit, interactive operator session, never the environment.
    path = package/"ai_import.py"
    code = splice(path.read_text(encoding="utf-8"), "            if not isinstance(connection, Relay):",
                  '            if (raw.get("version")', '''            from .operator_key import Session
            if not isinstance(connection, Session):
                raise gemini.GeminiUnavailable("먼저 Gemini 키를 연결하세요.")
            raw = gemini.call_gemini(image, w, h, approved=True, api_key=connection.key,
                                     model_id=connection.model, single_request=True)
''')
    code = code.replace("mock_response=None, connection=None):", "mock_response=None, connection=None, table_base=None):")
    code = code.replace("    if mock_response is not None:", "    from . import operator_table\n    if mock_response is not None:")
    code = code.replace("    elif allow_cloud is True:", """    elif (grid := operator_table.detect(image)) is not None:
        elements, notices, source = operator_table.transcribe(
            grid, image, label, allow_cloud, connection, table_base)
    elif allow_cloud is True:""")
    if "table_base=None" not in code or "operator_table.transcribe" not in code:
        raise ValueError("Unexpected import engine")
    write_module(path, code)
    setup = dest/"customer_setup.py"
    code = setup.read_text(encoding="utf-8").replace("Designer-R64-RC1", "Designer-R67-Operator")
    code = code.replace("R6.4 RC1", TITLE).replace("R64_", "R67_").replace(
        "기본 인식은 로컬 OCR입니다.", "사진 창에서 Gemini 키를 연결하세요. 운영자 전용입니다.")
    code = code.replace("    register_bundled_font(install_dir=ROOT)",
                        "    from barcode_label_automation import operator_key\n    register_bundled_font(install_dir=ROOT)")
    if INDEX not in code or "Designer-R64" in code:
        raise ValueError("Installer identity mismatch")
    write_module(setup, code)


def build(pilot, target):
    target.mkdir(exist_ok=False, parents=True)
    stage_operator(SOURCE, target/"app")
    copy_runtime(pilot, target)
    launchers(target, operator=True)
    (target/INDEX).write_text(json.dumps(inventory(target, source=True), sort_keys=True, indent=2), encoding="utf-8")
    (target/"먼저읽기.txt").write_text(GUIDE, encoding="utf-8-sig")
    with ZipFile(target.with_suffix(".zip"), "x", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(target.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(target.parent))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
