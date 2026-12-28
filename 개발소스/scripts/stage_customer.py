"""Create a relay-only designer in an empty staging directory. Never edit the pilot."""
from pathlib import Path
import ast
import shutil
import sys

PACKAGE = "barcode_label_automation"
EXCLUDE = {"ai_connection", "ai_field", "ai_field_ui", "ai_device", "ai_device_ui",
           "ai_bench", "ai_bench_ui", "ai_migration", "ai_migration_ui",
           "customer_backup", "customer_deployment",
           "customer_preflight", "customer_guide_package", "job_runner", "release_manifest", "__main__"}


def splice(text, start, end, replacement=""):
    if text.count(start) != 1 or (end and text.count(end) != 1):
        raise ValueError(f"Unrecognized source near {start!r}")
    i = text.index(start)
    return text[:i] + replacement + (text[text.index(end, i):] if end else "")


def customer_module(name, text):
    if name == "label_designer_app":
        text = splice(text, '                ("Gemini 연결 시험...', '                ("AI 사진 도안 변환...", self.start_ai_import),\n                ("인쇄', '''                ("현재 도안 백업...", self.export_project),
                ("백업에서 새 도안 복원...", self.import_project),
                ("AI 이용 코드...", self.gemini_test_dialog),
                ("AI 이용권 조회...", self.show_ai_credits),
''')
        text = splice(text, '    def hri_demo(', '    def start_ai_import(', '''    _relay_mode = True
    _credit_mode = True

    def show_ai_credits(self):
        from .ai_ui import show_credits
        show_credits(self)

    def gemini_test_dialog(self):
        from .ai_relay import configure_relay
        configure_relay(self, executable_dir())

''')
        text = text.replace('("고객용 매뉴얼", self.open_customer_manual)', '("시험본 사용 안내", self.open_customer_manual)')
        text = splice(text, '    def open_customer_manual(', '    def open_printer_settings(', r"""    def open_customer_manual(self):
        messagebox.showinfo("채움LAB 디자이너 R6.4 RC1",
            "1. 용지 규격을 확인하고 파일 → AI 사진 도안 변환에서 사진을 선택하세요.\n"
            "2. 기본 인식은 로컬 OCR입니다. 중계 서버가 설정된 경우에만 이용 코드를 입력할 수 있습니다.\n"
            "3. 인식 값 전체 확인에서 문자와 바코드를 대조한 뒤 별도로 배치 검수를 진행하세요.\n"
            "4. 파일 → 현재 도안 백업으로 검수 사진이 포함된 프로젝트를 보관하세요.\n"
            "5. 백업에서 새 도안 복원 후 엑셀과 프린터를 다시 연결하세요. 발행 이력은 옮겨지지 않습니다.\n\n"
            "첫 장을 출력하기 전에 DPI와 일련번호 중복을 확인하세요.", parent=self)

""")
        text = text.replace('            if job["cancelled"]:', '            if job["cancelled"]:\n                if job.get("release_credit"):\n                    job["release_credit"]()')
        text = text.replace("register_file_association: bool = True", "register_file_association: bool = False")
    elif name == "ai_relay":
        # Reuse the very same session dialog without a second app subclass.
        import textwrap
        body = text.split("        def gemini_test_dialog(self):\n")[1].split("    return RelayDesigner")[0]
        text = splice(text, "def relay_designer(", None,
                      "def configure_relay(self, folder):\n" + textwrap.indent(textwrap.dedent(body), "    "))
    elif name == "ai_gemini":
        text = splice(text, '"""R5 adapter', 'ROLES = {',
                      '"""Customer schema and geometry only."""\nimport math\nfrom urllib import request\n\n')
        text = splice(text, "def build_response_schema(", "def _clamp_axis(")
        text = splice(text, "def build_prompt(", "def sent_size(")
        text = splice(text, "def build_request_payload(", "class _NoRedirect(")
        text = splice(text, "def key_for_call(", None)
    elif name == "ai_import":
        text = splice(text, "            if connection is None:", "            elements, notices = parse_response(raw)", '''            if not isinstance(connection, Relay):
                raise gemini.GeminiUnavailable("중계 이용 코드를 확인하세요.")
            raw = connection.analyze(image, w, h, approved=True)
            if (raw.get("version") != 1 or raw["label"]["width_mm"] != w
                    or raw["label"]["height_mm"] != h):
                raise ValueError("AI 응답 규격을 확인하세요.")
''')
    elif name == "ai_ui":
        text = splice(text, '    if configure_photo:\n        def sync_session():', '    consent.trace_add(')
        text = splice(text, '    configure_photo = ', '    def update_buttons(', '    has_key = isinstance(connection, Relay)\n\n')
        text = splice(text, '    detail = ("외부 전송은', 'detail = (f"이 이미지와 규격을', '    ')
        text = text.replace("Gemini 연결 시험", "AI 이용 코드")
        text = text.replace("중계 이용 코드가 없습니다. 파일 → AI 이용 코드에서 코드를 입력하거나 로컬 OCR을 사용하세요.",
                            "무료 편집·저장·출력과 로컬 OCR을 이용할 수 있습니다. AI 변환은 파일 → AI 이용 코드에서 연결하세요.")
    elif name in ("ai_compare", "ai_hri_dialog", "ai_proof"):
        text = splice(text, "def practice(" if name == "ai_proof" else "def practice_data(", None)
    if any(word in text for word in ("call_gemini", "key_for_call", "generativelanguage.googleapis.com",
                                      "ai_connection", "scripts.make_ai_demo", "Gemini 연결 시험")):
        raise ValueError(f"Developer code in {name}")
    ast.parse(text, filename=name)
    return text


def stage(source, destination):
    src = source / PACKAGE
    target = destination / PACKAGE
    destination.mkdir(parents=True, exist_ok=False)
    target.mkdir()
    for file in src.rglob("*.py"):
        if file.stem in EXCLUDE or "__pycache__" in file.parts:
            continue
        out = target / file.relative_to(src)
        out.parent.mkdir(exist_ok=True, parents=True)
        out.write_text(customer_module(file.stem, file.read_text(encoding="utf-8-sig")), encoding="utf-8")
    for directory in ("resources", "vendor/zint"):
        if (src/directory).is_dir():
            shutil.copytree(src/directory, target/directory)
    for module in ("ai_outbox", "ai_ui", "ai_import", "ai_relay", "ai_gemini", "label_designer_app", "portable_project"):
        if not (target / (module + ".py")).is_file():
            raise ValueError(module)
    shutil.copyfile(Path(__file__).with_name("customer_setup.py"), destination/"customer_setup.py")


if __name__ == "__main__":
    stage(Path(sys.argv[1]), Path(sys.argv[2]))
