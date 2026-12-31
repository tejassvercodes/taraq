import json
import pytest
from backend.directory import load_desks
from test_stage1 import START, PATH, STAMP, KEYS, auth, env  # noqa: F401

JOURNEY = dict(event_id="ctx", kind="journey_context", location_revision=1, observed_at=STAMP,
               age_at_trigger_s=3, accuracy_m=12, supporting_observations=["fix-1", "fix-2"],
               map_version="nh16-synthetic-1", road=dict(value="NH-16", status="estimated"),
               travel_direction=dict(value="towards Cuttack", status="estimated"))


def test_journey_context_enriches_without_moving_the_scene(env):
    c, now, _ = env
    c.post("/incidents", json=START)
    read = lambda role: c.get(PATH, headers=auth(role)).json()
    original = read("coordinator")["location"]
    first = c.post(PATH + "/observations", json=JOURNEY)
    assert first.status_code == 200 and first.json()["activation_state"] == "countdown"
    assert c.post(PATH + "/observations", json=JOURNEY).json() == first.json()
    state = read("coordinator")
    assert state["location"] == original
    assert state["journey"]["travel_direction"]["value"] == "towards Cuttack"
    assert state["journey"]["carriageway"] == dict(value=None, status="unknown")
    assert "journey" in read("intake") and "journey" not in read("hospital")
    assert c.post(PATH + "/observations", json=dict(event_id="r", response="no_reply_detected")).status_code == 200
    assert read("coordinator")["journey"]
    now[0] += 35
    assert read("coordinator")["journey"] and c.app.state.store.tick() is None
    assert read("coordinator")["activation_state"] == "active"


def test_journey_rejects_bad_writes_and_stale_revision(env):
    c, _, _ = env
    c.post("/incidents", json=dict(START, trigger="manual_sos"))
    post = lambda role="vehicle", **k: c.post(PATH + "/observations", json=dict(JOURNEY, **k), headers=auth(role))
    assert post("hospital").status_code == 403
    assert post(road=dict(value="NH-16", status="unknown")).status_code == 422
    assert post(road=dict(value="NH-16", status="checked")).status_code == 422
    assert post(location_revision=2).status_code == 409
    assert post().status_code == 200
    coordinator = lambda route, **k: c.post(PATH + "/" + route, json=k, headers=auth("coordinator"))
    coordinator("follow-up", event_id="own", action="accept")
    coordinator("location", event_id="fixpos", location=dict(revision=2), reason="Scene corrected")
    assert c.get(PATH, headers=auth("coordinator")).json()["journey"] is None
    assert post(event_id="late").status_code == 409


def test_fictional_directory(env, tmp_path):
    c, _, _ = env
    desks = c.get("/desks", headers=auth("coordinator")).json()
    assert desks and all(d["fictional"] for d in desks)
    assert c.get("/desks").status_code == 403
    copy = tmp_path / "desks.json"
    copy.write_text(json.dumps([desks[0], desks[0]]), encoding="utf8")
    with pytest.raises(ValueError):
        load_desks(copy)
