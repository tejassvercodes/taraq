"""One approved contact, one text per update, and never a second try when the answer is unclear."""

import json
import secrets

import httpx
import pytest
from helpers import ASSIGN, BASE, CANCEL, CANCEL_UNIT, KEYS, START, Drill, digest, number

from backend import fast2sms as f
from backend import texts
from backend.main import create_app
from backend.models import Decision, Dispatch, Incident
from backend.settings import Settings


def config(*numbers, **changes):
    env = dict(
        SMS_PROVIDER=' "fast2sms" ',
        LIVE_SMS=" 'true' ",
        FAST2SMS_API_KEY=secrets.token_hex(),
        SMS_APPROVED_RECIPIENTS=",".join(numbers),
    )
    return Settings({**env, **changes})


def fake(result, calls=None):
    def handle(request):
        if calls is not None:
            calls.append(request)
        if result == "timeout":
            raise httpx.ReadTimeout("mock")
        if result == "malformed":
            return httpx.Response(200, content=b"{")
        if result == "redirect":
            return httpx.Response(307, headers={"Location": "https://example.invalid"})
        return httpx.Response(200, json=result)

    return httpx.MockTransport(handle)


OK = {"return": True, "request_id": "mock"}
TEXT = "TARAQ TRAINING DRILL. No emergency."


@pytest.mark.parametrize(
    "reply,status",
    [
        (OK, "submitted"),
        (dict(OK, message=["SMS will be sent after approval"]), "awaiting_approval"),
        ({"return": False}, "failed"),
        ({"return": True}, "unknown"),
        ("malformed", "unknown"),
        ("timeout", "unknown"),
        ("redirect", "failed"),
        ([], "unknown"),
        ({"return": False, "status_code": 701}, "failed"),
    ],
)
def test_replies(reply, status):
    n = number()
    cfg = config(n)
    calls = []
    assert f.submit(cfg, n, TEXT, fake(reply, calls))[0] == status
    assert len(calls) == 1
    req = calls[0]
    assert str(req.url) == "https://www.fast2sms.com/dev/bulkV2" and req.method == "POST"
    assert secrets.compare_digest(req.headers["authorization"], cfg.fast_key)
    assert req.headers["content-type"] == "application/json"
    assert req.extensions["timeout"]["read"] == 15
    body = json.loads(req.content)
    assert secrets.compare_digest(body.pop("numbers"), n[3:])
    assert body == dict(message=TEXT, route="q")


@pytest.mark.parametrize("code", [411, 412, 413, 414, 416, 427, 428, 998, 999])
def test_errors(code):
    n = number()
    cfg = config(n)
    status, why = f.submit(
        cfg, n, TEXT, fake({"return": False, "status_code": code, "message": cfg.fast_key + n})
    )
    assert status == "failed" and str(code) in why
    assert n not in why and cfg.fast_key not in why


def test_no_default_access():
    calls = []
    n = number()
    assert f.submit(Settings({}), n, TEXT, fake(OK, calls))[0] == "skipped"
    assert f.submit(config(n, LIVE_SMS="false"), n, TEXT, fake(OK, calls))[0] == "skipped"
    assert not calls
    for value in ["112", "108", "", n[3:], "+915" + n[4:], n + "0", n + ","]:
        with pytest.raises(ValueError, match="SMS_APPROVED_RECIPIENTS"):
            config(value)
    for name in ["FAST2SMS_API_KEY", "SMS_PROVIDER", "SMS_MAX_TOTAL", "SMS_MAX_PER_INCIDENT"]:
        with pytest.raises(ValueError, match=name):
            config(n, **{name: "" if name == "FAST2SMS_API_KEY" else "invalid"})


def service(path, cfg):
    return create_app(path / "outbox.sqlite", KEYS, lambda: BASE, cfg, workers=False).state.store


def activate(store, n, iid="D1", trigger="manual_sos"):
    body = dict(
        START,
        incident_id=iid,
        trigger_id=iid,
        trigger=trigger,
        sms_consent=True,
        contact_digest=digest(n),
    )
    store.write("vehicle", iid, "create", Incident(**body))


@pytest.mark.parametrize("mode", ["timeout", "crash", "submitted"])
def test_restart(tmp_path, mode):
    n = number()
    cfg = config(n)
    s = service(tmp_path, cfg)
    calls = []
    activate(s, n)
    if mode == "crash":
        assert texts.reserve(s)
    else:
        texts.send_next(s, fake("timeout" if mode == "timeout" else OK, calls))
    s = service(tmp_path, cfg)
    texts.recover(s)
    activate(s, n)
    texts.send_next(s, fake(OK, calls))
    assert len(calls) == (0 if mode == "crash" else 1)
    detail = s.snapshot("vehicle", "D1")["sms_detail"]
    assert detail["status"] == ("submitted" if mode == "submitted" else "unknown")
    assert len(detail["masked"]) == 4 and detail["masked"].endswith(n[-2:])


