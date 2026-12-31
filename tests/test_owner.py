"""Someone with a name is responsible, and everyone at a desk can see who is late."""

import pytest
from helpers import ASSIGN, SOS, Drill, auth, live_calls

from backend import dialler
from backend.models import FollowUp

ACCEPT = dict(event_id="own", action="accept", name="Asha")


@pytest.fixture
def drill(tmp_path):
    return Drill(tmp_path, live_calls(), trigger="manual_sos")


def accept(drill):
    drill.store.write("coordinator", "D1", "follow-up", FollowUp(**ACCEPT))


@pytest.mark.parametrize("name", [None, "", "   ", "x" * 41])
def test_accepting_needs_a_name(client, post, name):
    client.post("/incidents", json=SOS)
    body = {key: value for key, value in dict(ACCEPT, name=name).items() if value is not None}
    assert post("coordinator", "follow-up", **body).status_code == 422
    assert post("coordinator", "follow-up", **ACCEPT).status_code == 200


def test_desks_see_the_name_and_the_car_never_does(drill):
    accept(drill)
    for role in ("coordinator", "supervisor", "dispatcher"):
        assert drill.view(role)["owner_name"] == "Asha"
    for role in ("vehicle", "voice", "intake", "hospital"):
        assert "Asha" not in str(drill.view(role))
    messages = str(drill.view()["messages"]) if "messages" in drill.view() else ""
    assert "Asha" not in messages and "Asha" not in str(dialler.variables(drill.view()))


def test_nobody_accepted_in_time(drill):
    assert drill.view().get("overdue") is None
    assert drill.at(30)["overdue"] == dict(who=None, what="accept")
    accept(drill)
    assert drill.view()["overdue"] is None


def test_an_unconfirmed_unit_names_who_must_check_it(drill):
    accept(drill)
    drill.dispatch(ASSIGN)
    drill.at(149)
    assert drill.view()["overdue"] is None
    assert drill.at(150)["overdue"] == dict(who="Asha", what="check_unit")
    assert drill.view("dispatcher")["overdue"] == dict(who="Asha", what="check_unit")
    assert "overdue" not in drill.view("vehicle")


@pytest.mark.parametrize(
    "reply,record",
    [
        (("rejected", None), None),
        (("submitted", "attempt"), dict(job_id="attempt", failure_reason="NO_ANSWER")),
    ],
)
def test_a_failed_call_raises_the_alarm_at_once(drill, monkeypatch, reply, record):
    accept(drill)
    monkeypatch.setattr(dialler, "submit_call", lambda *a: reply)
    dialler.dial(drill.store)
    if record:
        assert drill.view()["overdue"] is None
        dialler.reconcile(drill.store, "D1", record)
    state = drill.view()
    assert state["overdue"] == dict(who="Asha", what="phone_desk")
    assert "call_not_answered" in state["flags"] and "check_escalated" in drill.kinds()


def test_confirming_a_unit_or_checking_ends_the_alarm(drill, monkeypatch):
    accept(drill)
    monkeypatch.setattr(dialler, "submit_call", lambda *a: ("rejected", None))
    dialler.dial(drill.store)
    check = FollowUp(event_id="phoned", action="check", reason="Phoned the desk")
    drill.store.write("coordinator", "D1", "follow-up", check)
    assert drill.view()["overdue"] is None
    drill.now[0] += 60
    drill.store.tick()
    assert drill.view()["overdue"] == dict(who="Asha", what="check_request")
    drill.dispatch(ASSIGN)
    assert drill.view()["overdue"] is None


def test_a_call_that_fails_after_a_unit_is_confirmed_is_not_urgent(drill, monkeypatch):
    accept(drill)
    drill.dispatch(ASSIGN)
    monkeypatch.setattr(dialler, "submit_call", lambda *a: ("rejected", None))
    dialler.dial(drill.store)
    assert drill.view()["overdue"] is None and drill.view()["check"] == "watching"


def test_overdue_incidents_come_first(client, now):
    for name in ("old", "late", "new"):
        body = dict(SOS, incident_id=name, trigger_id=name)
        client.post("/incidents", json=body)
        if name != "late":
            client.post(f"/incidents/{name}/follow-up", json=ACCEPT, headers=auth("coordinator"))
    now[0] += 31
    client.app.state.store.tick()
    for name in ("old", "new"):
        check = dict(event_id="c", action="check", reason="Phoned")
        client.post(f"/incidents/{name}/follow-up", json=check, headers=auth("coordinator"))
    queue = client.get("/incidents", headers=auth("coordinator")).json()
    assert [case["incident_id"] for case in queue] == ["late", "old", "new"]
