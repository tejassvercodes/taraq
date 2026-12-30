"""Transitions run inside a SQLite write transaction. All timestamps are UTC."""
from datetime import datetime, timezone
from uuid import uuid4
from fastapi import HTTPException

from .selection import choose, compare, eligible

COUNTDOWN = 35
STAFF_DELAY = 30
MAX_UPLOAD_DELAY = 120  # synthetic exercise setting


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def require(condition, message):
    if not condition:
        raise HTTPException(409, message)


def initial(body, now):
    start = body.occurred_at.timestamp()
    require(start <= now + 2, "Trigger is in the future, check clock")
    require(body.location.revision == 1, "Initial location must have revision 1")
    require(not (body.cancelled_before_upload and body.trigger == "manual_sos"),
            "Manual SOS bypasses countdown")
    place = body.location.model_dump(mode="json")
    if place["observed_at"]:
        # The timestamps decide the age. A fix recorded after the trigger is not a pre-impact position.
        age = start - body.location.observed_at.timestamp()
        place["age_at_trigger_s"] = age if age >= 0 else None
    due = start + (COUNTDOWN if body.trigger == "simulated_impact" else 0)
    return dict(incident_id=body.incident_id, mode="training", activation_state="countdown",
                contact_digest=body.contact_digest, vehicle=body.vehicle.model_dump(), crash_time=iso(start),
                activation_revision=1, due=due, deadline_at=iso(due), trigger=body.trigger,
                location=place, response="unknown",
                medical_condition="unknown", intake=None, hospital_report="unknown",
                assignment="unconfirmed", unit=None, assignment_event=None, dispatch_sequence=0,
                owner=None, check="pending", flags=[], version=0, call=None)


def emit(db, s, now, kind, actor="system", event=None, links=None):
    s["version"] += 1
    eid = event.event_id if event else "sys-" + uuid4().hex
    data = event.model_dump_json() if event else "{}"
    db.execute("INSERT INTO evidence VALUES(?,?,?,?,?,?,?)",
               (s["incident_id"], eid, s["version"], iso(now), actor, kind, data))
    for relation, target in (links or {}).items():
        if target:
            db.execute("INSERT INTO edges VALUES(?,?,?,?)",
                       (s["incident_id"], eid, relation, target))
    return eid


def flag(s, name):
    if name not in s["flags"]:
        s["flags"].append(name)


def queue_sms(db,s,now,previous=None,unit=None):
    from hashlib import sha256
    kind={"unconfirmed":"alert","verified":"assigned","cancelled":"cancelled"}[s["assignment"]]
    event=previous if kind=="cancelled" else s.get("assignment_event") or s["activation_event"]
    job=sha256(repr((s["incident_id"],kind,event)).encode()).hexdigest()
    s.setdefault("sms_jobs",{})[job]=dict(kind=kind,event=event,unit=unit or s.get("unit"))
    s["sms_detail"]=dict(status="queued",at=iso(now),masked="unknown",reason="")
    if s.get("sms_provider")=="fast2sms":
        db.execute("INSERT OR IGNORE INTO jobs VALUES(?,?, 'SMS',?,?, 'queued',0)",
                   (job,s["incident_id"],s["dispatch_sequence"],now))
        s["contact_notifications"]["sms"]="queued"
        emit(db,s,now,"sms_queued")
        return
    if s.get("sms_provider")=="phone":
        s["contact_notifications"]["sms"]="skipped"
        s["sms_detail"].update(status="skipped",reason="Phone sending disabled")
        emit(db,s,now,"sms_skipped")
        return
    if not s.get("contact_digest") or not s.get("sms_consent"):
        s["contact_notifications"]["sms"]="skipped"
        s["sms_detail"].update(status="skipped",reason="No contact or consent")
        emit(db,s,now,"sms_withheld")
        return
    db.execute("INSERT OR IGNORE INTO jobs VALUES(?,?, 'SMS',?,?, 'queued',0)",
               (job,s["incident_id"],s["dispatch_sequence"],now))
    s["contact_notifications"]["sms"]="queued"
    emit(db,s,now,"sms_queued")


