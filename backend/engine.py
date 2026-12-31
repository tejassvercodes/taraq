"""Every rule about how an incident moves on. Runs inside a write transaction. Times are UTC."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from sqlite3 import Connection
from typing import Any

from .calls import hold_call, queue_call, set_call_status
from .cases import emit, flag, iso, require, unflag
from .directory import HospitalDesk
from .models import Incident
from .selection import choose, compare, eligible
from .state import Assignment, CaseState, Links
from .texts import queue_text

COUNTDOWN = 35
STAFF_DELAY = 30
MAX_UPLOAD_DELAY = 120  # an alert older than this waits for a person before anyone is called
RECONFIRM_DELAY = 120  # a confirmed unit expires after this unless the dispatcher reconfirms it
RECONFIRM_GRACE = 30


@dataclass
class Change:
    """One requested change to one incident."""

    db: Connection
    s: CaseState
    now: float
    actor: str
    event: Any
    desks: Sequence[HospitalDesk]
    links: Links = field(default_factory=dict)


# --- Starting an incident ---


def initial(body: Incident, now: float) -> CaseState:
    start = body.occurred_at.timestamp()
    require(start <= now + 2, "Trigger is in the future, check clock")
    require(body.location.revision == 1, "Initial location must have revision 1")
    manual = body.trigger == "manual_sos"
    require(not (body.cancelled_before_upload and manual), "Manual SOS bypasses countdown")
    place = body.location.model_dump(mode="json")
    if body.location.observed_at:
        # The timestamps decide the age. A fix recorded after the trigger is not a pre-impact position.
        age = start - body.location.observed_at.timestamp()
        place["age_at_trigger_s"] = age if age >= 0 else None
    due = start if manual else start + COUNTDOWN
    return CaseState(
        incident_id=body.incident_id,
        mode="training",
        version=0,
        activation_state="countdown",
        activation_revision=1,
        trigger=body.trigger,
        crash_time=iso(start),
        due=due,
        deadline_at=iso(due),
        location=place,
        vehicle=body.vehicle.model_dump(),
        response="unknown",
        medical_condition="unknown",
        contact_digest=body.contact_digest,
        sms_consent=body.sms_consent,
        assignment="unconfirmed",
        unit=None,
        assignment_event=None,
        dispatch_sequence=0,
        status_sequence=0,
        notice_sequence=0,
        reconfirm_due=None,
        owner=None,
        check="pending",
        flags=[],
        call=None,
        intake=None,
        hospital_report="unknown",
    )


def activate(db: Connection, s: CaseState, now: float, cause: str, desks: Sequence[HospitalDesk]) -> None:
    late = now - s["due"] > MAX_UPLOAD_DELAY
    s["activation_state"] = "active"
    s["activation_revision"] = 2
    s["activated_at"] = iso(now)
    s["activation_reason"] = cause
    s["owner_due"] = s["check_due"] = now + STAFF_DELAY
    s["activation_event"] = emit(db, s, now, "incident_activated", links={"trigger": s["first_event"]})
    choice = choose(desks, s["location"], s.get("location_disputed", False))
    if late:
        flag(s, "stale_upload_review")
    elif not choice["desk_id"]:
        flag(s, "desk_selection_required")
    if late or not choice["desk_id"]:
        s["check_due"] = now
    queue_call(db, s, now, choice, "held" if late else "queued" if choice["desk_id"] else "blocked")
    queue_text(db, s, now)


# --- The unit ---


def set_assignment(s: CaseState, value: Assignment) -> None:
    """The only writer of the assignment. The car speaks each new status_sequence once."""
    if s["assignment"] != value:
        s["status_sequence"] = s.get("status_sequence", 0) + 1
    s["assignment"] = value
    if value != "verified":
        s["reconfirm_due"] = None


def confirm_unit(s: CaseState, now: float) -> None:
    set_assignment(s, "verified")
    s["check"] = "watching"
    s["reconfirm_at"] = now + RECONFIRM_DELAY
    s["reconfirm_due"] = iso(s["reconfirm_at"])
    unflag(s, "unit_not_reconfirmed")
    unflag(s, "call_not_answered")


def dispute_unit(s: CaseState, links: Links) -> None:
    if s["unit"]:
        links["disputes"] = s["assignment_event"]
        set_assignment(s, "disputed")


def reopen(s: CaseState, now: float) -> None:
    """Ask for a follow-up check now, unless one is already waiting."""
    if s["check"] != "due":
        s["check"] = "pending"
        s["check_due"] = now


# --- Time passing ---


def _expire_unit(db: Connection, s: CaseState, now: float) -> None:
    expired = s.get("reconfirm_at", 0)
    if s["assignment"] == "verified" and now >= expired:
        set_assignment(s, "stale")
        s["check"] = "reconfirm"
        s["escalate_at"] = (expired or now) + RECONFIRM_GRACE
        emit(db, s, now, "unit_reconfirmation_due")


def _escalate_checks(db: Connection, s: CaseState, now: float) -> None:
    if s["check"] == "pending" and now >= s["check_due"]:
        s["check"] = "due"
        s["escalate_at"] = s["check_due"] + STAFF_DELAY
        emit(db, s, now, "check_existing_request")
    if s["check"] in ("due", "reconfirm") and now >= s["escalate_at"]:
        flag(s, "unchecked" if s["check"] == "due" else "unit_not_reconfirmed")
        s["check"] = "escalated"
        emit(db, s, now, "check_escalated")


def advance(db: Connection, s: CaseState, now: float, desks: Sequence[HospitalDesk]) -> None:
    """Apply everything that became due. Safe to call at any time, any number of times."""
    if s["activation_state"] == "countdown" and now >= s["due"]:
        activate(db, s, now, "manual_sos" if s["trigger"] == "manual_sos" else "countdown_expired", desks)
    if s["activation_state"] != "active":
        return
    if not s["owner"] and now >= s["owner_due"] and "unowned" not in s["flags"]:
        flag(s, "unowned")
        emit(db, s, now, "supervisor_required")
    _expire_unit(db, s, now)
    _escalate_checks(db, s, now)


def call_ended(db: Connection, s: CaseState, now: float, reached: bool) -> None:
    """Nobody at the desk was reached, so a person must phone them now. A later record can correct this."""
    if s["activation_state"] != "active" or s["assignment"] == "verified":
        return
    if not reached:
        flag(s, "call_not_answered")
        s["check"] = "escalated"
        emit(db, s, now, "check_escalated")
    elif "call_not_answered" in s["flags"]:
        unflag(s, "call_not_answered")
        s["check"] = "pending"
        s["check_due"] = now + STAFF_DELAY


# --- What people report. Each function returns the kind written to the evidence record ---


def check_read_back(db: Connection, s: CaseState, now: float, links: Links) -> None:
    """Compare what the call taker repeated with the car's estimate."""
    result, name = compare(s.get("journey"), s.get("read_back"))
    if result is None:
        return
    s["read_back_check"] = result
    if name:
        journey, heard = s["journey"] or {}, s["read_back"] or {}
        s["dispute"] = {
            "field": name,
            "recorded": journey[name]["value"],
            "heard": heard["direction" if name == "travel_direction" else name],
        }
        s["location_disputed"] = True
        flag(s, "read_back_conflict")
        hold_call(db, s, now)
        dispute_unit(s, links)
        reopen(s, now)
    elif result == "matched" and s.get("dispute"):
        # A corrected read-back ends only its own dispute. A held call still needs the coordinator.
        s["dispute"] = None
        s["location_disputed"] = False


