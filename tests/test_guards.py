"""Both sides of every safety limit. tools/mutation_check.py removes each limit and expects a failure here."""

from threading import Barrier, Thread

import pytest
from fastapi.routing import APIRoute
from helpers import (
    ASSIGN,
    CANCEL,
    KEYS,
    PATH,
    SIGNAL,
    SOS,
    Drill,
    auth,
    digest,
    live_calls,
    number,
)
from starlette.websockets import WebSocketDisconnect

from backend import dialler, fast2sms, routes_console, routes_incidents, texts, vehicle
from backend.auth import Identity
from backend.config import ROLES
from backend.directory import load_desks
from backend.models import Claim, Decision, FollowUp, Observation
from backend.pairing import Pairing
from backend.settings import Settings

STAFF = {"coordinator", "supervisor", "dispatcher", "intake", "hospital"}
LEADS = {"coordinator", "supervisor"}
DISPUTE = Claim(event_id="c", claim="location_disputed", quote="wrong place", evidence_turn="1")
CASE = "/incidents/{incident}"
WHO_MAY = {
    "POST /incidents": {"vehicle"},
    "GET /incidents": LEADS,
    f"GET {CASE}": STAFF | {"vehicle", "voice"},
    f"GET {CASE}/events": LEADS,
    f"POST {CASE}/withdraw-sms": {"vehicle"},
    f"POST {CASE}/decision": {"vehicle"},
    f"POST {CASE}/observations": {"vehicle"},
    f"POST {CASE}/follow-up": {"coordinator"},
    f"POST {CASE}/desk": {"coordinator"},
    f"POST {CASE}/location": {"coordinator"},
    f"POST {CASE}/claims": {"voice"},
    f"POST {CASE}/dispatch": {"dispatcher"},
    f"POST {CASE}/intake": {"intake"},
    f"POST {CASE}/hospital": {"hospital"},
    "GET /console/session": STAFF,
    "GET /console/queue": STAFF,
    "GET /console/map": LEADS | {"simulator"},
    "GET /desks": LEADS,
    "POST /pair/new": {"simulator", "dispatcher", "coordinator"},
    "GET /signals/config": {"simulator"},
    "POST /signals": {"simulator"},
    "GET /signals": {"vehicle"},
    "POST /signals/{sample}/result": {"vehicle"},
    "GET /signals/{sample}/result": {"simulator"},
}
OPEN = {
    "GET /dispatcher",
    "GET /console",
    "GET /simulator",
    "POST /pair/exchange",
    "POST /session/end",
}


@pytest.mark.parametrize("route", WHO_MAY)
def test_every_route_accepts_only_its_own_roles(client, route):
    method, path = route.split()
    url = path.replace("{incident}", "D1").replace("{sample}", "x")
    allowed = {role for role in ROLES if client.request(method, url, headers=auth(role)).status_code != 403}
    assert allowed == WHO_MAY[route]
    nobody = {"Authorization": "Bearer nobody"}
    assert client.request(method, url, headers=nobody).status_code == 401


def test_every_route_is_in_the_table(client):
    store = client.app.state.store
    identity = Identity(KEYS, Pairing(store.clock))
    routers = (
        routes_incidents.router(store, identity),
        routes_console.router(store, identity, load_desks()),
        vehicle.router(store, identity, store.clock),
    )
    found = {
        f"{method} {route.path}"
        for router in routers
        for route in router.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }
    assert found == set(WHO_MAY) | OPEN


@pytest.mark.parametrize("role", ["simulator", "nobody"])
def test_the_live_page_is_closed_to_others(client, role):
    client.post("/incidents", json=SOS)
    with client.websocket_connect(PATH + "/updates") as page:
        page.send_text(KEYS.get(role, "wrong"))
        with pytest.raises(WebSocketDisconnect) as closed:
            page.receive_json()
    assert closed.value.code == 1008


# --- When a call or text may still go out ---


@pytest.fixture
def drill(tmp_path):
    return Drill(tmp_path, live_calls(), trigger="manual_sos")


@pytest.mark.parametrize("waited,placed", [(60, True), (61, False)])
def test_a_call_waits_at_most_sixty_seconds(drill, waited, placed):
    drill.now[0] += waited
    assert bool(dialler.reserve(drill.store)) is placed
    assert drill.view()["call"]["status"] == ("result_unknown" if placed else "suppressed")


