"""Desks see a change at once, and one slow call never holds up another."""

import time

from fastapi.testclient import TestClient
from helpers import KEYS, PATH, SOS, START, auth, live_calls

from backend import dialler
from backend.main import create_app


def until(check, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def test_an_update_reaches_the_page_within_a_tenth_of_a_second(client, post):
    client.post("/incidents", json=SOS)
    with client.websocket_connect(PATH + "/updates") as page:
        page.send_text(KEYS["coordinator"])
        page.receive_json()
        for turn in range(3):
            began = time.monotonic()
            post("hospital", "hospital", event_id=f"h{turn}", readiness="ready")
            assert page.receive_json()["version"]
            assert time.monotonic() - began < 0.1


def test_a_quiet_page_hardly_reads_the_database(client, monkeypatch):
    client.post("/incidents", json=SOS)
    store, reads = client.app.state.store, []
    read = store.snapshot
    monkeypatch.setattr(store, "snapshot", lambda *a: reads.append(a) or read(*a))
    with client.websocket_connect(PATH + "/updates") as page:
        page.send_text(KEYS["coordinator"])
        page.receive_json()
        time.sleep(2)
        assert len(reads) == 1


def test_a_slow_results_lookup_does_not_delay_the_next_call(tmp_path, monkeypatch):
    monkeypatch.setattr(dialler, "submit_call", lambda *a: ("submitted", "attempt"))
    monkeypatch.setattr(dialler, "interactions", lambda *a: time.sleep(3))
    app = create_app(tmp_path / "slow.sqlite", KEYS, settings=live_calls())
    from datetime import datetime, timezone

    fresh = dict(SOS, occurred_at=datetime.now(timezone.utc).isoformat())
    with TestClient(app, headers=auth()) as client:

        def call(name):
            body = dict(fresh, incident_id=name, trigger_id=name)
            client.post("/incidents", json=body)
            url = "/incidents/" + name
            return until(lambda: client.get(url).json()["call"]["status"] == "accepted", 1.5)

        assert call("A")
        time.sleep(0.6)
        assert call("B")


def test_twenty_simultaneous_incidents_finish_within_three_seconds(tmp_path, now):
    app = create_app(tmp_path / "many.sqlite", KEYS, lambda: now[0])
    with TestClient(app, headers=auth()) as client:
        for i in range(20):
            client.post("/incidents", json=dict(START, incident_id=f"I{i}", trigger_id=f"I{i}"))
        now[0] += 35

        def finished():
            cases = client.get("/incidents", headers=auth("coordinator")).json()
            return [case["call"]["status"] for case in cases].count("simulated") == 20

        assert until(finished, 3)


def test_pages_are_compressed_and_the_3d_library_is_kept(client):
    vendor = client.get("/console/static/vendor/three.module.min.js")
    assert vendor.headers["content-encoding"] == "gzip"
    assert "max-age=86400" in vendor.headers["cache-control"]
    assert client.get("/console/static/console.js").headers["cache-control"] == "no-cache"
