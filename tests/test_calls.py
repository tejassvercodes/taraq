"""One call per incident, and nothing said on it ever confirms a unit."""

import httpx
import pytest
from helpers import JOURNEY, Drill, live_calls

from backend import allowance, dialler
from backend.models import DeskChoice, JourneyContext


@pytest.fixture
def drill(tmp_path):
    return Drill(tmp_path, live_calls(), trigger="manual_sos")


def answer(monkeypatch, *reply):
    """Replace the provider. Returns the list of calls that would have been placed."""
    placed = []

    def submit(request, report_error):
        placed.append(request.body["app_config"]["agent_variables"])
        return reply

    monkeypatch.setattr(dialler, "submit_call", submit)
    return placed


DONE = dict(job_id="attempt", connectivity_status="answered", end_datetime="finished")


def test_a_restart_never_places_a_second_call(drill):
    assert dialler.reserve(drill.store)
    assert not dialler.reserve(drill.restart())
    assert drill.view("vehicle")["contact_notifications"]["call"] == "result_unknown"


def test_a_timeout_is_not_retried(drill, monkeypatch):
    attempts = []

    def timeout(*args, **kwargs):
        attempts.append(1)
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx.Client, "post", timeout)
    dialler.dial(drill.store)
    dialler.dial(drill.restart())
    assert len(attempts) == 1


@pytest.mark.parametrize("outcome", ["unanswered", "failed", "result_unknown"])
def test_a_failed_call_is_shown_and_not_repeated(drill, monkeypatch, outcome):
    replies = {"unanswered": ("submitted", "attempt"), "failed": ("rejected", None)}
    placed = answer(monkeypatch, *replies.get(outcome, ("result_unknown", None)))
    dialler.dial(drill.store)
    if outcome == "unanswered":
        dialler.reconcile(drill.store, "D1", {"job_id": "attempt", "failure_reason": "NO_ANSWER"})
    dialler.dial(drill.restart())
    state = drill.view("dispatcher")
    assert state["provider"]["status"] == outcome and len(placed) == 1
    assert state["assignment"] == "unconfirmed"


def test_the_case_the_queue_and_the_call_record_always_agree(drill, monkeypatch):
    def statuses():
        state = drill.view()
        stored = [row[0] for row in drill.rows("SELECT status FROM outbox")]
        jobs = [row[0] for row in drill.rows("SELECT status FROM jobs WHERE channel='CALL'")]
        return {state["call"]["status"], state["contact_notifications"]["call"], *stored, *jobs}

    drill.accept()
    assert statuses() == {"queued"}
    with drill.store.transaction(True) as db:
        s = dialler.fetch(db, "D1")
        dialler.set_call_status(db, s, drill.now[0], "held")
        dialler.save(db, s)
    assert statuses() == {"held"}
    release = DeskChoice(event_id="go", desk_id="SIM-DESK-A", reason="checked")
    drill.store.write("coordinator", "D1", "desk", release)
    answer(monkeypatch, "submitted", "attempt")
    dialler.dial(drill.store)
    assert statuses() == {"accepted"}
    dialler.reconcile(drill.store, "D1", DONE)
    assert statuses() == {"completed"}


def test_a_promise_on_the_phone_is_reported_not_confirmed(drill, monkeypatch):
    answer(monkeypatch, "submitted", "attempt")
    dialler.dial(drill.store)
    item = dict(DONE, agent_variables={"dispatcher_words": "ambulance bhej di hai"})
    dialler.reconcile(drill.store, "D1", dict(item, job_id="another call"))
    assert "reports" not in drill.view()
    dialler.reconcile(drill.store, "D1", item)
    state = drill.view()
    assert state["assignment"] == "unconfirmed"
    assert state["reports"][0]["words"] == "ambulance bhej di hai"
    assert state["provider"]["status"] == "completed"


def test_the_car_shows_each_reply_without_confirming_a_unit(drill, monkeypatch):
    answer(monkeypatch, "submitted", "attempt")
    dialler.dial(drill.store)
    for reply in ("accepted", "declined", "dispatched", "unknown"):
        dialler.reconcile(drill.store, "D1", dict(DONE, agent_variables={"dispatch_reply": reply}))
        view = drill.view("vehicle")
        assert view["voice_reply"] == reply and view["assignment"] == "unconfirmed"


