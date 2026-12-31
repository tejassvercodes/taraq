"""Wording shared by calls and texts, and the window in which a call may be placed."""

import pytest
from helpers import Drill

from backend import dialler, texts
from backend.fast2sms import render
from backend.models import DeskChoice


@pytest.fixture
def blocked(tmp_path):
    """A manual SOS with no location, so no desk can be chosen automatically."""
    drill = Drill(tmp_path, trigger="manual_sos", location=dict(status="missing"))
    drill.accept()
    return drill


def release(drill):
    choice = DeskChoice(event_id="pick", desk_id="SIM-DESK-A", reason="Caller confirmed area")
    return drill.store.write("coordinator", "D1", "desk", choice)["call"]["status"]


@pytest.mark.parametrize("wait", [20, 61, 600])
def test_a_call_released_late_is_still_placed(blocked, wait):
    blocked.now[0] += wait
    assert release(blocked) == "queued"
    dialler.dial(blocked.store)
    assert blocked.view()["call"]["status"] == "simulated"


@pytest.mark.parametrize("delay,expected", [(60, "simulated"), (61, "suppressed")])
def test_a_released_call_expires_after_a_minute(blocked, delay, expected):
    blocked.now[0] += 300
    release(blocked)
    blocked.now[0] += delay
    dialler.dial(blocked.store)
    assert blocked.view()["call"]["status"] == expected


def test_a_rehearsal_shows_the_exact_text_a_live_drill_would_send(blocked):
    texts.send_next(blocked.store)
    message = blocked.view()["messages"][0]
    with blocked.store.transaction() as db:
        live = render(texts.fetch(db, "D1"), "alert", None)
    assert message["status"] == "simulated" and message["text"] == live
    assert live.startswith(
        "TARAQ TRAINING DRILL, not a real emergency. Possible crash 13:30 IST near unknown"
    )


def test_call_and_text_describe_the_same_place():
    case = dict(
        incident_id="D1",
        crash_time="2027-01-15T08:00:00+00:00",
        assignment="unconfirmed",
        unit=None,
        location=dict(
            status="landmark_only", landmark="Manguli Square", road="NH-16", direction="towards Cuttack"
        ),
        journey=dict(landmark=dict(value="Tarol"), travel_direction=dict(value="towards Chandikhol")),
    )
    call = dialler.variables(case)
    text = render(case, "alert", None)
    assert call["travel_direction"] == "towards Cuttack" and "towards Cuttack" in text
    assert call["location"] == "NH-16 near Manguli Square" and "Manguli Square" in text
    assert call["crash_time"] == "15 Jan 2027 01:30 PM IST" and "13:30 IST" in text


def test_unknown_details_stay_unknown():
    unsure = "a location the coordinator will confirm"
    assert set(dialler.variables({}).values()) == {"unknown", unsure}
    assert dialler.variables(dict(crash_time="yesterday"))["crash_time"] == "unknown"
