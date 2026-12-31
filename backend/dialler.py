"""Places the one dispatcher call and records what Sarvam says about it.

The call is reserved in the database before Sarvam is contacted, so it can never be placed twice.
"""

import logging
import re
from sqlite3 import Connection
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx

from . import describe
from .allowance import available
from .calls import set_call_status
from .cases import emit, fetch, iso, save
from .communications import interactions, submit_call, with_variables
from .engine import call_ended, check_read_back
from .state import CallStatus, CaseState, Links

if TYPE_CHECKING:
    from .store import Store

logger = logging.getLogger("taraq.calls")
CALL_WINDOW = 60  # seconds a released call may wait before it is too old to place
AT_ONCE = 20
FOLLOW_FOR = 600  # seconds to keep asking Sarvam about a call
REVIEW_FOR = 90  # the reply can still be corrected this long after the call ends
REPLIES = ("accepted", "declined", "dispatched", "unknown")
OUTCOMES: dict[str, CallStatus] = {"submitted": "accepted", "rejected": "failed"}
NOT_REACHED = ("failed", "unanswered", "limit_reached")
NOT_ANSWERED = ("unanswered", "no answer", "not answered")


def variables(s: CaseState) -> dict[str, str]:
    """The four facts given to the voice agent. None of them is free text."""
    response = (s.get("vehicle") or {}).get("driver_response")
    return {
        "crash_time": describe.crash_time(s, "%d %b %Y %I:%M %p IST"),
        "location": describe.spoken_place(s),
        "travel_direction": describe.spoken_direction(s),
        "driver_response": response if response in ("no reply", "responsive") else "unknown",
    }


def record(db: Connection, s: CaseState, now: float, status: CallStatus) -> None:
    set_call_status(db, s, now, status)
    emit(db, s, now, "dispatcher_call_" + status, actor="sarvam" if s["channels"][0] else "simulation")
    if status in (*NOT_REACHED, "answered"):
        call_ended(db, s, now, reached=status == "answered")
    save(db, s)


def _too_late(s: CaseState, now: float, live: bool) -> bool:
    released = s.get("call_released_at", s.get("activation_time", 0))
    return bool(
        s["activation_state"] != "active"
        or s.get("location_disputed")
        or "late_cancellation_review" in s["flags"]
        or now - released > CALL_WINDOW
        or s["channels"][0] != live
    )


def reserve(store: "Store") -> tuple[str, dict[str, str]] | None:
    """Decide what happens to the next queued call. Only a live one is returned for dialling."""
    live = store.settings.calls
    with store.transaction(True) as db:
        row = db.execute(
            "SELECT incident FROM outbox WHERE status='queued' ORDER BY rowid LIMIT 1"
        ).fetchone()
        if not row:
            return None
        incident, now = row["incident"], store.clock()
        s = fetch(db, incident)
        status: CallStatus = "result_unknown" if live else "simulated"
        if _too_late(s, now, live):
            status = "suppressed"
        elif live and not available(db, store.settings, "CALL", incident):
            status = "limit_reached"
        placed = db.execute(
            "INSERT OR IGNORE INTO jobs VALUES(?,?,'CALL',0,?,?,?)",
            (uuid4().hex, incident, now, status, status == "result_unknown"),
        ).rowcount
        if not placed:
            # This incident already had its one call.
            db.execute("UPDATE outbox SET status=? WHERE incident=?", (status, incident))
            return None
        s["provider"] = {"at": iso(now), "variables": variables(s), "revision": s["location"]["revision"]}
        record(db, s, now, status)
        return (incident, s["provider"]["variables"]) if status == "result_unknown" else None


def dial(store: "Store") -> None:
    target = reserve(store)
    if not target or not store.settings.request:
        return
    incident, facts = target
    errors: list[str] = []
    result, attempt = submit_call(with_variables(store.settings.request, facts), errors.append)
    with store.transaction(True) as db:
        s = fetch(db, incident)
        if attempt:
            s["provider"]["attempt_id"] = attempt
        if errors:
            s["provider"]["error_detail"] = errors[0]
        record(db, s, store.clock(), OUTCOMES.get(result, "result_unknown"))


# --- What Sarvam reports afterwards ---


def _spoken(answers: dict[str, Any], key: str) -> str | None:
    value = answers.get(key)
    if not isinstance(value, str) or value.lower() in ("", "unknown"):
        return None
    return re.sub(r"(?:\+?\d[\s-]*){8,}", "[redacted]", value[:240])


def _keep_reply(db: Connection, s: CaseState, now: float, answers: dict[str, Any]) -> None:
    """A voice reply is shown as a report. It never confirms a unit."""
    # Extraction can be revised after the first completed interaction.
    s["provider"].setdefault("review_until", now + REVIEW_FOR)
    reply = answers.get("dispatch_reply")
    reply = reply.strip().lower() if isinstance(reply, str) else None
    if reply in REPLIES and reply != s.get("voice_reply"):
        s["voice_reply"] = reply
        emit(db, s, now, "voice_reply_received", "voice")


