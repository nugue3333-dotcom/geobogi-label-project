"""Engineering fixtures, never a printer approval list. No print transport."""
from dataclasses import dataclass
from types import SimpleNamespace
from pathlib import Path
import io
import json
import math
import re
import tempfile

from PIL import Image
import zxingcpp as zx


@dataclass(frozen=True)
class Profile:
    brand: str
    model: str
    dpi: int
    width_mm: float

    @property
    def language(self):
        return "slcs" if self.brand == "bixolon" else "tspl"


PROFILES = (
    Profile("bixolon", "SLP-TX400", 203, 108),
    Profile("bixolon", "SLP-TX403", 300, 105.7),
    Profile("bixolon", "XD5-40t", 203, 108),
    Profile("bixolon", "XD5-43t", 300, 105.7),
    Profile("tsc", "TE200", 203, 108),
    Profile("tsc", "TE210", 203, 108),
    Profile("tsc", "TE300", 300, 105.7),
    Profile("tsc", "TE310", 300, 105.7),
    Profile("tsc", "TTP-247", 203, 108),
    Profile("tsc", "TTP-345", 300, 106),
)
VALUES = ("0005801234", "CL58-QR-002", "CL58-DM-003")
KINDS = ("Code 128", "QR", "Data Matrix")


def job(p):
    from .settings_app import PrinterSettings, validate_settings
    if p not in PROFILES or p.width_mm < 100:
        raise ValueError("시험 대상 기종과 인쇄 폭을 확인하세요.")
    slcs = p.language == "slcs"
    s = PrinterSettings(brand=p.brand, model=p.model, dpi=p.dpi,
        mode="windows_raw", windows_printer_name="Offline R58", ip="", port=9100,
        print_method="thermal_transfer", width_mm=100, height_mm=100, gap_mm=3,
        print_speed=3 if slcs else 4, print_density=20 if slcs else 8,
        gap_offset_mm=None if slcs else 0.)
    if validate_settings(s).errors:
        raise ValueError("도안 시험 설정을 확인하세요.")
    return SimpleNamespace(printer=SimpleNamespace(language=p.language,
                           command_encoding="cp949", **vars(s)), label=s, barcode=s)


def fixture(p):
    from .label_designer_app import _element, normalize_template

    def text(value, x, y, w, h, size):
        return _element("text", value, x,y,w,h, font_size=size, align="center")

    rows = [
        text("채움LAB   |   R5.9   PRINT TEST", 10, 5, 80, 6, 14),
        text(f"{p.brand.upper()}  /  {p.model}  /  {p.dpi} dpi", 10, 13, 80, 5, 11),
        _element("barcode", VALUES[0], 15, 22, 70, 13, barcode_type="code128"),
        text(VALUES[0], 20, 36, 60, 5, 11),
        _element("qr", VALUES[1], 17, 45, 25, 25, barcode_type="qr"),
        _element("barcode", VALUES[2], 58, 45, 25, 25, barcode_type="datamatrix"),
        text(VALUES[1], 10, 72, 39, 5, 9), text(VALUES[2], 51, 72, 39, 5, 9),
        text("100 x 100 mm   /   TT   /   GAP 3 mm", 10, 80, 80, 5, 10),
        text("80 mm", 35, 87, 30, 4, 9),
        dict(_element("line", "", 10, 93, 80, 1), stroke_width=.3),
    ]
    rows[2]["barcode_options"]["human_readable"] = False
    return normalize_template(dict(label=dict(width_mm=100, height_mm=100, dpi=p.dpi), elements=rows))