@pytest.mark.parametrize("late,status", [(120, "queued"), (121, "held")])
def test_an_old_alert_waits_for_a_person(tmp_path, now, late, status):
    drill = Drill(tmp_path)
    assert drill.at(35 + late)["call"]["status"] == status


def test_a_late_cancellation_stops_the_call(drill):
    drill.store.write("vehicle", "D1", "decision", Decision(**CANCEL))
    assert drill.view()["call"]["status"] == "held"
    with drill.store.transaction(True) as db:  # as if it had been released at the same moment
        db.execute("UPDATE outbox SET status='queued'")
    assert dialler.reserve(drill.store) is None
    assert drill.view()["call"]["status"] == "suppressed"


def test_a_disputed_location_stops_the_call(drill):
    drill.store.write("voice", "D1", "claims", DISPUTE)
    with drill.store.transaction(True) as db:
        db.execute("UPDATE outbox SET status='queued'")
    assert dialler.reserve(drill.store) is None


def test_the_last_allowed_call_is_placed_and_the_next_is_not(tmp_path):
    settings = live_calls()
    settings.limits["CALL_TOTAL"] = 1
    for name, placed in (("one", True), ("two", False)):
        names = dict.fromkeys(("incident_id", "trigger_id", "event_id"), name)
        drill = Drill(tmp_path, settings, trigger="manual_sos", **names)
        assert bool(dialler.reserve(drill.store)) is placed, name


@pytest.mark.parametrize("cause", ["late cancellation", "closed", "disputed"])
def test_no_text_is_sent_for_an_incident_that_needs_review(tmp_path, monkeypatch, cause):
    phone, sent = number(), []
    env = dict(SMS_PROVIDER="fast2sms", LIVE_SMS="true", FAST2SMS_API_KEY="k", SMS_APPROVED_RECIPIENTS=phone)
    monkeypatch.setattr(fast2sms, "submit", lambda *a: sent.append(a) or ("submitted", ""))
    monkeypatch.setattr(texts, "submit", fast2sms.submit)
    drill = Drill(tmp_path, Settings(env), trigger="manual_sos", contact_digest=digest(phone))
    if cause == "late cancellation":
        drill.store.write("vehicle", "D1", "decision", Decision(**CANCEL))
    elif cause == "disputed":
        drill.store.write("voice", "D1", "claims", DISPUTE)
    else:
        drill.accept()
        done = FollowUp(event_id="end", action="close", reason="finished")
        drill.store.write("coordinator", "D1", "follow-up", done)
    texts.send_next(drill.store)
    assert sent == [] and drill.view()["messages"][0]["status"] == "skipped"


# --- Guessing and waiting ---


@pytest.mark.parametrize("wrong,opened", [(4, True), (5, False)])
def test_a_code_allows_five_guesses(client, wrong, opened):
    code = client.post("/pair/new", headers=auth("coordinator")).json()["code"]
    for _ in range(wrong):
        assert client.post("/pair/exchange", json=dict(page="console", code="0")).status_code == 401
    answer = client.post("/pair/exchange", json=dict(page="console", code=code))
    assert (answer.status_code == 200) is opened


@pytest.mark.parametrize("later,state", [(119, "verified"), (120, "stale")])
def test_a_unit_is_trusted_for_two_minutes(tmp_path, later, state):
    drill = Drill(tmp_path, trigger="manual_sos")
    drill.dispatch(ASSIGN)
    assert drill.at(later)["assignment"] == state


def test_a_large_enough_impact_is_still_waiting_for_two_seconds(client, now):
    def send():
        return client.post("/signals", json=SIGNAL, headers=auth("simulator")).status_code

    assert send() == 200
    now[0] += 1.9
    assert send() == 409
    now[0] += 0.1
    assert send() == 200


def test_two_writers_never_lose_a_change(tmp_path):
    """Both read before either writes. Without the write lock, one of them would fail or be lost."""
    drill, errors, together = Drill(tmp_path, trigger="manual_sos"), [], Barrier(4)

    def write(name):
        together.wait()
        for turn in range(5):
            event = Observation(event_id=f"{name}{turn}", response="driver_correction")
            try:
                drill.store.write("vehicle", "D1", "observations", event)
            except Exception as error:
                errors.append(error)

    before = drill.view()["version"]
    threads = [Thread(target=write, args=(name,)) for name in "abcd"]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == [] and drill.view()["version"] == before + 20
