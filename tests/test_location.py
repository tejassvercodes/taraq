"""Choosing a desk, and checking the travel direction."""

import json

import pytest
from helpers import ASSIGN, JOURNEY, SOS, STAMP, START, auth

from backend.directory import load_desks
from backend.selection import choose, compare, distance_km, side

FIX = dict(
    status="fix", latitude=20.5245, longitude=85.9409, accuracy_m=12, observed_at=STAMP, source="android"
)
SCENE = dict(FIX, age_at_trigger_s=3)


def test_the_nearest_eligible_desk_is_chosen():
    assert distance_km(0, 0, 0, 1) == pytest.approx(111.19, abs=0.05)
    desks = load_desks()
    result = choose(desks, SCENE)
    assert result["desk_id"] == "SIM-DESK-A" and result["selection"] == "nearest"
    assert [o["desk_id"] for o in result["alternatives"]] == ["SIM-DESK-B"]
    closer = [
        d for d in desks if distance_km(20.5245, 85.9409, d.latitude, d.longitude) < result["distance_km"]
    ]
    assert len(closer) >= 2, "Closer desks exist but are not eligible"
    tied = [desks[0].model_copy(update=dict(desk_id=name)) for name in ("Z", "Y")]
    assert choose(tied, SCENE)["desk_id"] == "Y"


@pytest.mark.parametrize(
    "change,reason",
    [
        (dict(accuracy_m=101), "location_inaccurate"),
        (dict(age_at_trigger_s=61), "location_stale"),
        (dict(age_at_trigger_s=None), "location_stale"),
        (dict(latitude=37.4, longitude=-122.1), "no_desk_in_range"),
        (dict(status="missing"), "location_missing"),
        (dict(status="landmark_only", landmark="Elsewhere"), "no_coverage_desk"),
    ],
)
def test_an_unreliable_location_never_selects_a_desk(change, reason):
    result = choose(load_desks(), dict(SCENE, **change))
    assert result["desk_id"] is None and result["reason"] == reason


def test_a_landmark_uses_coverage_and_is_not_called_nearest():
    result = choose(load_desks(), dict(SCENE, status="landmark_only", landmark="Manguli Square"))
    assert result["selection"] == "configured_coverage" and result["distance_km"] is None


def test_directions_follow_local_geography():
    assert side("towards Bhubaneswar") == side("Cuttack side") == "SW"
    assert side("towards Chandikhol") == side("Bhadrak taraf") == "NE"
    assert side("Cuttack to Bhadrak") is None and side("that way") is None
    journey = {key: JOURNEY[key] for key in ("road", "travel_direction")}
    assert compare(journey, dict(direction="Bhubaneswar", road="NH 16")) == ("matched", None)
    assert compare(journey, dict(direction="Bhadrak")) == ("conflict", "travel_direction")
    assert compare(journey, dict(direction="the other way")) == ("unverified", None)


def test_every_desk_is_fictional_and_unique(client, tmp_path):
    desks = client.get("/desks", headers=auth("coordinator")).json()
    assert desks and all(desk["fictional"] for desk in desks)
    assert client.get("/desks").status_code == 403
    copy = tmp_path / "desks.json"
    copy.write_text(json.dumps([desks[0], desks[0]]), encoding="utf8")
    with pytest.raises(ValueError):
        load_desks(copy)


def test_activation_queues_the_nearest_desk(client, now, read):
    client.post("/incidents", json=dict(START, location=FIX))
    assert read()["call"] is None
    now[0] += 35
    client.app.state.store.tick()
    assert read()["call"]["status"] == "queued" and read()["call"]["desk_id"] == "SIM-DESK-A"


def test_no_desk_waits_for_the_coordinator(client, post, read):
    client.post("/incidents", json=dict(SOS, location=dict(status="missing")))
    state = read()
    assert state["call"]["status"] == "blocked" and "desk_selection_required" in state["flags"]
    assert state["check"] == "due"
    pick = dict(event_id="pick", desk_id="SIM-DESK-B", reason="Caller confirmed area")
    assert post("coordinator", "desk", **pick).status_code == 409
    post("coordinator", "follow-up", event_id="own", action="accept", name="Asha")
    assert post("coordinator", "desk", **dict(pick, event_id="bad", desk_id="SIM-DESK-D")).status_code == 409
    assert post("hospital", "desk", **pick).status_code == 403
    assert post("coordinator", "desk", **pick).json()["call"]["status"] == "queued"
    assert "desk_selection_required" not in read()["flags"]