def activate(db, s, now, cause, desks, hold=False):
    s.update(activation_state="active", activation_revision=2, activated_at=iso(now),
             activation_reason=cause, owner_due=now + STAFF_DELAY, check_due=now + STAFF_DELAY)
    eid = emit(db, s, now, "incident_activated", links={"trigger": s["first_event"]})
    s["activation_event"] = eid
    if hold:
        flag(s, "stale_upload_review")
        s["check_due"] = now
    action = s["incident_id"] + ":2:first_call"
    choice = choose(desks, s["location"], s.get("location_disputed"))
    status = "held" if hold else "queued" if choice["desk_id"] else "blocked"
    s["call"] = dict(action_id=action, status=status, adapter="simulated", voice_agent="sarvam_hospital", **choice)
    if status == "blocked":
        flag(s, "desk_selection_required")
        s["check_due"] = now
    db.execute("INSERT INTO outbox VALUES(?,?,?,?)", (action, s["incident_id"], eid, status))
    if "channels" in s:
        s["contact_notifications"] = dict(call=status,sms="unknown")
        s["call"].update(voice_agent="dispatcher",adapter="sarvam" if s["channels"][0] else "simulated")
        s["activation_time"]=now
        queue_sms(db,s,now)
    elif s.get("contact_digest") and not hold and now - s["due"] <= 20:
        s["contact_notifications"] = {"call": "pending", "sms": "simulated"}
        db.execute("INSERT INTO contact_outbox VALUES(?,?,?)",
                   (s["incident_id"], now, "pending"))


def hold_call(db, s):
    if s["call"] and s["call"]["status"] == "queued":
        db.execute("UPDATE outbox SET status='held' WHERE incident=?", (s["incident_id"],))
        s["call"]["status"] = "held"


def reopen(s, now):
    if s["check"] != "due":
        s.update(check="pending", check_due=now)


def check_read_back(db, s, now, links):
    """Compare what the call taker repeated with the car's estimate."""
    result, field = compare(s.get("journey"), s.get("read_back"))
    if result is None:
        return
    s["read_back_check"] = result
    if result == "conflict":
        ours = s["journey"][field]["value"]
        heard = s["read_back"]["direction" if field == "travel_direction" else field]
        s["dispute"] = dict(field=field, recorded=ours, heard=heard)
        s["location_disputed"] = True
        flag(s, "read_back_conflict")
        hold_call(db, s)
        if s["unit"]:
            links["disputes"] = s["assignment_event"]
            s["assignment"] = "disputed"
        reopen(s, now)
    elif result == "matched" and s.get("dispute"):
        # A corrected read-back ends only its own dispute. A held call still needs the coordinator.
        s.update(dispute=None, location_disputed=False)


def advance(db, s, now, desks):
    if s["activation_state"] == "countdown" and now >= s["due"]:
        manual = s["trigger"] == "manual_sos"
        activate(db, s, now, "manual_sos" if manual else "countdown_expired", desks,
                 now - s["due"] > MAX_UPLOAD_DELAY)
    if s["activation_state"] != "active":
        return
    if not s["owner"] and now >= s["owner_due"] and "unowned" not in s["flags"]:
        flag(s, "unowned")
        emit(db, s, now, "supervisor_required")
    if s["check"] == "pending" and now >= s["check_due"]:
        s.update(check="due", escalate_at=s["check_due"] + STAFF_DELAY)
        emit(db, s, now, "check_existing_request")
    if s["check"] == "due" and now >= s["escalate_at"]:
        s["check"] = "escalated"
        flag(s, "unchecked")
        emit(db, s, now, "check_escalated")


