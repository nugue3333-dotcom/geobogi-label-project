"""Offline comparison. Only counts and predefined messages leave the reader."""
from __future__ import annotations

from collections import Counter
import csv
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from PIL import Image, ImageOps
import cv2

COUNT = 30
SIDES = ("original", "rescan")
TYPES = {".png", ".bmp", ".jpg", ".jpeg", ".tif", ".tiff"}
MATCH = "판독 일치"
ERRORS = (OSError, ValueError, RuntimeError, Image.DecompressionBombError, cv2.error,
          EOFError, SyntaxError, OverflowError)


@dataclass(frozen=True)
class Result:
    number: int
    expected: int | None
    original: int | str
    rescan: int | str
    reason: str

    @property
    def matched(self):
        return self.reason == MATCH


def load_counts(folder):
    path = folder / "counts.txt"
    if not path.exists():
        return [None] * COUNT
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if len(lines) != COUNT:
        raise ValueError("counts.txt는 30줄이어야 합니다.")
    result = []
    for line in lines:
        line = line.strip()
        if line and (not line.isascii() or not line.isdecimal() or int(line) <= 0):
            raise ValueError("기준 개수는 양의 정수입니다.")
        result.append(int(line) if line else None)
    return result


def set_count(folder, number, value):
    if not 1 <= number <= COUNT or (value is not None and (type(value) is not int or value < 1)):
        raise ValueError("기준 개수를 확인하세요.")
    counts = load_counts(folder)
    counts[number-1] = value
    path = folder / "counts.txt"
    with NamedTemporaryFile(dir=folder, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        tmp.write_text("".join(f"{n or ''}\n" for n in counts), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def candidates(folder, number):
    return [p for p in folder.glob(f"{number:02d}.*") if p.suffix.lower() in TYPES]


class BadSample(ValueError):
    pass


def _gray(path):
    with Image.open(path) as src:
        if getattr(src, "n_frames", 1) != 1:
            raise BadSample("여러 페이지")
        return ImageOps.exif_transpose(src).convert("L")


def register(folder, side, number, source):
    """Copy a metadata-free grayscale PNG. Never replace source photos or occupied slots."""
    if side not in SIDES or not 1 <= number <= COUNT:
        raise ValueError
    directory = folder / side
    directory.mkdir(exist_ok=True)
    if candidates(directory, number):
        raise FileExistsError
    gray = _gray(source)
    gray.info.clear()
    target = directory / f"{number:02d}.png"
    with target.open("xb") as stream:
        try:
            gray.save(stream, format="PNG")
        except Exception:
            stream.close()
            target.unlink(missing_ok=True)
            raise


class _OrderedCodes(Counter):
    order: tuple = ()


def read_sample(folder, number):
    from .ai_bands import detect
    from .ai_device import reading_order
    files = candidates(folder, number)
    if len(files) != 1:
        raise BadSample("동일 번호 중복" if files else "누락")
    gray = _gray(files[0])
    signature = sha256(gray.tobytes()).digest()
    detections = detect(gray)
    codes = _OrderedCodes((d.code.format, d.code.symbology_identifier, bytes(d.code.bytes))
                          for d in detections)
    codes.order = reading_order(detections)
    return signature, codes


def _difference(before, after, expected):
    from .ai_device import ORDER_MISMATCH
    left, right = sum(before.values()), sum(after.values())
    if not left or not right:
        return "양쪽 미판독" if not left and not right else ("원본 미판독" if not left else "재촬영 미판독")
    if expected is not None and (left != expected or right != expected):
        if left != expected and right != expected:
            return "양쪽 기준 수 불일치"
        return "원본 기준 수 불일치" if left != expected else "재촬영 기준 수 불일치"
    if left != right:
        return "판독 개수 불일치"
    if before != after:
        for n, reason in ((1, "종류 불일치"), (2, "AIM 불일치")):
            def group(values):
                counts = Counter()
                for key, count in values.items():
                    counts[key[:n]] += count
                return counts
            if group(before) != group(after):
                return reason
        return "데이터·반복 횟수 불일치"
    order_a = getattr(before, "order", None)
    order_b = getattr(after, "order", None)
    if order_a and order_b and order_a != order_b:
        return ORDER_MISMATCH
    return MATCH if expected else "기준 수 입력 필요"


def compare(folder, counts, reader=read_sample, progress=None):
    if len(counts) != COUNT:
        raise ValueError
    evidence = []
    seen = Counter()
    for number in range(1, COUNT+1):
        pair = []
        for side in SIDES:
            try:
                signature, codes = reader(folder/side, number)
                seen[signature] += 1
                pair.append((signature, codes, sum(codes.values())))
            except BadSample as exc:
                pair.append((None, None, str(exc)))
            except ERRORS:
                pair.append((None, None, "읽기 실패"))
        evidence.append(pair)
        if progress:
            progress(number)

    results = []
    for i, ((a, before, left), (b, after, right)) in enumerate(evidence):
        if any(key is not None and seen[key] > 1 for key in (a, b)):
            reason = "같은 이미지 재사용"
        elif before is None or after is None:
            reason = "사진 확인"
        else:
            reason = _difference(before, after, counts[i])
        results.append(Result(i+1, counts[i], left, right, reason))
    return results


_SAFE_REVIEW_STATES = {
    "별도 확인",
    "기종 조건 필요",
    "사진 변경·재실측",
    "치수 오차 초과",
    "스캐너 불일치",
    "육안 불합격",
    "실측 대기",
    "사진 대조 확인",
    "실측 적합",
}


def write_csv(path, rows, reviews=None):
    """Exclusive creation. No file locations, decoded bytes, hashes or identifiers."""
    if reviews is not None:
        if len(reviews) != len(rows) or any(v not in _SAFE_REVIEW_STATES for v in reviews):
            raise ValueError("허용되지 않은 실물 검수 상태입니다.")
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("번호", "기준 수", "원본", "재촬영", "이미지 판독 비교", "실물 검수"))
        for idx, r in enumerate(rows):
            verdict = reviews[idx] if reviews is not None else "별도 확인"
            writer.writerow((r.number, r.expected, r.original, r.rescan, r.reason, verdict))


def self_check(directory):
    """Exercise real image I/O and duplicate rejection using only generated test data."""
    from .ai_connection import test_sheet
    with TemporaryDirectory(dir=directory, prefix="실물 점검 ") as temp:
        root = Path(temp)
        for name in SIDES:
            (root/name).mkdir()
        original = test_sheet().convert("L")
        original.save(root/"original/01.png")
        other = ImageOps.expand(original, border=12, fill=255)
        other.save(root/"rescan/01.png")
        set_count(root, 1, 7)
        rows = compare(root, load_counts(root))
        if not rows[0].matched or sum(r.matched for r in rows) != 1:
            return False
        original.save(root/"rescan/01.png")
        return compare(root, load_counts(root))[0].reason == "같은 이미지 재사용"
