"""Exercise dialogs without printing or connecting to hardware."""
import re
import subprocess
import time
import xml.etree.ElementTree as ET


def ui():
    time.sleep(.6)
    subprocess.run(["adb", "shell", "uiautomator", "dump", "/sdcard/view.xml"], check=True)
    return ET.fromstring(subprocess.check_output(["adb", "exec-out", "cat", "/sdcard/view.xml"]))


def tap(text):
    for node in ui().iter("node"):
        if node.get("text") == text:
            left, top, right, bottom = map(int, re.findall(r"\d+", node.get("bounds")))
            subprocess.run(["adb", "shell", "input", "tap", str((left+right)//2), str((top+bottom)//2)], check=True)
            return
    raise AssertionError(text)


tap("파일")
tap("PC 예제 열기")
tap("불러오기")
assert any("60 × 40 mm · 객체 2개" in n.get("text", "") for n in ui().iter("node"))
print("PC_TEMPLATE_OK")
for kind, count in [("BTW", 4), ("LAFX", 2)]:
    tap("파일")
    tap(kind + " 예제")
    for _ in range(6):
        if any(n.get("text") == "불러오기" for n in ui().iter("node")):
            break
    tap("불러오기")
    assert any(f"객체 {count}개" in n.get("text","") for n in ui().iter("node"))
    print(kind + "_OPEN_OK")

for label in ["객체 추가", "텍스트", "취소", "객체 추가", "박스", "출력", "취소", "프린터 설정", "취소"]:
    tap(label)
assert any(n.get("text") == "객체 추가" for n in ui().iter("node"))
print("EDITOR_CANCEL_OK")

tap("사진 OCR")
tap("예제 인식")
for attempt in range(10):
    tree = ui()
    lines = [n.get("text") for n in tree.iter("node") if "00123" in n.get("text", "")]
    if lines:
        break
else:
    raise AssertionError("OCR digits missing")
tap(lines[0])
assert any("00123" in n.get("text", "") and n.get("class") == "android.widget.EditText" for n in ui().iter("node"))
tap("추가")
tap("DB / CSV")
assert any("엑셀 가져오기" in n.get("text", "") for n in ui().iter("node"))
print("OCR_TO_EDITOR_OK")

subprocess.run(["adb","shell","input","keyevent","4"],check=True)
for language, expected in [("일본어","東京"), ("중국어","北京"), ("러시아어","Масса"), ("러시아어 / 영어","Масса")]:
    tap("사진 OCR")
    tap("언어 변경")
    tap(language)
    tap("예제 인식")
    for _ in range(8):
        texts = [node.get("text","") for node in ui().iter("node")]
        if "라벨에 넣을 한 줄 선택" in texts:
            break
    actual = "".join(texts).replace(" ", "")
    print("OCR sample", language, actual[:120])
    assert expected in actual and "00123" in actual, language
    if language == "러시아어 / 영어":
        chosen = next(t for t in texts if "МассаLAB00123" in t.replace(" ", ""))
        tap(chosen)
        assert any(n.get("class") == "android.widget.EditText" and n.get("text","").replace(" ", "") == "МассаLAB00123" for n in ui().iter("node"))
    tap("취소")
print("MULTILINGUAL_OCR_OK")

tap("프린터 설정")
tap("블루투스 프린터 (SPP)")
assert any(n.get("text") == "페어링 기기 선택" for n in ui().iter("node"))
tap("취소")
tap("프린터 설정")
assert any(n.get("text") == "프린터 IP" for n in ui().iter("node"))
tap("취소")
tap("파일")
tap("PC로 보내기 (USB 프린터)")
tap("취소")
print("TRANSPORT_CANCEL_OK")