def decide(c: Change) -> str:
    s, event = c.s, c.event
    require(event.activation_revision in (1, s["activation_revision"]), "Invalid activation revision")
    if s["activation_state"] == "countdown":
        if event.decision == "help_now":
            activate(c.db, s, c.now, "help_now", c.desks)
        else:
            s["activation_state"] = "cancelled"
            s["activation_revision"] = 2
        return str(event.decision)
    if event.decision == "help_now":
        return "help_now"
    flag(s, "late_cancellation_review")
    hold_call(c.db, s, c.now)
    reopen(s, c.now)
    return "late_cancellation_review"


def observe(c: Change) -> str:
    s, event = c.s, c.event
    if getattr(event, "kind", None) != "journey_context":
        s["response"] = event.response
        return "observations"
    require(event.location_revision == s["location"]["revision"], "Wrong location revision")
    s["journey"] = event.model_dump(mode="json", exclude={"kind"})
    if s["activation_state"] == "active":
        check_read_back(c.db, s, c.now, c.links)
    return "journey_context"


def follow_up(c: Change) -> str:
    s, action = c.s, str(c.event.action)
    if action == "accept":
        require(not s["owner"], "Already owned")
        s["owner"], s["owner_name"] = c.actor, c.event.name
        s["accepted_at"] = iso(c.now)
        return action
    require(s["owner"] == c.actor and c.event.reason, "Owner and reason required")
    unflag(s, "call_not_answered")
    if action == "close":
        hold_call(c.db, s, c.now)
        s["activation_state"] = "closed"
        s["activation_revision"] = 3
    elif s["assignment"] == "verified":
        s["check"] = "watching"
    elif s["assignment"] == "stale":
        # Only the dispatcher can reconfirm a unit. A coordinator's check buys time to phone them.
        s["check"] = "reconfirm"
        s["escalate_at"] = c.now + STAFF_DELAY
    else:
        s["check"] = "pending"
        s["check_due"] = c.now + STAFF_DELAY
    return action


def _assign(c: Change) -> None:
    s, event = c.s, c.event
    require(event.location_revision == s["location"]["revision"], "Wrong location revision")
    require(not s.get("location_disputed"), "Location unresolved")
    require(event.supersedes == s["assignment_event"], "Specify current assignment to replace")
    if s["assignment"] == "verified":
        # A replacement is a new promise, so the car must hear it even if the old unit was confirmed.
        s["status_sequence"] = s.get("status_sequence", 0) + 1
    s["unit"] = event.unit_id
    s["assignment_event"] = event.event_id
    s["assigned_revision"] = event.location_revision
    confirm_unit(s, c.now)


