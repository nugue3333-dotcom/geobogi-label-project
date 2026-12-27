"""Operator-only WSGI factory. Requires an external TLS terminator and a private SQLite directory."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http import HTTPStatus
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sqlite3

from PIL import Image

from barcode_label_automation import ai_gemini as provider
from barcode_label_automation.ai_relay import LIMIT, ROUTE

KST = timezone(timedelta(hours=9))


class Meter:
    def __init__(self, db, daily, monthly, total):
        if any(type(n) is not int or not 1 <= n <= 10_000_000 for n in (daily, monthly, total)):
            raise ValueError("positive call limits required")
        self.db = Path(db)
        if not self.db.is_absolute():
            raise ValueError("absolute database path required")
        self.limits = daily, monthly, total
        with closing(sqlite3.connect(self.db)) as con:
            con.execute("CREATE TABLE IF NOT EXISTS usage (account TEXT, period TEXT, calls INTEGER NOT NULL,"
                        " PRIMARY KEY(account, period))")

    def reserve(self, account, at=None):
        day = (at or datetime.now(KST)).astimezone(KST).date().isoformat()
        keys = ((account, day), (account, day[:7]), ("*", day[:7]))
        with closing(sqlite3.connect(self.db, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            for key, limit in zip(keys, self.limits):
                row = con.execute("SELECT calls FROM usage WHERE account=? AND period=?", key).fetchone()
                if row and row[0] >= limit:
                    return False
            con.executemany("INSERT INTO usage VALUES(?,?,1) ON CONFLICT(account,period) "
                            "DO UPDATE SET calls=calls+1", keys)
        return True


def create_service(*, key, clients, meter, generate=None):
    api_key = provider.key_for_call(key)
    generate = generate or provider.call_gemini
    if (not isinstance(clients, dict) or not clients or
        not all(re.fullmatch("[0-9a-f]{64}", digest) and re.fullmatch("[a-z0-9_-]{1,48}", account)
                for digest, account in clients.items())):
        raise ValueError("token digest and pseudonymous account required")

    def execute(env):
        if env.get("PATH_INFO") != ROUTE or env.get("QUERY_STRING"):
            return 404, None
        if env.get("REQUEST_METHOD") != "POST":
            return 405, None
        auth = re.fullmatch(r"Bearer (clt_[A-Za-z0-9_-]{43})", env.get("HTTP_AUTHORIZATION", ""))
        account = clients.get(sha256(auth[1].encode()).hexdigest()) if auth else None
        if not account:
            return 401, None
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
        # Charge once before sending. A timeout may have been processed upstream.
        if not meter.reserve(account):
            return 429, None
        try:
            draft = generate(image, w, h, approved=True, api_key=api_key,
                             model_id=provider.DEFAULT_MODEL, single_request=True)
            if (not isinstance(draft, dict) or draft.get("version") != 1 or
                draft["label"]["width_mm"] != w or draft["label"]["height_mm"] != h
                or not isinstance(draft["elements"], list)):
                return 502, None
            payload = json.dumps(draft, ensure_ascii=False, allow_nan=False).encode()
            if len(payload) > 2_000_000:
                return 502, None
            return 200, payload
        except Exception:
            return 502, None

    def application(environ, start_response):
        try:
            status, body = execute(environ)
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
    return create_service(key=e["GEMINI_API_KEY"], clients=json.loads(e["CL_RELAY_CLIENTS"]),
        meter=Meter(e["CL_RELAY_DB"], int(e["CL_DAILY"]), int(e["CL_MONTHLY"]), int(e["CL_TOTAL_MONTHLY"])))
