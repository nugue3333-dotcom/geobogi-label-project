"""Private Gunicorn HTTPS service with a fake provider. No external network required."""
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from importlib.util import find_spec
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib import request
from uuid import uuid4

import pytest
from barcode_label_automation.ai_relay import Relay, GeminiUnavailable
from scripts import relay_admin, relay_pilot
from scripts.relay_cost import Meter

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux pilot server")
ROOT = Path(__file__).resolve().parents[1]


def env_for(folder, token):
    folder.chmod(0o700)
    return dict(CL_RELAY_DB=str(folder/"pilot.db"), CL_CREDITS="pilot", CL_DAILY="2", CL_MONTHLY="5",
                CL_TOTAL_MONTHLY="10", CL_BUDGET_USD="1", GEMINI_API_KEY="synthetic-only",
                CL_RELAY_CLIENTS=json.dumps({sha256(token.encode()).hexdigest():"tester"}),
                CL_TLS_CERT=str(folder/"server.crt"), CL_TLS_KEY=str(folder/"private.key"))


def test_config_never_downgrades_or_prints_secrets(tmp_path, monkeypatch, capsys):
    env = env_for(tmp_path, "test")
    for key, val in env.items():
        monkeypatch.setenv(key, val)
    proxy = ["check", "--behind-proxy"]
    assert relay_pilot.main(["check"]) == 2
    assert relay_pilot.main(proxy + ["--port", "0"]) == 2
    assert relay_pilot.main(proxy) == 0
    assert json.loads(capsys.readouterr().out) == dict(
        listen="127.0.0.1:8443", tls=False, pilot=True, provider_called=False)
    db = Path(env["CL_RELAY_DB"])
    assert db.stat().st_mode & 0o077 == 0
    db.chmod(0o644)
    assert relay_pilot.main(proxy) == 2
    db.chmod(0o600)
    with monkeypatch.context() as bad:
        bad.setenv("CL_CREDITS","off")
        assert relay_pilot.main(proxy) == 2
    with monkeypatch.context() as bad:
        bad.setenv("GUNICORN_CMD_ARGS","--bind=0.0.0.0:8080")
        assert relay_pilot.main(proxy) == 2
    tmp_path.chmod(0o755)
    assert relay_pilot.main(proxy) == 2
    tmp_path.chmod(0o700)
    assert "synthetic-only" not in str(capsys.readouterr())


def certificate(env):
    subprocess.run(["openssl", "req", "-newkey", "rsa:2048", "-nodes", "-x509", "-days", "1",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                    "-keyout", env["CL_TLS_KEY"], "-out", env["CL_TLS_CERT"]],
                   check=True, capture_output=True)
    Path(env["CL_TLS_KEY"]).chmod(0o600)


FAKE = """
from scripts import relay_pilot
from barcode_label_automation import ai_gemini
import sys

def fake(image, w, h, **kwargs):
    assert image.size == (1600, 1600) and kwargs["single_request"] and kwargs["approved"]
    kwargs["usage"].update(promptTokenCount=4, candidatesTokenCount=2, totalTokenCount=6)
    return dict(version=1, label=dict(width_mm=w, height_mm=h),
                elements=[dict(type="text", text="0001", x=1, y=1, width=10, height=4)])

ai_gemini.call_gemini = fake
sys.exit(relay_pilot.main())
"""


def local_endpoint(cert, port):
    build = request.build_opener
    context = ssl.create_default_context(cafile=cert)
    def opener(redirect):
        local = build(request.ProxyHandler({}), request.HTTPSHandler(context=context), redirect)
        def send(req, timeout):
            assert req.full_url.startswith("https://pilot.example/v2/")
            req.full_url = "https://localhost:" + str(port) + req.selector
            return local.open(req, timeout=timeout)
        return SimpleNamespace(open=send)
    return opener


@contextmanager
def fake_relay(env, token, monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    child = {k: os.environ[k] for k in ("PATH","PYTHONPATH","HOME","LANG") if k in os.environ}
    with subprocess.Popen([sys.executable,"-B","-c",FAKE,"serve","--port",str(port)],
                          cwd=ROOT, env={**child, **env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        monkeypatch.setattr(request, "build_opener", local_endpoint(env["CL_TLS_CERT"],port))
        client = Relay("https://pilot.example",token)
        try:
            for _ in range(100):
                if p.poll() is not None:
                    raise AssertionError("test server exited")
                try:
                    if client.credits().get("recovery"):
                        break
                except GeminiUnavailable:
                    time.sleep(.1)
            else:
                pytest.fail("local TLS not ready")
            yield client
        finally:
            if p.poll() is None:
                p.terminate()
            log = b"".join(p.communicate(timeout=15))
            assert token.encode() not in log and b"synthetic-only" not in log


@pytest.mark.skipif(not (shutil.which("openssl") and find_spec("gunicorn")), reason="Gunicorn and OpenSSL")
def test_real_tls_all_routes_and_restart(tmp_path, monkeypatch):
    token = "clt_" + secrets.token_urlsafe(32)
    env = env_for(tmp_path, token)
    certificate(env)
    with monkeypatch.context() as patch, fake_relay(env,token,patch) as login:
        meter = Meter(tmp_path/"pilot.db",2,5,10,budget="1")
        patch.setenv("CL_RELAY_ORIGIN",login.host)
        patch.setenv("CL_PROBE_TOKEN",token)
        patch.setenv("CL_CREDITS","pilot")
        assert relay_admin.main(["https-check"]) == 0
        assert meter.report()["calls"] == 0
        assert relay_admin.main(["https-probe","--approve-one-call"]) == 0
        assert login.credits()["available"] == 3
        session = replace(login, job=uuid4().hex)
        draft = session.analyze(relay_admin.sample(),100,100,approved=True)
        assert draft["elements"][0]["text"] == "0001"
        assert session.credits("arm")["held"] == 1
    with monkeypatch.context() as patch, fake_relay(env,token,patch) as login:
        assert session.credits("status")["state"] == "armed"
        assert session.credits("commit")["spent"] == session.credits("commit")["spent"] == 1
        assert login.credits()["available"] == 2
        assert meter.report()["calls"] == 2