def replay(data, p):
    """Reconstruct only this fixed single-label job and verify physical command fields."""
    from .templates import mm_to_dots
    dpi = p.dpi
    side = mm_to_dots(100, dpi)
    page = Image.new("1", (side, side), 1)
    slcs = p.language == "slcs"
    if slcs:
        prefix = (f"CB\r\nSS3\r\nSD20\r\nCS13,0\r\nSTt\r\nCUTn\r\nSW{side}\r\n"
                  f"SL{side},{mm_to_dots(3,dpi)},G\r\nSOT\r\n").encode()
        suffix = b"P1\r\n"
        pattern = re.compile(rb"BMP(\d+),(\d+)\r\n")
    else:
        prefix = (b"SIZE 100 mm,100 mm\nGAP 3 mm,0 mm\nCODEPAGE 949\nDENSITY 8\nSPEED 4\n"
                  b"SET RIBBON ON\nDIRECTION 1\nREFERENCE 0,0\nCLS\n")
        suffix = b"SET CUTTER OFF\nSET PEEL OFF\nSET TEAR ON\nPRINT 1,1\n"
        pattern = re.compile(rb"BITMAP (\d+),(\d+),(\d+),(\d+),0,")
    if not data.startswith(prefix) or not data.endswith(suffix):
        raise ValueError("규격·리본·매수 명령 오류")
    pos = len(prefix)
    for _ in range(10):
        m = pattern.match(data, pos)
        if not m:
            raise ValueError("시험 도안 비트맵이 부족합니다.")
        x, y = map(int, m.groups()[:2])
        pos = m.end()
        if slcs:
            length = int.from_bytes(data[pos+2:pos+6], "little")
            if data[pos:pos+2] != b"BM" or data[pos+length:pos+length+2] != b"\r\n":
                raise ValueError("SLCS 그림 길이 오류")
            with Image.open(io.BytesIO(data[pos:pos+length])) as src:
                block = src.convert("1")
            pos += length + 2
        else:
            stride, height = map(int, m.groups()[2:])
            end = pos + stride*height
            if data[end:end+1] != b"\n":
                raise ValueError("TSPL 그림 길이 오류")
            block = Image.frombytes("1", (stride*8, height), data[pos:end])
            pos = end+1
        if (x+block.width > side or y+block.height > side or block.getextrema()[0] != 0
                or page.crop((x,y,x+block.width,y+block.height)).getextrema()[0] == 0):
            raise ValueError("시험 개체 누락·잘림·덮어쓰기")
        page.paste(block, (x, y))
    rule = rb"BD(\d+),(\d+),(\d+),(\d+),O\r\n" if slcs else rb"BAR (\d+),(\d+),(\d+),(\d+)\n"
    match = re.fullmatch(rule, data[pos:-len(suffix)])
    if not match:
        raise ValueError("기준선 명령 오류")
    x, y, w, h = map(int, match.groups())
    if slcs:
        w, h = w-x+1, h-y+1
    if (w != mm_to_dots(80, dpi) or x != mm_to_dots(10, dpi)
            or h != mm_to_dots(.3, dpi) or abs(y + h/2 - 93.5*dpi/25.4) > 1.5):
        raise ValueError("80 mm 기준선 좌표 오류")
    page.paste(0, (x,y,x+w,y+h))
    hits = zx.read_barcodes(page.convert("L"))
    if len(hits) != 3:
        raise ValueError("코드 3개를 판독할 수 없습니다.")
    for value, fmt, box in zip(VALUES, (zx.BarcodeFormat.Code128, zx.BarcodeFormat.QRCode,
                                       zx.BarcodeFormat.DataMatrix),
                               ((15,22,85,35), (17,45,42,70), (58,45,83,70))):
        found = [b for b in hits if b.format == fmt and bytes(b.bytes) == value.encode()]
        if len(found) != 1:
            raise ValueError("종류 또는 값 불일치")
        b = found[0].position
        x1,y1,x2,y2 = (v*side/100 for v in box)
        for point in (b.top_left, b.top_right, b.bottom_left, b.bottom_right):
            if not (x1-2 <= point.x <= x2+2 and y1-2 <= point.y <= y2+2):
                raise ValueError("코드 위치 오류")
    return page


def simulate(profile, base):
    from .template_output import validate_rows, render_command
    config = job(profile)
    doc = fixture(profile)
    if validate_rows(doc, [{}], base, dpi=profile.dpi):
        raise ValueError("시험 도안 유효성 오류")
    return replay(render_command(doc, {}, config, base, 1), profile)


def export_project(profile, folder):
    from .portable_project import export_portable_project
    job(profile)
    name = f"R59_{profile.model}_{profile.dpi}.clproject"
    target = Path(folder)/name
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/name
        export_portable_project(fixture(profile), Path(tmp), path)
        data = path.read_bytes()
    with target.open("xb") as stream:
        stream.write(data)
    return target


def record(p, firmware, connection, scanner, length, checks, scans):
    from datetime import datetime
    if p not in PROFILES or connection not in ("USB", "LAN", "시리얼", "기타"):
        raise ValueError("기종과 연결 방식을 선택하세요.")
    for name in (firmware, scanner):
        if not re.fullmatch(r"[a-zA-Z0-9가-힣][a-zA-Z0-9가-힣 ._()/+-]{0,47}", name):
            raise ValueError("펌웨어 버전과 스캐너 모델을 입력하세요.")
    if len(checks) != 3 or any(v not in ("미확인", "정상", "이상") for v in checks):
        raise ValueError("실물 확인 항목 오류")
    if len(scans) != 3 or any(v not in ("미확인", "일치", "불일치") for v in scans):
        raise ValueError("스캔 항목 오류")
    try:
        mm = float(length) if length else None
        if mm is not None and not (math.isfinite(mm) and 0 < mm <= 100):
            raise ValueError
    except ValueError:
        raise ValueError("80 mm 선의 실측 길이를 확인하세요.") from None
    state = "실측 기록 완료"
    if "이상" in checks or "불일치" in scans:
        state = "재확인 필요"
    elif "미확인" in checks or "미확인" in scans or mm is None:
        state = "확인 중"
    return dict(version="5.9", recorded=datetime.now().astimezone().isoformat(timespec="seconds"),
                brand=p.brand, model=p.model, dpi=p.dpi, language=p.language,
                firmware=firmware, connection=connection, scanner=scanner,
                fixture="100x100 mm / gap 3 mm / thermal transfer", nominal_line_mm=80,
                measured_line_mm=mm, delta_mm=None if mm is None else round(mm-80, 3),
                checks=dict(zip(("ribbon_and_gap", "text_and_alignment", "single_feed"), checks)),
                scans=dict(zip(KINDS, scans)), state=state, approval="별도 실물 승인 필요")


def save_record(folder, result):
    with tempfile.NamedTemporaryFile("w", prefix="R59_device_", suffix=".json", dir=folder,
                                     delete=False, encoding="utf-8") as fp:
        json.dump(result, fp, ensure_ascii=False, indent=2)
        return Path(fp.name)
