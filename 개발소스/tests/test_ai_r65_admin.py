"""Operator commands over the in-process relay, with no external requests."""
import json
from types import SimpleNamespace
from urllib import request

from PIL import Image
import pytest

from scripts import relay_admin as admin
from scripts.relay_credits import CreditBook
from test_ai_r63 import relay  # noqa: F401


@pytest.fixture
def operator(relay, monkeypatch):
    client, meter, _ = relay
    monkeypatch.setenv("CL_CREDITS", "pilot")
    monkeypatch.setenv("CL_RELAY_ORIGIN", client.host)
    monkeypatch.setenv("CL_PROBE_TOKEN", client.token)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(admin.secrets, "token_hex", lambda length: client.job)
    calls = []
    send = request.build_opener().open

    def record(req, timeout):
        calls.append(req)
        return send(req, timeout)

    monkeypatch.setattr(request, "build_opener", lambda *_: SimpleNamespace(open=record))
    return client, meter, calls


def test_https_check_only_authenticates_and_reads_balance(operator, monkeypatch, capsys):
    client, meter, calls = operator
    monkeypatch.setattr(admin, "sample", lambda: pytest.fail("image accessed"))
    for _ in range(2):
        assert admin.main(["https-check"]) == 0
        output = capsys.readouterr()
        assert "무료 체험" in output.err
        assert json.loads(output.out) == dict(https_ready=True, recovery=True, available=3,
                                             images_sent=0, provider_called=False)
        assert client.token not in str(output) and client.host not in str(output)
    assert [r.selector for r in calls] == ["/v2/balance"] * 2
    for req in calls:
        assert req.data == b"" and req.get_header("X-cl-catalog") == "pilot"
        assert not req.get_header("X-cl-job") and not req.get_header("X-image-consent")
    assert meter.report()["calls"] == 0


@pytest.mark.parametrize("mode", ["off", "", "Pilot"])
def test_https_check_requires_pilot(operator, monkeypatch, mode):
    _, _, calls = operator
    monkeypatch.setenv("CL_CREDITS", mode)
    assert admin.main(["https-check"]) == 2 and not calls


@pytest.mark.parametrize("setting,value", [
    ("CL_RELAY_ORIGIN", "http://label.example"), ("CL_PROBE_TOKEN", "PRIVATE"),
])
def test_https_check_invalid_settings_never_sent(operator, monkeypatch, capsys, setting, value):
    client, meter, calls = operator
    monkeypatch.setenv(setting, value)
    assert admin.main(["https-check"]) == 2 and not calls
    assert value not in str(capsys.readouterr())


@pytest.mark.parametrize("change,code", [
    ({"recovery": 1}, 1), ({"recovery": False}, 1), ({"available": 0, "spent": 3}, 1),
    ({"total": 4}, 2), ({"available": True}, 2), ({"held": -1, "spent": 1}, 2),
])
def test_https_check_rejects_unsafe_balance(operator, monkeypatch, capsys, change, code):
    client, meter, calls = operator
    send = request.build_opener().open

    def bad_balance(req, timeout):
        response = send(req, timeout)
        data = json.loads(response.read())
        data.update(change, private="PRIVATE")
        return type(response)(json.dumps(data).encode())

    monkeypatch.setattr(request, "build_opener", lambda *_: SimpleNamespace(open=bad_balance))
    assert admin.main(["https-check"]) == code
    output = capsys.readouterr()
    if code == 1:
        assert not json.loads(output.out)["https_ready"]
    assert "PRIVATE" not in str(output) and client.token not in str(output)
    assert len(calls) == 1 and meter.report()["calls"] == 0


def test_https_probe_requires_approval_and_rejected_login_has_no_job(operator, monkeypatch, capsys):
    client, meter, calls = operator
    with pytest.raises(SystemExit):
        admin.main(["https-probe"])
    assert not calls
    monkeypatch.setenv("CL_PROBE_TOKEN", "clt_" + "z" * 43)
    assert admin.main(["https-probe", "--approve-one-call"]) == 2
    assert [r.selector for r in calls] == ["/v2/balance"]
    assert meter.report()["calls"] == 0 and client.job not in str(capsys.readouterr())


@pytest.mark.parametrize("fault", [
    "none", "label", "arm", "armed_status", "cancel_response", "cancel_request", "final_status", "still_armed",
])
def test_pilot_probe_release_and_job_disclosure(operator, tmp_path, monkeypatch, capsys, fault):
    client, meter, calls = operator
    monkeypatch.setattr(admin, "sample", lambda: Image.new("RGB", (32, 32)))
    send = request.build_opener().open
    attempts = []

    def drop(req, timeout):
        action = req.selector.split("/")[-1]
        attempts.append(action)
        if action == "cancel" and fault == "cancel_request":
            raise TimeoutError("PRIVATE")
        response = send(req, timeout)
        if action == "status":
            action = "final_status" if "cancel" in attempts else "armed_status"
        if action == "cancel":
            action = "cancel_response"
        if action == "final_status" and fault == "still_armed":
            info = json.loads(response.read())
            info.update(state="armed", held=1, available=2)
            return type(response)(json.dumps(info).encode())
        if action == fault:
            raise TimeoutError("PRIVATE")
        return response

    monkeypatch.setattr(request, "build_opener", lambda *_: SimpleNamespace(open=drop))
    assert admin.main(["https-probe", "--approve-one-call"]) == (0 if fault == "none" else 2)
    output = capsys.readouterr()
    if fault == "none":
        assert json.loads(output.out) == dict(https_response_valid=True)
    assert attempts[-2:] == ["cancel", "status"]
    assert attempts.count("label") == meter.report()["calls"] == 1 and "commit" not in attempts
    assert all(req.get_header("X-cl-job") == client.job for req in calls)
    assert (client.job in output.err) == (fault in ("cancel_request", "final_status", "still_armed"))
    assert all(value not in str(output) for value in (client.host, client.token, "PRIVATE", "001234"))
    assert client.job not in output.out
    info = CreditBook(tmp_path/"relay.db").act("c", "status", client.job)
    assert info["state"] == ("armed" if fault == "cancel_request" else "cancelled")
    assert info["spent"] == 0