def _reconfirm(c: Change) -> None:
    require(c.s["assignment"] in ("verified", "stale"), "Unit is disputed, assign it again")
    confirm_unit(c.s, c.now)


def _cancel(c: Change) -> None:
    set_assignment(c.s, "cancelled")
    c.s["unit"] = c.s["assignment_event"] = None
    unflag(c.s, "unit_not_reconfirmed")
    reopen(c.s, c.now)


def dispatch(c: Change) -> str:
    s, event, kind = c.s, c.event, str(c.event.kind)
    require(event.dispatch_sequence == s["dispatch_sequence"] + 1, "Out-of-order dispatch")
    current = s["assignment_event"]
    if kind == "unit_assigned":
        _assign(c)
    else:
        same = current and current == event.supersedes and event.unit_id == s["unit"]
        require(same and event.location_revision == s["assigned_revision"], "Wrong assignment")
        _reconfirm(c) if kind == "unit_reconfirmed" else _cancel(c)
    c.links["supersedes"] = current
    s["dispatch_sequence"] = event.dispatch_sequence
    s["dispatch_at"] = iso(c.now)
    if kind != "unit_reconfirmed":
        s["notice_sequence"] = event.dispatch_sequence
        queue_text(c.db, s, c.now, current, event.unit_id)
    return kind


def report_readiness(c: Change) -> str:
    c.s["hospital_report"] = c.event.readiness
    if c.event.readiness != "ready":
        flag(c.s, "desk_review")
    return "hospital"


def record_intake(c: Change) -> str:
    c.s["intake"] = c.event.reference
    if c.event.read_back:
        c.s["read_back"] = c.event.read_back.model_dump()
        check_read_back(c.db, c.s, c.now, c.links)
    return "intake"


def release_desk(c: Change) -> str:
    s, call = c.s, c.s["call"] or {}
    require(s["owner"] == c.actor, "Accept responsibility first")
    require(not s.get("location_disputed"), "Resolve the location first")
    desk = next((d for d in c.desks if d.desk_id == c.event.desk_id and eligible(d)), None)
    require(desk, "Desk is not eligible")
    require(call["status"] in ("queued", "held", "blocked"), "Call already started")
    if desk:
        known = (o["distance_km"] for o in [call, *call["alternatives"]] if o["desk_id"] == desk.desk_id)
        distance = next(known, None)
        call.update(
            selection="coordinator",
            desk_id=desk.desk_id,
            desk_name=desk.name,
            distance_km=distance,
            reason=None,
        )
    unflag(s, "desk_selection_required")
    s["call_released_at"] = c.now
    set_call_status(c.db, s, c.now, "queued")
    return "desk"


def correct_location(c: Change) -> str:
    s, event = c.s, c.event
    require(s["owner"] == c.actor, "Accept responsibility first")
    require(event.location.revision == s["location"]["revision"] + 1, "Wrong revision")
    c.links["corrects"] = s.get("location_event", s["first_event"])
    s["location"] = event.location.model_dump(mode="json")
    s["location_event"] = event.event_id
    s["location_disputed"] = False
    # Journey context described the previous revision. It remains in the evidence record.
    s["journey"] = s["read_back"] = s["read_back_check"] = s["dispute"] = None
    hold_call(c.db, s, c.now)
    # Suggest a desk for the corrected scene. The coordinator must release the call.
    (s["call"] or {}).update(choose(c.desks, s["location"]))
    if s["unit"]:
        set_assignment(s, "disputed")
    reopen(s, c.now)
    return "location"


def record_claim(c: Change) -> str:
    """Something said on a call. It can raise doubt, but it can never confirm a unit."""
    s, claim = c.s, str(c.event.claim)
    if claim == "location_disputed":
        s["location_disputed"] = True
        s["dispute"] = None
        hold_call(c.db, s, c.now)
    if claim in ("dispatch_denied", "location_disputed"):
        dispute_unit(s, c.links)
    if claim != "unclear" and s["assignment"] not in ("verified", "stale"):
        reopen(s, c.now)
    return claim


OPERATIONS: dict[str, Callable[[Change], str]] = {
    "decision": decide,
    "observations": observe,
    "follow-up": follow_up,
    "dispatch": dispatch,
    "hospital": report_readiness,
    "intake": record_intake,
    "desk": release_desk,
    "location": correct_location,
    "claims": record_claim,
}
FROM_THE_CAR = ("decision", "observations")


def apply(c: Change, operation: str) -> None:
    require(c.s["activation_state"] in ("active", "countdown"), "Incident is terminal")
    c.links["trigger"] = c.s["first_event"]
    if operation not in FROM_THE_CAR:
        require(c.s["activation_state"] == "active", "Activation required")
        c.links = {"activation": c.s["activation_event"]}
    kind = OPERATIONS[operation](c)
    emit(c.db, c.s, c.now, kind, c.actor, c.event, c.links)
    advance(c.db, c.s, c.now, c.desks)
