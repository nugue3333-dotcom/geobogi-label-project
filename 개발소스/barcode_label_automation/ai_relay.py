"""Single-image client for operator-managed HTTPS relay mode."""
from dataclasses import dataclass, field
from http.client import HTTPException
from io import BytesIO
import json
import re
from urllib import error, request

from PIL import Image

from .ai_gemini import GeminiUnavailable, _NoRedirect

LIMIT = 14 * 1024 * 1024
ROUTE = "/v1/label"


def origin(text):
    if not re.fullmatch(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", text):
        raise ValueError("중계 주소는 경로 없는 HTTPS 도메인이어야 합니다.")
    return text


@dataclass(frozen=True)
class Relay:
    host: str
    token: str = field(repr=False)

    def __post_init__(self):
        origin(self.host)
        if not re.fullmatch(r"clt_[A-Za-z0-9_-]{43}", self.token):
            raise ValueError("발급된 중계 이용 코드를 확인하세요. Gemini 키는 입력하지 마세요.")

    def analyze(self, image, w, h, *, approved=False):
        if approved is not True or not (1 <= w <= 300 and 1 <= h <= 300):
            raise GeminiUnavailable("이미지 전송 동의와 규격을 확인하세요.")
        rgb = image.convert("RGB")
        rgb.info.clear()
        rgb.thumbnail((3200,3200), Image.Resampling.LANCZOS)
        buf = BytesIO()
        rgb.save(buf, "PNG")
        if buf.tell() > LIMIT:
            raise GeminiUnavailable("이미지 용량을 줄여 주세요.")
        req = request.Request(self.host+ROUTE, data=buf.getvalue(), headers={
            "Content-Type":"image/png", "Authorization":"Bearer "+self.token,
            "X-Label-Width":str(w), "X-Label-Height":str(h), "X-Image-Consent":"yes"})
        try:
            with request.build_opener(_NoRedirect).open(req, timeout=135) as res:
                data = res.read(2_000_001)
                if res.status != 200 or len(data) > 2_000_000:
                    raise ValueError
                draft = json.loads(data)
                if not isinstance(draft, dict):
                    raise ValueError
                return draft
        except error.HTTPError as exc:
            exc.close()
            reason = {401:"중계 이용 코드를 확인하세요.", 429:"중계 호출 한도에 도달했습니다.",
                      413:"전송 이미지가 너무 큽니다."}.get(exc.code, "중계 요청에 실패했습니다.")
        except (OSError, ValueError, HTTPException, RecursionError):
            reason = "중계 연결 또는 응답 오류입니다."
        raise GeminiUnavailable(reason+" 자동 재전송하지 않습니다.")


def relay_designer(base, folder):
    class RelayDesigner(base):
        _relay_mode = True

        def gemini_test_dialog(self):
            from tkinter import messagebox, simpledialog
            self.__dict__.pop("_gemini_session", None)
            try:
                host = origin((folder/"relay_origin.txt").read_text(encoding="utf-8-sig").strip())
            except (ValueError, OSError):
                messagebox.showinfo("로컬 OCR 전용", "중계 주소가 설정되지 않았습니다. 외부 전송은 비활성 상태입니다.", parent=self)
                return
            token = simpledialog.askstring("채움LAB 중계 이용 코드",
                f"전송 서버 {host}\n발급받은 이용 코드만 입력하세요. 취소하면 로컬 OCR만 사용합니다.",
                show="*", parent=self)
            if not token:
                self.status_var.set("중계 연결 해제 · 로컬 OCR 전용")
                return
            try:
                self._gemini_session = Relay(host, token)
            except ValueError as exc:
                messagebox.showwarning("중계 사용 불가", str(exc), parent=self)
                return
            self.status_var.set("중계 이용 코드 입력 완료 · 사진별 전송 동의 후 서버에서 인증합니다.")
    return RelayDesigner
