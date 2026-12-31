"""Countdown, activation, ownership and closing."""

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from helpers import ASSIGN, CANCEL, CANCEL_UNIT, KEYS, PATH, SOS, START, auth

from backend.main import create_app


def test_im_safe_just_before_the_deadline_cancels(client, now):
    receipt = client.post("/incidents", json=START).json()
    assert receipt["activation_state"] == "countdown"
    now[0] += 34.999
    assert client.post(PATH + "/decision", json=CANCEL).json()["activation_state"] == "cancelled"
    now[0] += 90
    client.app.state.store.tick()
    assert client.get(PATH).json()["call"] is None
    assert client.post("/incidents", json=START).json() == receipt
    assert client.post("/incidents", json=dict(START, incident_id="D2")).status_code == 409


def test_im_safe_at_the_deadline_goes_to_review(client, now, read):
    client.post("/incidents", json=START)
    now[0] += 35
    result = client.post(PATH + "/decision", json=CANCEL).json()
    assert result["activation_state"] == "active" and result["call"]["status"] == "held"
    assert "late_cancellation_review" in read("supervisor")["flags"]


def test_help_now_skips_the_wait_and_voice_cancel_needs_two_turns(client, now):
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


def test_a_restarted_server_activates_an_overdue_alert(client, now, tmp_path):
    client.post("/incidents", json=START)
    now[0] += 35
    restarted = create_app(tmp_path / "service.sqlite", KEYS, lambda: now[0], workers=False)
    with TestClient(restarted, headers=auth()) as other:
        assert other.get(PATH, headers=auth()).json()["activation_state"] == "active"
        now[0] += 61
        restarted.state.store.tick()
        state = other.get("/incidents", headers=auth("coordinator")).json()[0]
        assert state["check"] == "escalated" and "unowned" in state["flags"]
        events = other.get(PATH + "/events", headers=auth("supervisor")).json()
        assert [event["kind"] for event in events].count("incident_activated") == 1
        assert events[1]["links"]["trigger"] == "first"


def test_only_the_dispatcher_confirms_and_repeats_change_nothing(client, post, read):
    assert client.get(PATH, headers={"Authorization": ""}).status_code == 401
    client.post("/incidents", json=SOS)
    assert post("hospital", "dispatch", **ASSIGN).status_code == 403
    post("hospital", "hospital", event_id="h", readiness="ready")
    assert read("vehicle")["assignment"] == "unconfirmed"
    assert post("dispatcher", "dispatch", **ASSIGN).json()["assignment"] == "verified"
    assert post("dispatcher", "dispatch", **dict(CANCEL_UNIT, unit_id="U2")).status_code == 409
    assert post("dispatcher", "dispatch", **CANCEL_UNIT).json()["assignment"] == "cancelled"
    assert post("dispatcher", "dispatch", **ASSIGN).status_code == 200
    assert read("vehicle")["assignment"] == "cancelled"
    assert post("dispatcher", "dispatch", **dict(ASSIGN, event_id="replay")).status_code == 409
    assert "unit" not in read("hospital")


def test_only_one_timer_activates_an_incident(client, now):
    client.post("/incidents", json=START)
    now[0] += 35
    store = client.app.state.store
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda _: store.tick(), range(12)))
    with store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1


def test_a_corrected_location_disputes_the_unit_and_closing_is_final(client, post):
    client.post("/incidents", json=SOS)
    post("dispatcher", "dispatch", **ASSIGN)
    post("coordinator", "follow-up", event_id="take", action="accept", name="Asha")
    moved = post("coordinator", "location", event_id="geo", location={"revision": 2}, reason="wrong place")
    assert moved.json()["assignment"] == "disputed"
    closed = post("coordinator", "follow-up", event_id="end", action="close", reason="exercise complete")
    assert closed.json()["activation_state"] == "closed"
    assert client.post(PATH + "/decision", json=CANCEL).status_code == 409


def test_the_live_page_follows_the_countdown(tmp_path, now):
    app = create_app(tmp_path / "live.sqlite", KEYS, lambda: now[0])
    with TestClient(app, headers=auth()) as client:
        client.post("/incidents", json=START)
        with client.websocket_connect(PATH + "/updates") as page:
            page.send_text(KEYS["vehicle"])
            assert page.receive_json()["activation_state"] == "countdown"
            now[0] += 35
            assert page.receive_json()["activation_state"] == "active"
