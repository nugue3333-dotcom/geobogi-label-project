"""One approved phone document at a time. No printer command or shell execution."""
import base64
import hashlib
import hmac
import ipaddress
import json
import math
import secrets
import socket
import struct
import threading
import time
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PORT = 49173
LIMIT = 512 * 1024


def number(value, low, high):
    if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError("도안 치수 오류")
    return value


def clean(data):
    src = json.loads(data)
    if src["version"] != 1 or not 1 <= len(src["elements"]) <= 500:
        raise ValueError("버전 또는 객체 수 오류")
    label = src["label"]
    w, h = (number(label[k], 10, 300) for k in ("width_mm", "height_mm"))
    result = {"version": 1, "label": {"width_mm": w, "height_mm": h}, "elements": []}
    for index, item in enumerate(src["elements"]):
        if (item.get("printable", True) is not True or item.get("locked", False) is not False
                or item.get("reverse", False) is not False or "serialization" in item
                or item.get("prefix") or item.get("suffix")
                or (item.get("review_source") and item.get("review_confirmed") is not True)):
            raise ValueError("모바일 전송에서 보존할 수 없는 속성이 있습니다. PC 원본을 확인하세요.")
        kind = item["type"]
        if kind not in ("text", "barcode", "qr", "line", "box"):
            raise ValueError("지원하지 않는 객체")
        text = item["text"] if kind not in ("line", "box") else ""
        if not isinstance(text, str) or len(text) > 4096 or "{{" in text or "}}" in text or not text.isprintable():
            raise ValueError("데이터 연결 또는 제어 문자를 확인하세요.")
        if kind not in ("line", "box") and not text.strip():
            raise ValueError("빈 데이터")
        text.encode("utf-8")
        x, y = number(item["x"],0,w), number(item["y"],0,h)
        width = number(item["width"],0.01,w-x+0.001)
        height = number(item["height"],0.01,h-y+0.001)
        rotation = number(item["rotation"],0,270)
        if rotation not in (0,90,180,270):
            raise ValueError("회전 오류")
        entry = dict(id=f"mobile-{index}", type=kind, text=text, field="", x=x, y=y, width=width,
                     height=height, rotation=rotation, stroke_width=number(item["stroke_mm"],0.01,20),
                     font_size=round(number(item["text_size_mm"],0.1,100)*72/25.4,2))
        if kind in ("barcode","qr"):
            code = "qr" if kind == "qr" else ("code39" if item["barcode_type"] == "code39" else "code128")
            if item["barcode_type"] != code or (kind == "barcode" and not text.isascii()):
                raise ValueError("바코드 형식 오류")
            entry["barcode_type"] = code
        result["elements"].append(entry)
    return result


def take(sock, count):
    deadline = time.monotonic() + 6
    buf = bytearray()
    while len(buf) < count:
        sock.settimeout(max(.01,deadline-time.monotonic()))
        if time.monotonic() >= deadline: raise TimeoutError()
        piece = sock.recv(count-len(buf))
        if not piece:
            raise ValueError("전송 중단")
        buf.extend(piece)
    return bytes(buf)


def receive(sock, code):
    size, = struct.unpack(">I", take(sock,4))
    if not 28 <= size <= LIMIT:
        raise ValueError("크기 제한")
    packet = take(sock,size)
    key = hashlib.sha256(code.encode("ascii")).digest()
    doc = clean(AESGCM(key).decrypt(packet[:12],packet[12:],None))
    return doc, hmac.digest(key,packet,"sha256")


def private(addr):
    return any(ipaddress.ip_address(addr) in ipaddress.ip_network(net)
               for net in ("192.168.0.0/16","172.16.0.0/12","10.0.0.0/8"))