def _keep_words(db: Connection, s: CaseState, now: float, answers: dict[str, Any]) -> None:
    words, heard = _spoken(answers, "dispatcher_words"), _spoken(answers, "direction_readback")
    if not (words or heard) or s.get("reports"):
        return
    s["reports"] = [{"words": words, "direction": heard, "at": iso(now), "source": "Sarvam · reported"}]
    links: Links = {}
    same_place = s["provider"]["revision"] == s["location"]["revision"]
    if heard and same_place and s["activation_state"] == "active":
        s["read_back"] = {"direction": heard}
        check_read_back(db, s, now, links)
    emit(db, s, now, "reported_not_confirmed", "voice", links=links)


def _was_answered(item: dict[str, Any]) -> bool:
    seconds = item.get("duration_in_seconds")
    talked = isinstance(seconds, (int, float)) and seconds > 0 and item.get("num_messages", 0) > 0
    return item.get("connectivity_status") == "answered" or talked


def _update_status(db: Connection, s: CaseState, now: float, item: dict[str, Any], failure: str) -> None:
    provider, ended = s["provider"], item.get("end_datetime")
    # A matching final record can repair an earlier false failure.
    explicit = str(item.get("failure_reason")).upper() == "NO_FAILURE_REASON"
    repaired = provider["status"] == "failed" and ended and explicit
    if (provider["status"] == "accepted" or repaired) and not failure and _was_answered(item):
        stated = item.get("connectivity_status") == "answered"
        provider["answer_source"] = (
            "provider" if stated else "inferred from interaction duration and messages"
        )
        record(db, s, now, "answered")
    if failure and provider["status"] not in ("failed", "unanswered"):
        record(db, s, now, "unanswered" if failure in NOT_ANSWERED else "failed")
    elif ended and provider["status"] == "answered":
        record(db, s, now, "completed")


def reconcile(store: "Store", incident: str, item: dict[str, Any]) -> None:
    with store.transaction(True) as db:
        s = fetch(db, incident)
        attempt = s["provider"].get("attempt_id")
        if not attempt or attempt != item.get("job_id"):
            return
        now = store.clock()
        failure = str(item.get("failure_reason") or "").strip().lower().replace("_", " ")
        failure = "" if failure == "no failure reason" else failure
        given = item.get("agent_variables")
        answers = given if isinstance(given, dict) else {}
        if item.get("end_datetime") and not failure and s["activation_state"] == "active":
            _keep_reply(db, s, now, answers)
        _keep_words(db, s, now, answers)
        _update_status(db, s, now, item, failure)
        save(db, s)


def _next_to_check(store: "Store", due: float) -> tuple[str, float, str] | None:
    with store.transaction(True) as db:
        now = store.clock()
        row = db.execute(
            """SELECT j.incident,j.created FROM jobs j JOIN cases c ON c.id=j.incident
            WHERE channel='CALL' AND live=1 AND status IN ('accepted','answered','completed')
            AND j.created>? AND coalesce(json_extract(c.state,'$.provider.next'),0)<=?
            AND c.activation_state='active'
            AND (status!='completed' OR
                 coalesce(json_extract(c.state,'$.provider.review_until'),j.created+?)>?)
            ORDER BY coalesce(json_extract(c.state,'$.provider.next'),0) LIMIT 1""",
            (now - FOLLOW_FOR, due, FOLLOW_FOR, now),
        ).fetchone()
        if not row:
            return None
        s = fetch(db, row["incident"])
        # Ask often during a typical call, then less often. Never redial.
        wait = 1 if now - row["created"] < 150 else 6
        if s["provider"]["status"] == "completed" and s.get("voice_reply") in REPLIES[:3]:
            wait = 5
        s["provider"]["next"] = now + wait
        save(db, s)
        return row["incident"], row["created"], s["provider"]["attempt_id"]


def _pause(error: httpx.HTTPError) -> int:
    """How long Sarvam wants us to wait after an error."""
    response = error.response if isinstance(error, httpx.HTTPStatusError) else None
    retry = response.headers.get("Retry-After", "") if response is not None else ""
    if retry.isdecimal() and len(retry) < 9:
        return max(10, int(retry))
    return 30 if response is not None and response.status_code == 429 else 10


def poll(store: "Store", due: float) -> bool:
    """Ask about one call that was due by then. Returns False when none was."""
    call = _next_to_check(store, due) if store.settings.calls else None
    if not call or not store.settings.request:
        return False
    incident, started, attempt = call
    try:
        item = interactions(store.settings.request, started, store.clock(), attempt)
        if item:
            reconcile(store, incident, item)
    except httpx.HTTPError as error:
        logger.warning("Checking a call failed: %s", type(error).__name__)
        with store.transaction(True) as db:
            s = fetch(db, incident)
            if s["provider"].get("attempt_id") == attempt:
                s["provider"]["next"] = store.clock() + _pause(error)
                save(db, s)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        logger.warning("Sarvam sent a call record that cannot be read: %s", type(error).__name__)
    return True


def dial_all(store: "Store") -> int:
    """Handle the calls that are waiting now, a limited number at a time."""
    with store.transaction() as db:
        waiting: int = db.execute("SELECT count(*) FROM outbox WHERE status='queued'").fetchone()[0]
    for _ in range(min(waiting, AT_ONCE)):
        dial(store)
    return waiting


def poll_due(store: "Store") -> int:
    """Ask once about each call that is due now, however slowly the answers come."""
    due = store.clock()
    return next((done for done in range(AT_ONCE) if not poll(store, due)), AT_ONCE)
