"""A confirmed unit is a promise with an expiry. Silence must never look like help on the way."""

import pytest
from fastapi import HTTPException
from helpers import ASSIGN, BASE, CANCEL, Drill
from helpers import CANCEL_UNIT as STOP

from backend.models import Claim, Decision, FollowUp

KEEP = dict(STOP, event_id="keep", kind="unit_reconfirmed")


@pytest.fixture
def unit(tmp_path):
    """An accepted incident with a confirmed unit."""
    drill = Drill(tmp_path, trigger="manual_sos")
    drill.accept()
    drill.dispatch(ASSIGN)
    return drill


def test_a_silent_unit_goes_stale_then_escalates(unit):
    assert unit.at(119)["assignment"] == "verified"
    state = unit.at(120)
    assert (state["assignment"], state["check"]) == ("stale", "reconfirm")
    assert "unit_reconfirmation_due" in unit.kinds()
    assert "unit_not_reconfirmed" not in unit.at(149)["flags"]
    state = unit.at(150)
    assert state["check"] == "escalated" and "unit_not_reconfirmed" in state["flags"]
    assert state["unit"] == "U1"


def test_reconfirming_restores_the_unit_and_restarts_the_timer(unit):
    unit.at(130)
    unit.dispatch(KEEP)
    state = unit.view()
    assert (state["assignment"], state["check"]) == ("verified", "watching")
    assert unit.at(249)["assignment"] == "verified"
    assert unit.at(250)["assignment"] == "stale"


def test_reconfirming_clears_the_alarm(unit):
    unit.at(200)
    unit.dispatch(KEEP)
    assert "unit_not_reconfirmed" not in unit.view()["flags"]


def test_a_long_sleep_escalates_once(unit):
    unit.at(720)
    unit.at(721)
    assert unit.kinds().count("unit_reconfirmation_due") == 1
    assert unit.kinds().count("check_escalated") == 1


@pytest.mark.parametrize("timer_first", [True, False])
def test_reconfirming_as_the_timer_expires(unit, timer_first):
    unit.now[0] = BASE + 120
    if timer_first:
        unit.store.tick()
    unit.dispatch(KEEP)
    unit.store.tick()
    assert unit.view()["assignment"] == "verified"
    assert unit.kinds().count("check_escalated") == 0


@pytest.mark.parametrize(
    "change",
    [
        dict(unit_id="U2"),
        dict(supersedes="other"),
        dict(supersedes=None),
        dict(dispatch_sequence=3),
        dict(location_revision=2),
    ],
)
def test_reconfirming_needs_the_current_unit(unit, change):
    unit.at(125)
    with pytest.raises(HTTPException) as error:
        unit.dispatch(dict(KEEP, **change))
    assert error.value.status_code == 409
    assert unit.view()["assignment"] == "stale"


def test_a_cancelled_unit_cannot_be_reconfirmed(unit):
    unit.dispatch(STOP)
    with pytest.raises(HTTPException):
        unit.dispatch(dict(KEEP, dispatch_sequence=3))
    assert unit.at(400)["assignment"] == "cancelled"
    assert "unit_reconfirmation_due" not in unit.kinds()


def test_a_stale_unit_can_be_cancelled_or_replaced(unit):
    unit.at(200)
    unit.dispatch(STOP)
    state = unit.view()
    assert state["assignment"] == "cancelled" and "unit_not_reconfirmed" not in state["flags"]
    unit.dispatch(dict(ASSIGN, event_id="new", unit_id="U9", dispatch_sequence=3))
    assert (unit.view()["assignment"], unit.view()["unit"]) == ("verified", "U9")


def test_a_coordinator_check_is_not_reconfirmation(unit):
    unit.store.write(
        "coordinator", "D1", "follow-up", FollowUp(event_id="c1", action="check", reason="Called")
    )
    assert unit.at(120)["assignment"] == "stale"
    unit.at(150)
    unit.store.write(
        "coordinator", "D1", "follow-up", FollowUp(event_id="c2", action="check", reason="Calling")
    )
    state = unit.view()
    assert (state["assignment"], state["check"]) == ("stale", "reconfirm")
    assert unit.at(180)["check"] == "escalated"


def test_a_late_cancellation_does_not_stop_the_timer(unit):
    unit.store.write("vehicle", "D1", "decision", Decision(**dict(CANCEL, activation_revision=2)))
    assert unit.at(121)["assignment"] == "stale"


def test_a_spoken_promise_never_refreshes_the_unit(unit):
    unit.at(121)
    unit.store.write(
        "voice",
        "D1",
        "claims",
        Claim(event_id="said", claim="dispatch_reported", quote="Ambulance bhej di", evidence_turn="t1"),
    )
    assert unit.view()["assignment"] == "stale" and unit.view()["check"] == "reconfirm"


def test_going_stale_and_reconfirming_send_nothing(unit):
    unit.work()
    unit.work()
    before = unit.rows("SELECT * FROM jobs")
    unit.at(200)
    unit.dispatch(KEEP)
    unit.work()
    assert unit.rows("SELECT * FROM jobs") == before


def test_reconfirming_at_once_does_not_drop_the_assigned_text(unit):
    unit.dispatch(KEEP)
    unit.work()
    unit.work()
    last = unit.view()["messages"][-1]
    assert last["status"] == "simulated" and "unit U1 assigned" in last["text"]


def test_the_car_sees_each_status_change_once(unit):
    first = unit.view("vehicle")["status_sequence"]
    unit.at(120)
    assert unit.view("vehicle")["status_sequence"] == first + 1
    unit.at(150)
    assert unit.view("vehicle")["status_sequence"] == first + 1
    assert "reconfirm_due" not in unit.view("vehicle")
    unit.dispatch(KEEP)
    assert unit.view("vehicle")["status_sequence"] == first + 2


def test_the_dispatcher_sees_when_to_reconfirm(unit):
    assert unit.view("dispatcher")["reconfirm_due"] == "2027-01-15T08:02:00+00:00"
    assert unit.at(121)["reconfirm_due"] is None


def test_replacing_a_confirmed_unit_is_a_new_status_for_the_car(unit):
    first = unit.view("vehicle")["status_sequence"]
    unit.dispatch(dict(ASSIGN, event_id="new", unit_id="U2", dispatch_sequence=2, supersedes="a"))
    assert unit.view("vehicle")["status_sequence"] == first + 1
