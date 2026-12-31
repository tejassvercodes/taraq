"""The state of the one dispatcher call. Nothing here contacts a provider."""

from sqlite3 import Connection
from typing import Any

from .cases import iso
from .state import CallStatus, CaseState


def queue_call(db: Connection, s: CaseState, now: float, choice: dict[str, Any], status: CallStatus) -> None:
    action = s["incident_id"] + ":2:first_call"
    live = s["channels"][0]
    s["call"] = dict(
        action_id=action,
        status=status,
        adapter="sarvam" if live else "simulated",
        voice_agent="dispatcher",
        **choice,
    )
    s["contact_notifications"] = {"call": status, "sms": "unknown"}
    s["activation_time"] = s["call_released_at"] = now
    db.execute(
        "INSERT INTO outbox VALUES(?,?,?,?)", (action, s["incident_id"], s["activation_event"], status)
    )


def set_call_status(db: Connection, s: CaseState, now: float, status: CallStatus) -> None:
    """The only writer of the call status, so the case, the queue and the call record always agree."""
    call = s["call"] or {}
    call["status"] = status
    s["contact_notifications"]["call"] = status
    if "provider" in s:
        s["provider"].update(status=status, updated=iso(now))
    db.execute("UPDATE outbox SET status=? WHERE incident=?", (status, s["incident_id"]))
    db.execute("UPDATE jobs SET status=? WHERE incident=? AND channel='CALL'", (status, s["incident_id"]))


def hold_call(db: Connection, s: CaseState, now: float) -> None:
    """A call that has not been placed waits until the coordinator releases it."""
    if s["call"] and s["call"]["status"] == "queued":
        set_call_status(db, s, now, "held")
