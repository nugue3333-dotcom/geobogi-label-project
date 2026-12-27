"""Operator-only reporting and explicit single-call probe. No keys on the command line."""
import argparse
from getpass import getpass
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory

from PIL import Image

from barcode_label_automation.ai_relay import GeminiUnavailable, Relay, ROUTE
from .relay_service import Meter, create_service, from_env, meter_from_env


def sample():
    raw = (Path(__file__).resolve().parents[1]/"demo/assets/images/r4_demo.png").read_bytes()
    if sha256(raw).hexdigest() != "ba0229996e682ba589fc1f3308743bbfdd706494807dd224d7388fafce185cd2":
        raise ValueError("invalid probe asset")
    with Image.open(BytesIO(raw)) as image:
        return image.convert("RGB")


def request_once(app, token, job=""):
    buf = BytesIO()
    sample().save(buf,"PNG")
    data = buf.getvalue()
    env = {"PATH_INFO": ROUTE, "REQUEST_METHOD": "POST", "HTTP_AUTHORIZATION":"Bearer "+token,
           "HTTP_X_IMAGE_CONSENT":"yes", "CONTENT_TYPE":"image/png", "CONTENT_LENGTH":str(len(data)),
           "HTTP_X_LABEL_WIDTH":"100", "HTTP_X_LABEL_HEIGHT":"100","wsgi.input":BytesIO(data)}
    if job:
        env.update(PATH_INFO="/v2/label", HTTP_X_CL_JOB=job)
    result = []
    body = b"".join(app(env, lambda status, headers:result.append(int(status[:3]))))
    count = len(json.loads(body)["elements"]) if result[0] == 200 else 0
    return result[0], count


def probe(key, db, *, pilot=False):
    # A private test meter. The synthetic test never grants access to an operational account.
    token = "clt_"+secrets.token_urlsafe(32)
    meter = Meter(db, 1, 1, 1, budget="0.05")
    from .relay_credits import CreditBook
    book = CreditBook(db) if pilot else None
    job = secrets.token_hex(16) if pilot else ""
    diagnostic = {}
    app = create_service(key=key, clients={sha256(token.encode()).hexdigest():"probe"},
                         meter=meter, diagnostic=diagnostic, credits=book)
    status, count = request_once(app, token, job)
    if book and status == 200:
        book.act("probe", "arm", job)
        balance = book.act("probe", "cancel", job)
        diagnostic["pilot_released"] = balance["held"] == balance["spent"] == 0
    return dict(http=status, elements=count, **diagnostic, **meter.report())


def secret(name, prompt):
    value = os.environ.get(name)
    if not value:
        if not sys.stdin.isatty():
            raise ValueError("missing credentials")
        import warnings
        from getpass import GetPassWarning
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            value = getpass(prompt)
    return value


def check_model(key):
    """Verify access to the configured model without uploading an image or generating content."""
    from urllib import request, error
    from barcode_label_automation.ai_gemini import ENDPOINT, DEFAULT_MODEL, _NoRedirect, key_for_call

    req = request.Request(ENDPOINT + DEFAULT_MODEL, headers={"x-goog-api-key": key_for_call(key)})
    try:
        with request.build_opener(_NoRedirect).open(req, timeout=12) as response:
            data = json.loads(response.read(65537))
            valid = (response.status == 200 and isinstance(data, dict)
                     and data.get("name") == "models/" + DEFAULT_MODEL
                     and isinstance(data.get("supportedGenerationMethods"), list)
                     and "generateContent" in data["supportedGenerationMethods"])
            return dict(model=DEFAULT_MODEL, http=response.status, can_generate=valid, images_sent=0)
    except error.HTTPError as exc:
        exc.close()
        return dict(model=DEFAULT_MODEL, http=exc.code, can_generate=False, images_sent=0)


def check_https(relay):
    """Relay.credits validates the nonnegative counters and their sum."""
    print("시험 계정의 이용권만 조회합니다. 첫 인증 시 무료 체험 이용권이 지급될 수 있습니다.",
          file=sys.stderr)
    info = relay.credits()
    recovery = info.get("recovery") is True
    return dict(https_ready=recovery and info["available"] > 0, recovery=recovery,
                available=info["available"], images_sent=0, provider_called=False)


def _release_probe(relay):
    # A lost cancellation response does not tell us whether the server released the job.
    try:
        relay.credits("cancel")
    finally:
        try:
            state = relay.credits("status")["state"]
        except (GeminiUnavailable, OSError, ValueError, KeyError):
            state = None
        if state != "cancelled":
            if state != "expired":
                print("이용권 취소 미확인 · 운영자 대조 필요 · 작업번호", relay.job, file=sys.stderr)
            raise ValueError("probe cancellation not confirmed")


