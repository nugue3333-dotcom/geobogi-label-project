"""Operator-only WSGI factory. Requires an external TLS terminator and a private SQLite directory."""
from hashlib import sha256
from http import HTTPStatus
from io import BytesIO
import json
import os
import re

from PIL import Image

from barcode_label_automation import ai_gemini as provider
from barcode_label_automation.ai_relay import LIMIT, ROUTE

from .relay_cost import MODEL, Meter
from .relay_credits import CreditBook, Refused, PACKS


def create_service(*, key, clients, meter, generate=None, diagnostic=None, credits=None):
    api_key = provider.key_for_call(key)
    if provider.DEFAULT_MODEL != MODEL:
        raise ValueError("model price must be reviewed before switching models")
    if (not isinstance(clients, dict) or not clients or
        not all(re.fullmatch("[0-9a-f]{64}", digest) and re.fullmatch("[a-z0-9_-]{1,48}", account)
                for digest, account in clients.items())):
        raise ValueError("token digest and pseudonymous account required")

    def execute(env):
        path = env.get("PATH_INFO")
        permitted = ("/v2/label","/v2/balance","/v2/arm","/v2/status","/v2/commit","/v2/cancel") if credits else (ROUTE,)
        if path not in permitted or env.get("QUERY_STRING"):
            return 404, None
        if env.get("REQUEST_METHOD") != "POST":
            return 405, None
        auth = re.fullmatch(r"Bearer (clt_[A-Za-z0-9_-]{43})", env.get("HTTP_AUTHORIZATION", ""))
        account = clients.get(sha256(auth[1].encode()).hexdigest()) if auth else None
        if not account:
            return 401, None
        job = env.get("HTTP_X_CL_JOB", "")
        if credits and path != "/v2/label":
            if env.get("CONTENT_LENGTH","") not in ("", "0") or env.get("HTTP_TRANSFER_ENCODING"):
                return 400, None
            result = credits.act(account, path.split("/")[-1], job)
            if path == "/v2/balance" and env.get("HTTP_X_CL_CATALOG") == "pilot":
                result["recovery"] = True
                result["offers"] = [[units, price] for units, price in PACKS.values() if price > 0]
            return 200, json.dumps(result).encode()
        if env.get("HTTP_X_IMAGE_CONSENT") != "yes":
            return 403, None
        if env.get("CONTENT_TYPE") != "image/png":
            return 415, None
        try:
            size = int(env["CONTENT_LENGTH"])
            w, h = float(env["HTTP_X_LABEL_WIDTH"]), float(env["HTTP_X_LABEL_HEIGHT"])
            if not (1 <= size <= LIMIT):
                return 413, None
            if not (1 <= w <= 300 and 1 <= h <= 300):
                return 400, None
            data = env["wsgi.input"].read(size)
            if len(data) != size:
                return 400, None
            with Image.open(BytesIO(data), formats=["PNG"]) as src:
                if max(src.size) > 3200 or src.n_frames != 1 or src.mode != "RGB":
                    return 400, None
                image = src.convert("RGB")
                image.info.clear()
        except (ValueError, KeyError, TypeError, OSError, SyntaxError, Image.DecompressionBombError):
            return 400, None
        if not credits:
            return generate_once(account,image,w,h)
        credits.act(account,"hold",job)
        ready = False
        try:
            status, body = generate_once(account,image,w,h)
            if status == 200:
                credits.act(account,"ready",job)
                ready = True
            return status, body
        finally:
            if not ready:
                credits.act(account,"cancel",job)

    def generate_once(account,image,w,h):
        # Server costs are independent of the user's later decision to apply the draft.
        ticket = meter.reserve(account)
        if not ticket:
            return 429, None
        counts = {}
        success = False
        try:
            args = dict(approved=True, api_key=api_key, model_id=MODEL, single_request=True)
            if generate is None:
                draft = provider.call_gemini(image, w, h, usage=counts, **args)
            else:
                draft = generate(image, w, h, **args)
            if (not isinstance(draft, dict) or draft.get("version") != 1 or
                draft["label"]["width_mm"] != w or draft["label"]["height_mm"] != h
                or not isinstance(draft["elements"], list) or (credits and not draft["elements"])):
                return 502, None
            payload = json.dumps(draft, ensure_ascii=False, allow_nan=False).encode()
            if len(payload) > 2_000_000:
                return 502, None
            success = True
            return 200, payload
        except provider.GeminiUnavailable as exc:
            if diagnostic is not None:
                status = getattr(exc,"http_status",None)
                if type(status) is int and 400 <= status < 600:
                    diagnostic["provider_http"] = status
            return 502, None
        except Exception:
            return 502, None
        finally:
            # A failed write leaves the pending reservation in place and returns 503.
            meter.settle(ticket, counts, success)

    def application(environ, start_response):
        try:
            status, body = execute(environ)
        except Refused as exc:
            status, body = exc.status, None
        except Exception:
            status, body = 503, None
        body = body or b'{"error":"request_failed"}'
        start_response(f"{status} {HTTPStatus(status).phrase}", [
            ("Content-Type","application/json"),("Content-Length",str(len(body))),
            ("Cache-Control","no-store")])
        return [body]
    return application


def from_env():
    """No default account, database, credentials or quota. Configure on the server only."""
    e = os.environ
    mode = e.get("CL_CREDITS","off")
    if mode not in ("off","pilot"):
        raise ValueError("invalid credit mode")
    return create_service(credits=CreditBook(e["CL_RELAY_DB"]) if mode=="pilot" else None, key=e["GEMINI_API_KEY"], clients=json.loads(e["CL_RELAY_CLIENTS"]),
        meter=meter_from_env())


def meter_from_env():
    e = os.environ
    return Meter(e["CL_RELAY_DB"], int(e["CL_DAILY"]), int(e["CL_MONTHLY"]), int(e["CL_TOTAL_MONTHLY"]),
                 budget=e["CL_BUDGET_USD"], hold=e.get("CL_HOLD_USD", "0.05"))
