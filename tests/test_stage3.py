import pytest
from backend.selection import choose, compare, distance_km, side
from backend.directory import load_desks
from test_stage1 import START, PATH, STAMP, ASSIGN, auth, env  # noqa: F401
from test_stage3_ready import JOURNEY

FIX = dict(status="fix", latitude=20.5245, longitude=85.9409, accuracy_m=12, observed_at=STAMP, source="android")
SOS = dict(START, trigger="manual_sos", location=FIX)


def position(**k):
    return dict(dict(status="fix", latitude=20.5245, longitude=85.9409, accuracy_m=12, age_at_trigger_s=3), **k)


@pytest.fixture
def case(env):
    c, now, _ = env
    def post(role, route, **body):
        return c.post(PATH + "/" + route, json=body, headers=auth(role))
    def read(role="coordinator"):
        return c.get(PATH, headers=auth(role)).json()
    return c, post, read, now


def test_distance_and_nearest_skips_closer_ineligible_desks():
    assert distance_km(0, 0, 0, 1) == pytest.approx(111.19, abs=.05)
    desks = load_desks()
    result = choose(desks, position())
    assert result["desk_id"] == "SIM-DESK-A" and result["selection"] == "nearest"
    assert [o["desk_id"] for o in result["alternatives"]] == ["SIM-DESK-B"]
    closer = [d for d in desks if distance_km(20.5245, 85.9409, d.latitude, d.longitude) < result["distance_km"]]
    assert len(closer) >= 2
    tied = [desks[0].model_copy(update=dict(desk_id=i)) for i in ("Z", "Y")]
    assert choose(tied, position())["desk_id"] == "Y"


@pytest.mark.parametrize("change,reason", [
    (dict(accuracy_m=101), "location_inaccurate"), (dict(age_at_trigger_s=61), "location_stale"),
    (dict(age_at_trigger_s=None), "location_stale"), (dict(latitude=37.4, longitude=-122.1), "no_desk_in_range"),
    (dict(status="missing"), "location_missing"), (dict(status="landmark_only", landmark="Elsewhere"), "no_coverage_desk")])
def test_unreliable_location_never_selects(change, reason):
    result = choose(load_desks(), position(**change))
    assert result["desk_id"] is None and result["reason"] == reason


def test_landmark_uses_coverage_and_is_not_called_nearest():
    result = choose(load_desks(), position(status="landmark_only", landmark="Manguli Square"))
    assert result["selection"] == "configured_coverage" and result["distance_km"] is None


def test_directions_follow_local_geography():
    assert side("towards Bhubaneswar") == side("Cuttack side") == "SW"
    assert side("towards Chandikhol") == side("Bhadrak taraf") == "NE"
    assert side("Cuttack to Bhadrak") is None and side("that way") is None
    journey = {k: JOURNEY[k] for k in ("road", "travel_direction")}
    assert compare(journey, dict(direction="Bhubaneswar", road="NH 16")) == ("matched", None)
    assert compare(journey, dict(direction="Bhadrak")) == ("conflict", "travel_direction")
    assert compare(journey, dict(direction="the other way")) == ("unverified", None)


def test_activation_queues_the_nearest_desk(case):
    c, post, read, now = case
    c.post("/incidents", json=dict(START, location=FIX))
    assert read()["call"] is None
    now[0] += 35
    c.app.state.store.tick()
    assert read()["call"]["status"] == "queued" and read()["call"]["desk_id"] == "SIM-DESK-A"


def test_blocked_selection_needs_the_coordinator(case):
    c, post, read, _ = case
    c.post("/incidents", json=dict(SOS, location=dict(status="missing")))
    state = read()
    assert state["call"]["status"] == "blocked" and "desk_selection_required" in state["flags"]
    assert state["check"] == "due"
    pick = dict(event_id="pick", desk_id="SIM-DESK-B", reason="Caller confirmed area")
    assert post("coordinator", "desk", **pick).status_code == 409
    post("coordinator", "follow-up", event_id="own", action="accept")
    assert post("coordinator", "desk", **dict(pick, event_id="bad", desk_id="SIM-DESK-D")).status_code == 409
    assert post("hospital", "desk", **pick).status_code == 403
    assert post("coordinator", "desk", **pick).json()["call"]["status"] == "queued"
    assert "desk_selection_required" not in read()["flags"]


def test_opposite_direction_is_disputed_then_resolved(case):
    c, post, read, _ = case
    c.post("/incidents", json=SOS)
    post("vehicle", "observations", **JOURNEY)
    post("dispatcher", "dispatch", **ASSIGN)
    say = lambda i, d: post("intake", "intake", event_id=i, reference="REF-1", read_back=dict(direction=d))
    say("r1", "towards Bhadrak")
    state = read()
    assert state["dispute"] == dict(field="travel_direction", recorded="towards Cuttack", heard="towards Bhadrak")
    assert state["call"]["status"] == "held" and state["assignment"] == "disputed"
    assert read("vehicle")["location_disputed"]
    post("coordinator", "follow-up", event_id="own", action="accept")
    pick = dict(desk_id="SIM-DESK-A", reason="Direction confirmed")
    assert post("coordinator", "desk", event_id="early", **pick).status_code == 409
    say("r2", "that side")
    assert read()["location_disputed"]
    say("r3", "towards Cuttack")
    state = read()
    assert not state["location_disputed"] and state["read_back_check"] == "matched"
    assert state["call"]["status"] == "held" and state["assignment"] == "disputed"
    assert post("coordinator", "desk", event_id="go", **pick).json()["call"]["status"] == "queued"


def test_late_journey_is_checked_and_manual_dispute_stays(case):
    c, post, read, _ = case
    c.post("/incidents", json=SOS)
    post("intake", "intake", event_id="r", reference="R", read_back=dict(direction="towards Chandikhol"))
    assert not read().get("location_disputed")
    post("vehicle", "observations", **JOURNEY)
    assert read()["dispute"]["heard"] == "towards Chandikhol"
    post("voice", "claims", event_id="v", claim="location_disputed", quote="Wrong place", evidence_turn="t")
    post("intake", "intake", event_id="r2", reference="R", read_back=dict(direction="towards Cuttack"))
    assert read()["location_disputed"]


def test_correction_suggests_a_desk_but_holds_the_call(case):
    c, post, read, _ = case
    c.post("/incidents", json=SOS)
    post("coordinator", "follow-up", event_id="own", action="accept")
    moved = dict(FIX, latitude=20.60, longitude=86.0, age_at_trigger_s=0, revision=2)
    post("coordinator", "location", event_id="m", location=moved, reason="Scene corrected")
    call = read()["call"]
    assert call["status"] == "held" and call["desk_id"] == "SIM-DESK-B"
