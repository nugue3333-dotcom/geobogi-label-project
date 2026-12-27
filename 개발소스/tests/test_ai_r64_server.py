"""Offline R6.4 pilot credit tests. No real provider, credentials or payment."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
import secrets
import sys
from uuid import uuid4

import pytest

from scripts.relay_credits import CreditBook, Refused, TTL, main
from scripts.relay_service import create_service


def prepare(book, account="a", state="armed"):
    job = uuid4().hex
    for action in ("hold", "ready", "arm"):
        if book.act(account, action, job).get("state", "held") == state:
            return job
    raise AssertionError(state)


@pytest.mark.parametrize("action,target,spent", [("commit","used",1), ("cancel","cancelled",0)])
def test_armed_survives_restart_and_remains_held(tmp_path, action, target, spent):
    db = tmp_path / "credits.db"
    book = CreditBook(db, lambda: 100)
    job = prepare(book, state="ready")
    prepare(book, state="held")
    expired = prepare(book, state="ready")
    book.clock = lambda: 110
    assert book.act("a","arm",job)["state"] == "armed"
    later = CreditBook(db, lambda: 110 + 3*TTL)
    assert later.act("a","arm",job) == dict(state="armed",total=3,held=1,spent=0,available=2)
    assert later.unresolved("a") == [dict(job=job, age_seconds=3*TTL)]
    assert later.act("a","status",expired)["state"] == "expired"
    with pytest.raises(Refused):
        later.act("a","arm",expired)
    for _ in range(2):
        assert later.act("a",action,job) == dict(state=target,total=3,held=0,spent=spent,available=3-spent)
    assert later.unresolved("a") == []
    with pytest.raises(Refused):
        later.act("a","arm",job)


def test_arm_protocol_restricted_to_pilot_owner_and_ready(tmp_path):
    token = "clt_" + secrets.token_urlsafe(32)
    clients = {sha256(token.encode()).hexdigest(): "a"}
    book = CreditBook(tmp_path / "credits.db")
    app = create_service(key="test-key", clients=clients, meter=None, credits=book)
    legacy = create_service(key="test-key", clients=clients, meter=None)
    job = prepare(book, state="ready")

    def call(route="arm", service=app, **changes):
        env = dict(PATH_INFO="/v2/"+route, REQUEST_METHOD="POST", CONTENT_LENGTH="0",
                   HTTP_AUTHORIZATION="Bearer "+token, HTTP_X_CL_JOB=job)
        env["wsgi.input"] = BytesIO()
        env.update(changes)
        status = []
        body = b"".join(service(env, lambda s,h: status.append(int(s[:3]))))
        return status[0], json.loads(body)

    assert call(service=legacy)[0] == 404
    for route in ("unresolved", "resolve", "hold", "ready", "grant"):
        assert call(route)[0] == 404
    assert call(HTTP_AUTHORIZATION="")[0] == 401
    assert call(REQUEST_METHOD="GET")[0] == 405
    assert call(QUERY_STRING="job=123")[0] == 404
    assert call(CONTENT_LENGTH="1")[0] == 400
    assert call(HTTP_TRANSFER_ENCODING="chunked")[0] == 400
    assert call(HTTP_X_CL_JOB="")[0] == 400
    foreign = prepare(book,"b","ready")
    assert call(HTTP_X_CL_JOB=foreign)[0] == 404
    assert call("status",service=legacy)[0] == 404
    assert call("status",HTTP_AUTHORIZATION="")[0] == 401
    assert call("status",CONTENT_LENGTH="1")[0] == 400
    assert call("status",HTTP_X_CL_JOB="invalid")[0] == 400
    assert call("status",HTTP_X_CL_JOB=foreign) == call("status",HTTP_X_CL_JOB=uuid4().hex) == (
        404, {"error":"request_failed"})
    assert call(HTTP_X_CL_JOB=prepare(book,state="held"))[0] == 409
    assert not book.unresolved("a")
    balance = dict(total=3,available=1,held=2,spent=0)
    assert call("status") == (200, dict(state="ready", **balance))
    assert call() == call() == (200, dict(state="armed", **balance))
    assert call("status") == (200, dict(state="armed", **balance))
    assert call("balance") == (200, balance)
    book.resolve("a",job,"commit",verified=True)
    assert call("status") == call("commit") == (200, dict(state="used",total=3,available=1,held=1,spent=1))


@pytest.mark.parametrize("decision,target", [("commit","used"), ("cancel","cancelled")])
def test_operator_cli_scope_and_replay(tmp_path, monkeypatch, capsys, decision, target):
    db = tmp_path / "credits.db"
    book = CreditBook(db)
    job = prepare(book)
    ready = prepare(book, state="ready")
    foreign = prepare(book, "b")
    orphan = prepare(book, "x")
    monkeypatch.setenv("CL_RELAY_DB", str(db))
    monkeypatch.setenv("CL_RELAY_CLIENTS", json.dumps({"a"*64:"a","b"*64:"b"}))
    monkeypatch.setenv("CL_CREDITS", "pilot")

    def run(*args, refused=False):
        monkeypatch.setattr(sys, "argv", ["relay_credits", *args])
        if refused:
            with pytest.raises(SystemExit) as error:
                main()
            assert error.value.code == 2
            output = capsys.readouterr()
            assert output.out == "" and job not in output.err
            return
        main()
        return json.loads(capsys.readouterr().out)

    items = run("unresolved", "a")
    assert len(items) == 1 and set(items[0]) == {"job", "age_seconds"}
    assert items[0]["job"] == job and items[0]["age_seconds"] >= 0
    run("unresolved", "x", refused=True)
    args = ["--decision", decision, "--job"]
    run("resolve", "a", *args, job, refused=True)
    for account, invalid in (("a", ready), ("a", foreign), ("x", orphan)):
        run("resolve", account, *args, invalid, "--verified", refused=True)
    book.act("a", decision, ready)  # Legacy final states must not qualify for manual replay.
    run("resolve", "a", *args, ready, "--verified", refused=True)
    monkeypatch.setenv("CL_CREDITS", "off")
    run("resolve", "a", *args, job, "--verified", refused=True)
    monkeypatch.setenv("CL_CREDITS", "pilot")
    assert book.act("a")["held"] == 1
    for _ in range(2):
        result = run("resolve", "a", *args, job, "--verified")
        assert result["state"] == target and result["spent"] == (2 if decision == "commit" else 0)
    other = "commit" if decision == "cancel" else "cancel"
    run("resolve", "a", "--decision", other, "--job", job, "--verified", refused=True)
    assert run("unresolved", "a") == []
    assert book.act("a","status",job) == result
    assert book.act("b")["held"] == book.act("x")["held"] == 1


def test_operator_and_client_conflict_is_atomic(tmp_path):
    book = CreditBook(tmp_path / "credits.db")
    job = prepare(book)

    def attempt(fn):
        try:
            return fn()["state"]
        except Refused as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(attempt, [lambda: book.resolve("a",job,"cancel",verified=True),
                                          lambda: book.act("a","commit",job)]))
    assert outcomes in (["cancelled",409], [409,"used"])
    spent = int("used" in outcomes)
    assert book.act("a") == dict(total=3,available=3-spent,held=0,spent=spent)