def test_the_opposite_direction_is_disputed_then_resolved(client, post, read):
    client.post("/incidents", json=dict(SOS, location=FIX))
    post("vehicle", "observations", **JOURNEY)
    post("dispatcher", "dispatch", **ASSIGN)

    def read_back(event_id, direction):
        post("intake", "intake", event_id=event_id, reference="REF-1", read_back=dict(direction=direction))
        return read()

    state = read_back("r1", "towards Bhadrak")
    assert state["dispute"] == dict(
        field="travel_direction", recorded="towards Cuttack", heard="towards Bhadrak"
    )
    assert state["call"]["status"] == "held" and state["assignment"] == "disputed"
    assert read("vehicle")["location_disputed"]
    post("coordinator", "follow-up", event_id="own", action="accept", name="Asha")
    pick = dict(desk_id="SIM-DESK-A", reason="Direction confirmed")
    assert post("coordinator", "desk", event_id="early", **pick).status_code == 409
    assert read_back("r2", "that side")["location_disputed"]
    state = read_back("r3", "towards Cuttack")
    assert not state["location_disputed"] and state["read_back_check"] == "matched"
    assert state["call"]["status"] == "held" and state["assignment"] == "disputed"
    assert post("coordinator", "desk", event_id="go", **pick).json()["call"]["status"] == "queued"


def test_a_late_journey_is_checked_and_a_spoken_dispute_stays(client, post, read):
    client.post("/incidents", json=dict(SOS, location=FIX))
    post("intake", "intake", event_id="r", reference="R", read_back=dict(direction="towards Chandikhol"))
    assert not read().get("location_disputed")
    post("vehicle", "observations", **JOURNEY)
    assert read()["dispute"]["heard"] == "towards Chandikhol"
    post("voice", "claims", event_id="v", claim="location_disputed", quote="Wrong place", evidence_turn="t")
    post("intake", "intake", event_id="r2", reference="R", read_back=dict(direction="towards Cuttack"))
    assert read()["location_disputed"]


def test_a_correction_suggests_a_desk_but_holds_the_call(client, post, read):
    client.post("/incidents", json=dict(SOS, location=FIX))
    post("coordinator", "follow-up", event_id="own", action="accept", name="Asha")
    moved = dict(FIX, latitude=20.60, longitude=86.0, age_at_trigger_s=0, revision=2)
    post("coordinator", "location", event_id="m", location=moved, reason="Scene corrected")
    call = read()["call"]
    assert call["status"] == "held" and call["desk_id"] == "SIM-DESK-B"


def test_journey_context_adds_detail_without_moving_the_scene(client, now, post, read):
    client.post("/incidents", json=START)
    original = read()["location"]
    first = post("vehicle", "observations", **JOURNEY)
    assert first.status_code == 200 and first.json()["activation_state"] == "countdown"
    assert post("vehicle", "observations", **JOURNEY).json() == first.json()
    state = read()
    assert state["location"] == original
    assert state["journey"]["travel_direction"]["value"] == "towards Cuttack"
    assert state["journey"]["carriageway"] == dict(value=None, status="unknown")
    assert "journey" in read("intake") and "journey" not in read("hospital")
    assert post("vehicle", "observations", event_id="r", response="no_reply_detected").status_code == 200
    now[0] += 35
    client.app.state.store.tick()
    assert read()["journey"] and read()["activation_state"] == "active"


def test_journey_context_is_refused_when_it_is_wrong_or_late(client, post, read):
    client.post("/incidents", json=SOS)

    def send(role="vehicle", **change):
        return post(role, "observations", **dict(JOURNEY, **change)).status_code

    assert send("hospital") == 403
    assert send(road=dict(value="NH-16", status="unknown")) == 422
    assert send(road=dict(value="NH-16", status="checked")) == 422
    assert send(location_revision=2) == 409
    assert send() == 200
    post("coordinator", "follow-up", event_id="own", action="accept", name="Asha")
    post("coordinator", "location", event_id="fixpos", location=dict(revision=2), reason="Scene corrected")
    assert read()["journey"] is None
    assert send(event_id="late") == 409
