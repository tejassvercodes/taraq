import sqlite3
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.config import ROLES

KEYS = {role: "token-" + role for role in ROLES}
BASE = 1800000000
STAMP = datetime.fromtimestamp(BASE, timezone.utc).isoformat()
START = dict(incident_id="D1", trigger_id="impact1", event_id="first", source_id="sim",
             occurred_at=STAMP, mode="training", trigger="simulated_impact",
             location=dict(status="landmark_only", landmark="Manguli"))
PATH = "/incidents/D1"
ASSIGN = dict(event_id="a", kind="unit_assigned", dispatch_sequence=1,
              location_revision=1, occurred_at=STAMP, unit_id="U1")
CANCEL = dict(event_id="stop", decision="cancel_confirmed", activation_revision=1, channel="touch")


def auth(role="vehicle"):
    return {"Authorization": "Bearer " + KEYS[role]}


@pytest.fixture
def env(tmp_path):
    now = [BASE]
    factory = lambda: create_app(tmp_path / "service.sqlite", KEYS, lambda: now[0])
    with TestClient(factory()) as client:
        client.headers.update(auth())
        yield client, now, factory


def test_cancel_before_deadline(env):
    client, now, _ = env
    receipt = client.post("/incidents", json=START).json()
    assert receipt["activation_state"] == "countdown"
    now[0] += 34.999
    assert client.post(PATH + "/decision", json=CANCEL).json()["activation_state"] == "cancelled"
    now[0] += 90
    client.app.state.store.tick()
    assert client.get(PATH).json()["call"] is None
    assert client.post("/incidents", json=START).json() == receipt
    assert client.post("/incidents", json=dict(START, incident_id="D2")).status_code == 409


def test_expiry_and_review(env):
    client, now, _ = env
    client.post("/incidents", json=START)
    now[0] += 35
    result = client.post(PATH + "/decision", json=CANCEL).json()
    assert result["activation_state"] == "active" and result["call"]["status"] == "held"
    assert "late_cancellation_review" in client.get(PATH, headers=auth("supervisor")).json()["flags"]


def test_help_and_voice(env):
    client, now, _ = env
    client.post("/incidents", json=START)
    assert client.post(PATH + "/decision", json=dict(CANCEL, channel="voice")).status_code == 422
    now[0] += 8
    help_now = dict(CANCEL, decision="help_now")
    result = client.post(PATH + "/decision", json=help_now).json()
    assert result["call"]["status"] == "queued"
    assert client.post(PATH + "/decision", json=CANCEL).status_code == 409
    now[0] += 40
    client.app.state.store.tick()
    assert client.post(PATH + "/decision", json=help_now).json() == result


def test_recovery(env):
    client, now, factory = env
    client.post("/incidents", json=START)
    now[0] += 35
    with TestClient(factory()) as other:
        assert other.get(PATH, headers=auth()).json()["activation_state"] == "active"
        now[0] += 61
        other.app.state.store.tick()
        state = other.get("/incidents", headers=auth("coordinator")).json()[0]
        assert state["check"] == "escalated" and "unowned" in state["flags"]
        events = other.get(PATH + "/events", headers=auth("supervisor")).json()
        assert [e["kind"] for e in events].count("incident_activated") == 1
        assert events[1]["links"]["trigger"] == "first"


def test_authority_and_replay(env):
    c, _, _ = env
    assert c.get(PATH, headers={"Authorization": ""}).status_code == 401
    c.post("/incidents", json=dict(START, trigger="manual_sos"))
    assert c.post(PATH + "/dispatch", json=ASSIGN, headers=auth("hospital")).status_code == 403
    c.post(PATH + "/hospital", json=dict(event_id="h", readiness="ready"), headers=auth("hospital"))
    assert c.get(PATH).json()["assignment"] == "unconfirmed"
    send = lambda event: c.post(PATH + "/dispatch", json=event, headers=auth("dispatcher"))
    assert send(ASSIGN).json()["assignment"] == "verified"
    stop = dict(ASSIGN, event_id="b", kind="unit_cancelled", supersedes="a", dispatch_sequence=2)
    assert send(dict(stop, unit_id="U2")).status_code == 409
    assert send(stop).json()["assignment"] == "cancelled"
    assert send(ASSIGN).status_code == 200
    assert c.get(PATH).json()["assignment"] == "cancelled"
    assert send(dict(ASSIGN,event_id="replay")).status_code == 409
    assert "unit" not in c.get(PATH, headers=auth("hospital")).json()


def test_websocket_and_clock(env):
    c, now, _ = env
    c.post("/incidents", json=START)
    with c.websocket_connect(PATH + "/updates") as ws:
        ws.send_text(KEYS["vehicle"])
        assert ws.receive_json()["activation_state"] == "countdown"
        now[0] += 35
        assert ws.receive_json()["activation_state"] == "active"


def test_concurrent_timeout(env):
    c, now, _ = env
    c.post("/incidents", json=START)
    now[0] += 35
    db = c.app.state.store
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda _: db.tick(), range(12)))
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1


def test_geo_and_closure(env):
    c, _, _ = env
    c.post("/incidents", json=dict(START, trigger="manual_sos"))
    c.post(PATH + "/dispatch", json=ASSIGN, headers=auth("dispatcher"))
    def act(route, **body):
        return c.post(PATH + "/" + route, headers=auth("coordinator"), json=body)
    act("follow-up",event_id="take",action="accept")
    updated = act("location",event_id="geo",location={"revision":2},reason="position disputed")
    assert updated.json()["assignment"] == "disputed"
    assert act("follow-up",event_id="end",action="close",reason="exercise complete").json()["activation_state"]=="closed"
    assert c.post(PATH+"/decision",json=CANCEL).status_code == 409
