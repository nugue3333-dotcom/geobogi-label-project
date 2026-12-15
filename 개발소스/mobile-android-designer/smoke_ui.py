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

def capture(name):
    with open("screen-"+name+".png","wb") as f:
        subprocess.run(["adb","exec-out","screencap","-p"],stdout=f,check=True)


def node_center(desc):
    for n in ui().iter("node"):
        if n.get("content-desc")==desc:
            return list(map(int,re.findall(r"\d+",n.get("bounds"))))
    raise AssertionError(desc)


def press(desc):
    l,t,r,b=node_center(desc)
    subprocess.run(["adb","shell","input","tap",str((l+r)//2),str((t+b)//2)],check=True)


def measure():
    labels=[n.get("text","") for n in ui().iter("node")]
    print("Inspector",labels)
    label=next(s for s in labels if " W " in s and " H " in s)
    return list(map(float,re.findall(r"[XYWH] ([0-9.]+)",label)))


l,t,r,b=node_center("라벨 편집 영역")
density=int(subprocess.check_output(["adb","shell","wm","density"]).split()[-1])/160
scale=min((r-l-round(54*density))/60,(b-t-round(54*density))/40)


def point(x,y):
    return [str(round((l+r)/2+round(9*density)+(x-30)*scale)),
            str(round((t+b)/2+round(9*density)+(y-20)*scale))]


def drag(x,y,dx,dy):
    subprocess.run(["adb","shell","input","swipe",*point(x,y),*point(x+dx,y+dy),"600"],check=True)


drag(25,24,5,3)
moved=measure()
assert abs(moved[0]-10)<1 and abs(moved[1]-21)<1 and moved[2:]==[45,13]
capture("editor")
drag(moved[0]+45,moved[1]+13,-8,4)
resized=measure()
assert moved[:2]==resized[:2] and abs(resized[2]-37)<1 and abs(resized[3]-17)<1
capture("resize")
press("실행 취소")
assert measure()==moved
press("다시 실행")
assert measure()==resized
tap("속성")
tap("취소")
tap("삭제")
press("실행 취소")
assert measure()==resized
print("TOUCH_RESIZE_UNDO_OK")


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

# Same app session, same document, first in light and then night mode.
for label in ["파일","새 빈 템플릿","새로 만들기","DB / CSV","상품 예제 연결"]:
    tap(label)


def choose_row(product):
    row=next(n.get("text") for n in ui().iter("node") if product in n.get("text","") and "바코드" in n.get("text",""))
    tap(row)
    tap("닫기")


choose_row("크림 비누")
tap("텍스트")
assert any(n.get("text")=="{{상품명}}" for n in ui().iter("node"))
tap("추가")
tap("바코드")
tap("추가")
time.sleep(1)
capture("db-light")
subprocess.run(["adb","shell","cmd","uimode","night","yes"],check=True)
time.sleep(2)
assert any("크림 비누" in n.get("text","") for n in ui().iter("node"))
capture("db-night")
tap("DB / CSV")
tap("전체 열 검색 및 행 선택")
choose_row("민트 비누")
time.sleep(1)
capture("db-next")
tap("속성")
assert any("00456" in n.get("text","") for n in ui().iter("node"))
tap("DB 열 선택")
capture("db-picker")
tap("상품명   ·   민트 비누")
assert any("상품명 → 민트 비누" in n.get("text","") for n in ui().iter("node"))
tap("취소")
tap("속성")
assert any("00456" in n.get("text","") for n in ui().iter("node"))
tap("취소")
subprocess.run(["adb","shell","cmd","uimode","night","no"],check=True)
print("DB_NIGHT_ROW_PICKER_CANCEL_OK")