@pytest.mark.parametrize(
    "cause", ["unapproved", "withdrawn", "outdated", "limit", "total", "cancel_countdown", "live_off"]
)
def test_holds(tmp_path, cause):
    n = number()
    cfg = config(
        n,
        SMS_MAX_PER_INCIDENT="0" if cause == "limit" else "3",
        SMS_MAX_TOTAL="0" if cause == "total" else "10",
        LIVE_SMS=str(cause != "live_off"),
    )
    s = service(tmp_path, cfg)
    activate(
        s,
        number() if cause == "unapproved" else n,
        trigger="simulated_impact" if cause == "cancel_countdown" else "manual_sos",
    )
    if cause == "withdrawn":
        texts.withdraw(s, "D1")
    if cause == "outdated":
        s.write("dispatcher", "D1", "dispatch", Dispatch(**ASSIGN))
    if cause == "cancel_countdown":
        s.write("vehicle", "D1", "decision", Decision(**CANCEL))
    calls = []
    texts.send_next(s, fake(OK, calls))
    assert not calls
    if cause != "cancel_countdown":
        assert s.snapshot("coordinator", "D1")["messages"][0]["status"] == "skipped"


def test_two_cases_and_dispatch_replay(tmp_path):
    a, b = number(), number()
    s = service(tmp_path, config(a, b))
    calls = []
    for iid, n in [("A", a), ("B", b)]:
        activate(s, n, iid)
        texts.send_next(s, fake(OK, calls))
        for event in (ASSIGN, CANCEL_UNIT):
            for _ in range(2):
                s.write("dispatcher", iid, "dispatch", Dispatch(**dict(event, unit_id="Unit-" + iid)))
                texts.send_next(s, fake(OK, calls))
        state = json.dumps(s.snapshot("coordinator", iid))
        assert n not in state and n[3:] not in state
    assert len(calls) == 6
    messages = [json.loads(req.content) for req in calls]
    assert messages[0]["numbers"] != messages[3]["numbers"]
    assert messages[0]["message"] != messages[3]["message"]
    for i, m in enumerate(messages):
        t = m["message"]
        assert t.startswith("TARAQ TRAINING DRILL") and len(t) <= 160 and t.isascii()
        if i % 3 == 2:
            assert "cancelled. Replacement not confirmed" in t and "Unit-" in t


def test_gsm_and_length():
    case = dict(
        incident_id="abcdefghi",
        location=dict(landmark="ü" * 40 + "place" * 50, direction="north-east" * 4, road="NH-16" * 4),
    )
    for kind in ("alert", "assigned", "cancelled"):
        msg = f.render(case, kind, "x" * 96)
        assert len(msg) <= 160 and msg.isascii()


def test_each_update_is_sent_once_and_overtaken_ones_are_skipped(tmp_path):
    drill = Drill(tmp_path, trigger="manual_sos")
    drill.work()
    drill.dispatch(ASSIGN)
    drill.dispatch(CANCEL_UNIT)
    for _ in range(4):
        drill.work()
    messages = drill.view()["messages"]
    assert [(m["seq"], m["status"]) for m in messages] == [(0, "simulated"), (1, "skipped"), (2, "simulated")]
    assert "unit U1 cancelled" in messages[2]["text"]


def test_nobody_is_texted_without_a_contact_and_consent(tmp_path):
    for name, change in {
        "No contact saved": dict(contact_digest=None),
        "No consent": dict(sms_consent=False),
    }.items():
        folder = tmp_path / name
        folder.mkdir()
        drill = Drill(folder, trigger="manual_sos", **change)
        drill.work()
        detail = drill.view("vehicle")["sms_detail"]
        assert detail["status"] == "skipped" and detail["reason"].startswith(name)


def test_an_interrupted_text_from_the_check_tool_is_closed_too(tmp_path):
    drill = Drill(tmp_path)
    with drill.store.transaction(True) as db:
        db.execute("INSERT INTO jobs VALUES('t','tool-1','SMS',0,1,'sending',1)")
    texts.recover(drill.store)
    assert drill.rows("SELECT status FROM jobs") == [("unknown",)]
