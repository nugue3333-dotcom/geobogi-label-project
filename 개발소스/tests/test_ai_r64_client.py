"""Exercise the actual v2 client, WSGI and SQLite restart boundary without an API call."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import secrets
import threading

from PIL import Image
import pytest

from barcode_label_automation import ai_ui
from barcode_label_automation.ai_relay import GeminiUnavailable, Relay
from barcode_label_automation.ai_outbox import Outbox, reconcile
from scripts.relay_credits import CreditBook
from scripts.stage_customer import stage
from test_ai_r63 import relay  # noqa: F401


@pytest.fixture
def ready(relay, tmp_path, monkeypatch):
    client, meter, _ = relay
    client.analyze(Image.new("RGB", (32, 32)), 100, 100, approved=True)
    # Keep the real _settle, execute the worker synchronously for deterministic faults.
    class Immediate:
        def __init__(self, target, **kwargs):
            self.start = target
    monkeypatch.setattr(threading, "Thread", Immediate)
    app = SimpleNamespace(_gemini_session=replace(client, job=""), base_dir=tmp_path,
        _start_background_job=lambda title, work, done: done(work()),
        status_var=SimpleNamespace(set=lambda text: None), after=lambda ms, fn: fn())
    return client, meter, app, Outbox(tmp_path, client)


@pytest.mark.parametrize("lost", ["request", "response"])
def test_resume_after_failure_never_reposts_image(ready, monkeypatch, lost):
    client, meter, app, box = ready
    original = Relay.credits
    installed = []

    def drop(self, action="balance"):
        if action == "commit":
            if lost == "response":
                original(self, action)
            raise GeminiUnavailable("offline")
        return original(self, action)

    def install():
        assert original(client,"status")["state"] == "armed"
        installed.append(True)
        return True

    with monkeypatch.context() as patch:
        patch.setattr(Relay, "credits", drop)
        ai_ui._guarded_apply(app, client, install)
    assert installed == [True] and box.pending() == [(client.job, "commit")]
    assert client.credits()["spent"] == int(lost == "response")
    for _ in range(2):
        info = reconcile(app.base_dir, replace(client, job=""))
        assert info.pop("recovery") is True
        assert "4,900원" in ai_ui._offer_text(info.pop("offers"))
        assert info == dict(total=3, available=2, held=0, spent=1, pending=0)
    assert meter.report()["calls"] == 1 and not box.pending()


def test_cancel_during_second_worker(ready):
    client, meter, app, box = ready
    def run(title, work, done):
        work()
        app._active_background_job = {}
    app._start_background_job = run
    ai_ui._guarded_apply(app, client, lambda: pytest.fail("cancelled"))
    app._active_background_job["release_credit"]()
    assert client.credits("status")["state"] == "cancelled" and not box.pending()


def test_lost_arm_and_cancel_recover_without_install(ready, monkeypatch):
    client, meter, app, box = ready
    original = Relay.credits
    def lost(self, action="balance"):
        if action == "arm":
            original(self, action)
        raise GeminiUnavailable("offline")
    with monkeypatch.context() as patch:
        patch.setattr(Relay, "credits", lost)
        with pytest.raises(GeminiUnavailable):
            ai_ui._guarded_apply(app, client, lambda: pytest.fail("unknown reservation"))
    assert box.pending() == [(client.job, "cancel")]
    assert reconcile(app.base_dir, replace(client, job=""))["available"] == 3
    assert not box.pending() and meter.report()["calls"] == 1


def test_crash_needs_verified_decision_and_never_leaks(ready):
    client, meter, app, box = ready
    def crash():
        raise SystemExit(1)
    with pytest.raises(SystemExit):
        ai_ui._guarded_apply(app, client, crash)
    assert box.pending() == [(client.job, "review")]
    for other in (replace(client, host="https://other.example"),
                  replace(client, token="clt_"+secrets.token_urlsafe(32))):
        assert Outbox(app.base_dir, other).pending() == []
    assert not any(data in box.path.read_bytes() for data in
                   (client.host.encode(), client.token.encode(), b"001234", b"PNG"))
    login = replace(client, job="")
    info = reconcile(app.base_dir, login)
    assert info["pending"] == info["held"] == 1 and info["spent"] == 0
    CreditBook(app.base_dir/"relay.db").resolve("c", client.job, "cancel", verified=True)
    assert reconcile(app.base_dir, login)["pending"] == 0 and not box.pending()


def test_record_write_fails_before_arm(ready):
    client, meter, app, box = ready
    box.path.mkdir()
    with pytest.raises(GeminiUnavailable):
        ai_ui._guarded_apply(app, client, lambda: pytest.fail("disk unavailable"))
    assert client.credits("status")["state"] == "cancelled"


def test_session_change_while_arming(ready):
    client, meter, app, box = ready
    def run(title, work, done):
        work()
        app._gemini_session = None
        done(None)
    app._start_background_job = run
    ai_ui._guarded_apply(app, client, lambda: pytest.fail("signed out"))
    assert client.credits("status")["state"] == "cancelled" and not box.pending()


def test_customer_includes_recovery_only(tmp_path):
    dest = tmp_path/"stage"
    stage(Path(__file__).resolve().parents[1], dest)
    package = dest/"barcode_label_automation"
    assert (package/"ai_outbox.py").exists()
    assert not list(dest.rglob("*.sqlite3")) and not (dest/"scripts").exists()
    assert 'job["release_credit"]()' in (package/"label_designer_app.py").read_text(encoding="utf8")
    assert 'show_credits(self)' in (package/"ai_relay.py").read_text(encoding="utf8")


def test_read_only_offer_format(ready):
    client, meter, _, _ = ready
    offers = client.credits()["offers"]
    assert offers == [[10,4900],[50,19900],[200,49900]]
    for invalid in (None, [], [["10",4900]], [[True,100]], [[-1,100]], [[1,0]]):
        assert ai_ui._offer_text(invalid) == ""
    assert "49,900원" in ai_ui._offer_text(offers)
    assert client.credits()["spent"] == 0 and meter.report()["calls"] == 1


def test_model_metadata_cannot_generate_or_expose_key(monkeypatch):
    from scripts import relay_admin
    from barcode_label_automation import ai_gemini
    from io import BytesIO
    from urllib.error import HTTPError
    import json

    class Response(BytesIO):
        status = 200

    key = "unit-test-only"
    def send(req, timeout):
        assert req.full_url == ai_gemini.ENDPOINT + ai_gemini.DEFAULT_MODEL
        assert req.get_method() == "GET" and req.data is None
        assert key not in req.full_url and req.get_header("X-goog-api-key") == key
        if mode == "error":
            raise HTTPError(req.full_url, 403, key, {}, BytesIO(b"private"))
        model = ai_gemini.DEFAULT_MODEL if mode == "ok" else "other"
        return Response(json.dumps(dict(name="models/"+model, supportedGenerationMethods=["generateContent"])).encode())
    monkeypatch.setattr(ai_gemini.request, "build_opener", lambda *_: SimpleNamespace(open=send))
    for mode in ("ok", "error", "wrong_model"):
        result = relay_admin.check_model(key)
        assert result["can_generate"] == (mode == "ok") and result["images_sent"] == 0
        assert key not in str(result) and "private" not in str(result)


def test_pilot_probe_accounts_and_releases(tmp_path, monkeypatch):
    from scripts import relay_admin
    from barcode_label_automation import ai_gemini

    def generate(im, w, h, **kwargs):
        assert kwargs["single_request"] and im.size == (1600, 1600)
        kwargs["usage"].update(promptTokenCount=4, candidatesTokenCount=2, totalTokenCount=6)
        return dict(version=1,label=dict(width_mm=w,height_mm=h),elements=[dict(type="text",text="test")])
    monkeypatch.setattr(ai_gemini, "call_gemini", generate)
    info = relay_admin.probe("unit-test-only", tmp_path/"probe.db", pilot=True)
    assert info["calls"] == info["measured"] == 1 and info["pilot_released"]


@pytest.mark.parametrize("info", [dict(available=3), dict(available=0, recovery=True)])
def test_preflight_refuses_legacy_or_empty_before_upload(relay, monkeypatch, info):
    client, meter, _ = relay
    monkeypatch.setattr(Relay, "credits", lambda self: info)
    with pytest.raises(GeminiUnavailable, match="전송하지 않았습니다"):
        client.analyze(Image.new("RGB", (32, 32)), 100, 100, approved=True)
    assert meter.report()["calls"] == 0


def test_unknown_job_does_not_block_valid_pending_job(ready):
    client, meter, app, box = ready
    unknown = secrets.token_hex(16)
    box.stage(unknown)
    box.stage(client.job)
    client.credits("arm")
    box.decide(client.job, True)
    result = reconcile(app.base_dir, replace(client, job=""))
    assert result["pending_job"] == unknown and result["spent"] == 1
    assert box.pending() == [(unknown, "review")]