def main():
    import queue
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    root = tk.Tk()
    root.title("채움랩 · 모바일 도안 받기")
    frame = ttk.Frame(root,padding=24)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame,text="휴대폰에서 PC로 도안 보내기",font=("맑은 고딕",15,"bold")).pack(anchor="w")
    ttk.Label(frame,text="같은 네트워크에서 사용하세요. 한 번에 한 도안만 받습니다.").pack(pady=10)
    try:
        ips = sorted({a for a in socket.gethostbyname_ex(socket.gethostname())[2] if private(a)})
    except OSError:
        ips = []
    address = ttk.Combobox(frame,values=ips)
    address.pack(fill="x")
    if ips: address.current(0)
    status = tk.StringVar(value="PC의 사설 IPv4 주소를 확인하세요.")
    codeview = tk.StringVar()
    ttk.Label(frame,textvariable=codeview,font=("Consolas",18)).pack(pady=10)
    ttk.Label(frame,textvariable=status,wraplength=400).pack(pady=6)
    events = queue.Queue()
    stop = threading.Event()

    def listen(ip,code):
        try:
            with socket.socket() as server:
                server.bind((ip,PORT))
                server.listen(2)
                server.settimeout(.5)
                end = time.monotonic()+180
                while not stop.is_set() and time.monotonic()<end:
                    try: client, peer = server.accept()
                    except socket.timeout: continue
                    with client:
                        if not private(peer[0]): continue
                        client.settimeout(6)
                        doc, ack = receive(client,code)
                        if stop.is_set() or time.monotonic()>=end: break
                        client.sendall(ack)
                        events.put((peer[0],doc))
                        return
                events.put(("수신을 종료했습니다. 새 코드를 발급하세요.",None))
        except (OSError, ValueError, KeyError, TypeError, InvalidTag, OverflowError, RecursionError):
            events.put(("수신 실패 · 주소와 코드, 도안 크기 및 연결 값을 확인하세요.",None))

    def poll():
        try: msg, doc = events.get_nowait()
        except queue.Empty:
            root.after(200,poll)
            return
        start.config(state="normal")
        address.config(state="normal")
        cancel.config(state="disabled")
        codeview.set("")
        status.set(msg if doc is None else "수신 완료 · 아직 출력되지 않았습니다.")
        if doc is None or stop.is_set(): return
        label = doc["label"]
        if not messagebox.askyesno("도안 저장",f"{msg}에서 보낸 {label['width_mm']} × {label['height_mm']} mm 도안입니다.\n객체 {len(doc['elements'])}개를 새 파일로 저장할까요?"): return
        path = filedialog.asksaveasfilename(defaultextension=".cllabel",initialfile="모바일도안.cllabel",filetypes=[("채움랩 도안","*.cllabel")])
        if not path: return
        if not path.lower().endswith(".cllabel"):
            return messagebox.showerror("저장 실패","확장자는 .cllabel만 가능합니다.")
        try:
            with open(path,"x",encoding="utf-8") as stream: json.dump(doc,stream,ensure_ascii=False,indent=2)
            status.set("저장 완료 · 라벨디자이너에서 열고 USB 프린터와 매수를 확인한 후 출력하세요.")
        except OSError: messagebox.showerror("저장 실패","기존 파일을 덮어쓸 수 없습니다. 새 이름과 저장 권한을 확인하세요.")

    def begin():
        ip = address.get().strip()
        try:
            if not private(ip): raise ValueError()
        except ValueError:
            return status.set("PC의 사설 IPv4 주소를 입력하세요.")
        code = base64.b32encode(secrets.token_bytes(10)).decode("ascii")
        codeview.set("-".join(code[i:i+4] for i in range(0,16,4)))
        status.set("3분 동안 유효합니다. 앱의 파일 → PC로 보내기에서 입력하세요.")
        start.config(state="disabled")
        address.config(state="disabled")
        cancel.config(state="normal")
        stop.clear()
        threading.Thread(target=listen,args=(ip,code),daemon=True).start()
        root.after(200,poll)

    start = ttk.Button(frame,text="수신 시작",command=begin)
    start.pack(fill="x",pady=6)
    cancel = ttk.Button(frame,text="수신 취소",command=stop.set,state="disabled")
    cancel.pack(fill="x")
    root.mainloop()


if __name__ == "__main__":
    main()