def test_a_wrong_failure_report_is_repaired_by_the_final_record(drill, monkeypatch):
    answer(monkeypatch, "submitted", "attempt")
    dialler.dial(drill.store)
    item = dict(
        job_id="attempt",
        duration_in_seconds=40.37,
        num_messages=7,
        end_datetime="finished",
        agent_variables={"dispatch_reply": "dispatched"},
    )
    dialler.reconcile(drill.store, "D1", dict(item, failure_reason="NETWORK_ERROR"))
    assert "voice_reply" not in drill.view("vehicle")
    item["failure_reason"] = "NO_FAILURE_REASON"
    dialler.reconcile(drill.store, "D1", item)
    view = drill.view("vehicle")
    assert view["call"]["status"] == "completed"
    assert view["voice_reply"] == "dispatched" and view["assignment"] == "unconfirmed"
    dialler.reconcile(drill.store, "D1", item)
    assert view == drill.view("vehicle")


def test_a_reply_can_be_corrected_for_ninety_seconds(drill, monkeypatch):
    answer(monkeypatch, "submitted", "attempt")
    dialler.dial(drill.store)
    replies = iter([None, "accepted", " Dispatched ", "unknown"])

    def interaction(*args):
        reply = next(replies)
        return dict(DONE, agent_variables={"dispatch_reply": reply}) if reply else None

    monkeypatch.setattr(dialler, "interactions", interaction)
    begin = drill.now[0]
    steps = [(0, None), (0.5, None), (1, "accepted"), (2, "dispatched"), (7, "unknown"), (92, "unknown")]
    for elapsed, expected in steps:
        drill.now[0] = begin + elapsed
        dialler.poll_due(drill.store)
        view = drill.view("vehicle")
        assert view.get("voice_reply") == expected
        assert view["assignment"] == "unconfirmed"


def test_the_provider_decides_how_long_to_wait_after_an_error(drill, monkeypatch):
    answer(monkeypatch, "submitted", "attempt")
    dialler.dial(drill.store)

    def limited(*args):
        request = httpx.Request("GET", "https://sarvam.invalid")
        httpx.Response(429, headers={"Retry-After": "45"}, request=request).raise_for_status()

    monkeypatch.setattr(dialler, "interactions", limited)
    dialler.poll_due(drill.store)
    assert drill.view()["provider"]["next"] == drill.now[0] + 45


def test_a_heard_direction_that_conflicts_disputes_the_location(drill, monkeypatch):
    drill.store.write("vehicle", "D1", "observations", JourneyContext(**JOURNEY))
    answer(monkeypatch, "submitted", "attempt")
    dialler.dial(drill.store)
    heard = {"job_id": "attempt", "agent_variables": {"direction_readback": "Bhadrak"}}
    dialler.reconcile(drill.store, "D1", heard)
    state = drill.view()
    assert state["location_disputed"] and state["read_back_check"] == "conflict"


def test_an_unreadable_call_record_is_logged_without_its_contents(drill, monkeypatch, caplog):
    answer(monkeypatch, "submitted", "attempt")
    dialler.dial(drill.store)

    def malformed(*args):
        raise KeyError("+15550100000")

    monkeypatch.setattr(dialler, "interactions", malformed)
    dialler.poll_due(drill.store)
    lines = [entry.getMessage() for entry in caplog.records if entry.name == "taraq.calls"]
    assert lines == ["Sarvam sent a call record that cannot be read: KeyError"]
    assert "15550100000" not in caplog.text


def fill(db, channel, count):
    for i in range(count):
        row = (f"{channel}{i}", f"old{i}", channel, "submitted")
        db.execute("INSERT INTO jobs VALUES(?,?,?,0,1,?,1)", row)


@pytest.mark.parametrize("channel,total", [("CALL", 3), ("SMS", 10)])
def test_an_allowance_can_be_renewed_without_losing_history(drill, channel, total):
    table = {"CALL": "prior_call_allowance", "SMS": "prior_sms_allowance"}[channel]
    with drill.store.transaction(True) as db:
        fill(db, channel, total)
        assert not allowance.available(db, drill.settings, channel, "new")
        db.execute(f"INSERT INTO {table} SELECT id,2 FROM jobs WHERE channel=?", (channel,))
    with drill.restart().transaction() as db:
        assert allowance.used(db, channel) == 0
        assert allowance.available(db, drill.settings, channel, "new")
        if channel == "CALL":
            assert not allowance.available(db, drill.settings, channel, "old0"), "One call per incident"
        kept = db.execute("SELECT count(*) FROM jobs WHERE channel=? AND live=1", (channel,)).fetchone()[0]
        assert kept == total


def test_a_simulated_alert_that_arrives_late_is_called_once(tmp_path):
    drill = Drill(tmp_path)
    drill.at(36)
    for _ in range(2):
        drill.store.write("vehicle", "D1", "create", drill.start)
        drill.work()
    assert drill.kinds().count("dispatcher_call_simulated") == 1