def apply(db, s, now, actor, op, event, desks):
    state = s["activation_state"]
    require(state in ("active", "countdown"), "Incident is terminal")
    links = {"trigger": s["first_event"]}
    kind = op
    if op == "decision":
        require(event.activation_revision in (1, s["activation_revision"]), "Invalid activation revision")
        kind = event.decision
        if state == "countdown":
            if kind == "cancel_confirmed":
                s.update(activation_state="cancelled", activation_revision=2)
            else:
                activate(db, s, now, "help_now", desks)
        elif kind == "cancel_confirmed":
            kind = "late_cancellation_review"
            flag(s, kind)
            hold_call(db, s)
            reopen(s, now)
    elif op == "observations":
        if getattr(event, "kind", None) == "journey_context":
            require(event.location_revision == s["location"]["revision"], "Wrong location revision")
            kind = event.kind
            s["journey"] = event.model_dump(mode="json", exclude={"kind"})
            if state == "active":
                check_read_back(db, s, now, links)
        else:
            s["response"] = event.response
    else:
        require(state == "active", "Activation required")
        links = {"activation": s["activation_event"]}
        if op == "follow-up":
            kind = event.action
            if kind == "accept":
                require(not s["owner"], "Already owned")
                s.update(owner=actor, accepted_at=iso(now))
            else:
                require(s["owner"] == actor and event.reason, "Owner and reason required")
                if kind == "close":
                    hold_call(db, s)
                    s.update(activation_state="closed", activation_revision=3)
                else:
                    s.update(check="pending", check_due=now + STAFF_DELAY)
                    if s["assignment"] == "verified":
                        s["check"] = "resolved"
        elif op == "dispatch":
            kind = event.kind
            require(event.dispatch_sequence == s["dispatch_sequence"] + 1, "Out-of-order dispatch")
            current = s["assignment_event"]
            if kind == "unit_assigned":
                require(event.location_revision == s["location"]["revision"], "Wrong location revision")
                require(not s.get("location_disputed"), "Location unresolved")
                require(event.supersedes == current, "Specify current assignment to replace")
                s.update(assignment="verified", unit=event.unit_id, assignment_event=event.event_id,
                         assigned_revision=event.location_revision, check="resolved")
            else:
                require(current and current == event.supersedes and event.unit_id == s["unit"]
                        and event.location_revision == s["assigned_revision"], "Wrong assignment")
                s.update(assignment="cancelled", unit=None, assignment_event=None)
                reopen(s, now)
            links["supersedes"] = current
            s["dispatch_sequence"] = event.dispatch_sequence
            s["dispatch_at"]=iso(now)
            if "channels" in s:queue_sms(db,s,now,current,event.unit_id)
        elif op == "hospital":
            s["hospital_report"] = event.readiness
            if event.readiness != "ready":
                flag(s, "desk_review")
        elif op == "intake":
            s["intake"] = event.reference
            if event.read_back:
                s["read_back"] = event.read_back.model_dump()
                check_read_back(db, s, now, links)
        elif op == "desk":
            require(s["owner"] == actor, "Accept responsibility first")
            require(not s.get("location_disputed"), "Resolve the location first")
            desk = next((d for d in desks if d.desk_id == event.desk_id), None)
            require(desk and eligible(desk), "Desk is not eligible")
            require(s["call"]["status"] in ("queued", "held", "blocked"), "Call already started")
            s["call"].update(status="queued", selection="coordinator", desk_id=desk.desk_id, desk_name=desk.name,
                             distance_km=next((o["distance_km"] for o in [s["call"], *s["call"]["alternatives"]]
                                               if o["desk_id"] == desk.desk_id), None), reason=None)
            s["flags"] = [f for f in s["flags"] if f != "desk_selection_required"]
            db.execute("UPDATE outbox SET status='queued' WHERE incident=?", (s["incident_id"],))
        elif op == "location":
            require(s["owner"] == actor, "Accept responsibility first")
            require(event.location.revision == s["location"]["revision"] + 1, "Wrong revision")
            links["corrects"] = s.get("location_event", s["first_event"])
            # Journey context described the previous revision. It remains in the evidence history.
            s.update(location=event.location.model_dump(mode="json"), location_disputed=False,
                     location_event=event.event_id, journey=None, read_back=None,
                     read_back_check=None, dispute=None)
            hold_call(db, s)
            # Suggest a desk for the corrected scene. The coordinator must release the call.
            s["call"].update(choose(desks, s["location"]))
            if s["unit"]:
                s["assignment"] = "disputed"
            reopen(s, now)
        elif op == "claims":
            kind = event.claim
            if kind == "location_disputed":
                s.update(location_disputed=True, dispute=None)
                hold_call(db, s)
            if kind in ("dispatch_denied", "location_disputed") and s["unit"]:
                links["disputes"] = s["assignment_event"]
                s["assignment"] = "disputed"
            if kind != "unclear" and s["assignment"] != "verified":
                reopen(s, now)
        else:
            raise HTTPException(400, "Unsupported action")
    emit(db, s, now, kind, actor, event, links)
    advance(db, s, now, desks)