class _PilotProbe(Relay):
    # Observe Relay.analyze's preflight so a rejected balance check creates no phantom job.
    can_reserve = False

    def credits(self, action="balance"):
        info = super().credits(action)
        if action == "balance":
            self.can_reserve = info.get("recovery") is True and info["available"] > 0
        return info

    def run(self, image):
        try:
            draft = self.analyze(image, 100, 100, approved=True)
            self.credits("arm")
            if self.credits("status")["state"] != "armed":
                raise ValueError("probe not armed")
            return draft
        finally:
            if self.can_reserve:
                _release_probe(self)


def interactive():
    print("채움LAB R6.5  |  운영자 전용 연결 시험")
    print("고객 사진을 사용하지 않습니다. 내장 합성 라벨 1장을 Google Gemini로 전송합니다.")
    print("유료 호출이 발생할 수 있습니다. 실제 청구액은 Google 사용 내역에서 확인하세요.")
    if input("한 번 실행하려면 Y를 입력하세요.  ").strip().upper() != "Y":
        print("취소했습니다. 전송 0건")
        return 0
    with TemporaryDirectory() as folder:
        result = probe(secret("GEMINI_API_KEY","운영자 API 키를 입력하세요. 화면에 표시되지 않습니다.  "),
                       Path(folder)/"probe.db", pilot=True)
    if result.get("provider_http"):
        print("Gemini HTTP",result["provider_http"],"· 인증과 모델 권한, 사용 한도를 확인하세요.")
    print("중계 응답",result["http"],"· 인식 개체",result["elements"],"개")
    if result["measured"]:
        print("입력",result["prompt"],"· 캐시",result["cached"],"· 출력",result["output"],"· 추론",result["thought"])
        print("표준 요금 기준 예상액  $"+result["estimate_usd"])
    else:
        print("사용량이 확인되지 않았습니다. 과금 여부는 미확인입니다.")
    ok = result["http"] == 200 and result["elements"] > 0 and result["measured"] == 1
    print("시험 통과" if ok else "시험 미통과 · 자동 재시도하지 않습니다.")
    return 0 if ok else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description="중계 운영자 전용 · 실제 청구서는 공급자에서 대조하세요.")
    parser.add_argument("action", choices=("check","report","probe","https-check","https-probe","interactive","model-check"),
                        help="https-check는 CL_CREDITS=pilot 전용입니다. 첫 인증 시 무료 체험이 지급될 수 있습니다.")
    parser.add_argument("--month")
    parser.add_argument("--account", default="*")
    parser.add_argument("--approve-one-call", action="store_true")
    args = parser.parse_args(argv)
    if args.action in ("probe","https-probe") and not args.approve_one_call:
        parser.error("외부 전송과 유료 호출 1건을 승인하려면 --approve-one-call 옵션을 사용하세요.")
    try:
        ok = True
        if args.action == "interactive":
            return interactive()
        if args.action == "model-check":
            result = check_model(secret("GEMINI_API_KEY","Gemini API 키 (저장 안 함)  "))
            ok = result["can_generate"]
        elif args.action == "report":
            result = meter_from_env().report(args.month, args.account)
        elif args.action == "check":
            from_env()
            result = {"configuration":"ok","provider_called":False}
        elif args.action == "probe":
            with TemporaryDirectory() as folder:
                result = probe(secret("GEMINI_API_KEY","Gemini API 키 (저장 안 함)  "), Path(folder)/"probe.db", pilot=True)
            ok = result["http"] == 200 and result["elements"] > 0 and result["measured"] == 1
        elif args.action == "https-check":
            if os.environ.get("CL_CREDITS") != "pilot":
                print("https-check는 CL_CREDITS=pilot 설정이 필요합니다.", file=sys.stderr)
                return 2
            result = check_https(Relay(os.environ["CL_RELAY_ORIGIN"], secret("CL_PROBE_TOKEN","중계 이용 코드  ")))
            ok = result["https_ready"]
        else:
            host = os.environ["CL_RELAY_ORIGIN"]
            token = secret("CL_PROBE_TOKEN","중계 이용 코드  ")
            if os.environ.get("CL_CREDITS") == "pilot":
                draft = _PilotProbe(host, token, job=secrets.token_hex(16)).run(sample())
            else:
                draft = Relay(host, token).analyze(sample(),100,100,approved=True)
            ok = (draft.get("version")==1 and draft["label"]["width_mm"]==draft["label"]["height_mm"]==100
                  and isinstance(draft.get("elements"),list) and len(draft["elements"])>0)
            result = {"https_response_valid":ok}
        print(json.dumps(result,ensure_ascii=False,sort_keys=True))
        return 0 if ok else 1
    except Exception:
        print("검사 실패 · 운영 설정, 인증, 네트워크, 사용량을 확인하세요. 자동 재시도하지 않습니다.",file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
