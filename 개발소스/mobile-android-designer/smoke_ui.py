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


for label in ["객체 추가", "텍스트", "취소", "객체 추가", "박스", "출력", "취소", "프린터 설정", "취소"]:
    tap(label)
assert any(n.get("text") == "객체 추가" for n in ui().iter("node"))
print("EDITOR_CANCEL_OK")
