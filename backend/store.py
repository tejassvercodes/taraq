import json
import sqlite3
import time
from contextlib import contextmanager, closing
from uuid import uuid4

from fastapi import HTTPException
from .engine import advance, apply, emit, initial, iso, require

SCHEMA = """
CREATE TABLE IF NOT EXISTS prior_sms_allowance (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), reset_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS prior_call_allowance (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), reset_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS impacts (
 id TEXT PRIMARY KEY, created REAL NOT NULL, result TEXT, reason TEXT, reported REAL
);
CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY,incident TEXT,channel TEXT,seq INTEGER,created REAL,status TEXT,live INTEGER,
 UNIQUE(incident,channel,seq)
);
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS cases (
 id TEXT PRIMARY KEY, source TEXT, trigger_id TEXT, state TEXT, next_due REAL,
 UNIQUE(source, trigger_id)
);
CREATE INDEX IF NOT EXISTS scheduled ON cases(next_due);
CREATE TABLE IF NOT EXISTS evidence (
 incident TEXT, event TEXT, seq INTEGER, recorded_at TEXT, actor TEXT, kind TEXT, payload TEXT,
 PRIMARY KEY(incident,event), UNIQUE(incident,seq)
);
CREATE TABLE IF NOT EXISTS edges (
 incident TEXT, event TEXT, relation TEXT, target TEXT,
 PRIMARY KEY(incident,event,relation),
 FOREIGN KEY(incident,event) REFERENCES evidence(incident,event),
 FOREIGN KEY(incident,target) REFERENCES evidence(incident,event)
);
CREATE TABLE IF NOT EXISTS requests (
 incident TEXT, event TEXT, request TEXT, result TEXT, PRIMARY KEY(incident,event)
);
CREATE TABLE IF NOT EXISTS outbox (
 action TEXT PRIMARY KEY, incident TEXT UNIQUE, activation TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS contact_outbox (
 incident TEXT PRIMARY KEY, queued_at REAL, status TEXT
);
"""


def public(s, role):
    fields = {"incident_id", "version", "mode", "activation_state", "activation_revision",
              "deadline_at", "activated_at", "medical_condition"}
    if role in ("supervisor", "coordinator"):
        fields.update(("location", "location_disputed", "journey", "read_back", "read_back_check", "dispute", "response", "intake", "assignment", "unit",
                       "assignment_event", "owner", "check", "flags", "call", "hospital_report",
                       "accepted_at", "activation_reason", "dispatch_sequence"))
    if role in ("vehicle", "dispatcher", "intake"):
        fields.update(("location", "location_disputed", "assignment", "owner"))
    if role in ("coordinator","supervisor","dispatcher","vehicle"):
        fields.update(("journey","crash_time","unit","dispatch_sequence","dispatch_at"))
    if role in ("coordinator","supervisor"):
        fields.update(("vehicle","reports","messages","provider"))
    if role == "intake":
        fields.update(("journey", "read_back_check", "dispute"))
    if role == "dispatcher":
        fields.update(("assignment_event", "dispatch_sequence", "unit", "assigned_revision"))
    if role in ("vehicle","coordinator","supervisor"):
        fields.add("sms_detail")
    if role == "vehicle":
        fields.update(("call", "response", "hospital_report", "contact_notifications"))
    if role in ("coordinator", "supervisor"):
        fields.add("contact_notifications")
    if role == "hospital":
        fields.add("hospital_report")
    result={k: v for k, v in s.items() if k in fields}
    if (role=="vehicle" and s.get("voice_reply") and s["assignment"]=="unconfirmed"
            and s["activation_state"]=="active" and not s.get("location_disputed")
            and s["provider"]["revision"]==s["location"]["revision"]
            and s["provider"]["status"]=="completed"):
        result["voice_reply"]=s["voice_reply"]
    if role=="dispatcher":
        result["reports"]=s.get("reports",[])
        if s.get("call"):
            result["call"]={k:s["call"].get(k) for k in ("adapter","status","desk_name")}
        if s.get("provider"):
            result["provider"]={k:s["provider"].get(k) for k in ("updated","status","answer_source")}
            if s["provider"].get("error_detail"):
                result["provider"]["error_detail"]=s["provider"]["error_detail"]
    return result


def save(db, s):
    times = []
    if s["activation_state"] == "countdown":
        times.append(s["due"])
    if s["activation_state"] == "active":
        if not s["owner"] and "unowned" not in s["flags"]:
            times.append(s["owner_due"])
        if s["check"] in ("pending", "due"):
            times.append(s["check_due"] if s["check"] == "pending" else s["escalate_at"])
    db.execute("UPDATE cases SET state=?,next_due=? WHERE id=?",
               (json.dumps(s), min(times, default=None), s["incident_id"]))


def fetch(db, iid):
    row = db.execute("SELECT state FROM cases WHERE id=?", (iid,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown incident")
    return json.loads(row[0])


class Store:
    def __init__(self, path, clock=time.time, desks=()):
        self.path, self.clock, self.desks = path, clock, desks
        with self.transaction() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def transaction(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def tick(self):
        with self.transaction(True) as db:
            now = self.clock()
            rows = db.execute("SELECT state FROM cases WHERE next_due<=?", (now,)).fetchall()
            for row in rows:
                s = json.loads(row[0])
                advance(db, s, now, self.desks)
                save(db, s)

    def write(self, role, iid, op, event):
        data = event.model_dump(mode="json")
        if op == "create" and data.get("contact_digest") is None:
            data.pop("contact_digest", None)
        if op=="create" and not data.get("sms_consent"): data.pop("sms_consent",None)
        signature = json.dumps([role, op, data], sort_keys=True)
        with self.transaction(True) as db:
            now = self.clock()
            old = db.execute("SELECT request,result FROM requests WHERE incident=? AND event=?",
                             (iid, event.event_id)).fetchone()
            if old:
                require(old[0] == signature, "Event ID already used with different data")
                return json.loads(old[1])
            require(not event.event_id.startswith("sys-"), "Reserved event prefix")
            if op == "create":
                s = initial(event, now)
                if getattr(self,"settings",None):
                    s["sms_provider"]=self.settings.provider
                    s["sms_consent"]=event.sms_consent
                    s["channels"] = [self.settings.calls,self.settings.sms]
                try:
                    db.execute("INSERT INTO cases(id,source,trigger_id) VALUES(?,?,?)",
                               (iid, event.source_id, event.trigger_id))
                except sqlite3.IntegrityError:
                    raise HTTPException(409, "Duplicate incident or trigger, replay original request")
                s["first_event"] = emit(db, s, now, "stored", role, event)
                if event.cancelled_before_upload:
                    s.update(activation_state="cancelled", activation_revision=2)
                    emit(db, s, now, "cancelled_locally", links={"trigger": event.event_id})
                else:
                    advance(db, s, now, self.desks)
                result = dict(incident_id=iid, receipt_id=uuid4().hex, event_id=event.event_id,
                              status="stored", server_sequence=s["version"], committed_at=iso(now),
                              activation_state=s["activation_state"], activation_revision=s["activation_revision"],
                              deadline_at=s["deadline_at"])
            else:
                s = fetch(db, iid)
                advance(db, s, now, self.desks)
                apply(db, s, now, role, op, event, self.desks)
                result = public(s, role)
            save(db, s)
            db.execute("INSERT INTO requests VALUES(?,?,?,?)",
                       (iid, event.event_id, signature, json.dumps(result)))
            return result

    def _contact_status(self, db, state, status):
        db.execute("UPDATE contact_outbox SET status=? WHERE incident=?",
                   (status, state["incident_id"]))
        state["contact_notifications"]["call"] = status
        emit(db, state, self.clock(), "contact_call_" + status)
        save(db, state)

    def claim_contact_call(self, approved_digest, enabled):
        with self.transaction(True) as db:
            row = db.execute("""SELECT incident, queued_at FROM contact_outbox
                                WHERE status='pending' ORDER BY queued_at LIMIT 1""").fetchone()
            if row is None:
                return None
            state = fetch(db, row["incident"])
            if state["activation_state"] != "active" or "late_cancellation_review" in state["flags"]:
                status = "suppressed"
            elif self.clock() - row["queued_at"] > 20:
                status = "expired"
            elif not enabled:
                status = "disabled"
            elif state["contact_digest"] != approved_digest:
                status = "contact_not_approved"
            else:
                # Reserve the single attempt before making any network request.
                status = "result_unknown"
            self._contact_status(db, state, status)
            return row["incident"] if status == "result_unknown" else None

    def finish_contact_call(self, iid, status):
        with self.transaction(True) as db:
            self._contact_status(db, fetch(db, iid), status)

    def reserve_desk_call(self, iid, approved_desk, revision):
        with self.transaction(True) as db:
            state = fetch(db, iid)
            call = state.get("call") or {}
            require(state["activation_state"] == "active" and state["owner"] == "coordinator",
                    "Accept an active incident first")
            require(not state.get("location_disputed") and "late_cancellation_review" not in state["flags"],
                    "Resolve the incident hold first")
            require(state["location"]["revision"] == revision, "Refresh the location before calling")
            require(call.get("status") == "queued" and call.get("desk_id") == approved_desk,
                    "No queued call to the approved exercise desk")
            require("exercise_call" not in call, "Exercise call already attempted")
            # The reservation survives timeouts and process interruption. Never retry automatically.
            call["exercise_call"] = {"status": "result_unknown", "location_revision": revision,
                                     "reserved_at": iso(self.clock())}
            emit(db, state, self.clock(), "desk_exercise_call_reserved", actor="coordinator")
            save(db, state)
            cause = {
                "countdown_expired": "Possible crash, no response before the 35-second countdown expired.",
                "help_now": "Occupant requested help during the crash countdown.",
                "manual_sos": "Manual SOS was activated. A collision has not been confirmed.",
            }[state["activation_reason"]]
            location = state["location"]
            scene = {
                "fix": "A GPS fix was available to the coordinator. Exact scene coordinates are withheld in this exercise.",
                "landmark_only": "The coordinator has a landmark report only. Exact scene coordinates are unknown.",
                "missing": "Scene location is unknown.",
            }[location["status"]]
            return {"taraq_case": iid, "taraq_trigger": cause, "taraq_scene": scene}

    def finish_desk_call(self, iid, status, attempt_id):
        with self.transaction(True) as db:
            state = fetch(db, iid)
            state["call"]["exercise_call"]["status"] = status
            if attempt_id is not None:
                state["call"]["exercise_call"]["attempt_id"] = attempt_id
            emit(db, state, self.clock(), "desk_exercise_call_" + status)
            save(db, state)
            return public(state, "coordinator")

    def record_desk_outcome(self, iid, attempt_id, outcome):
        with self.transaction(True) as db:
            state = fetch(db, iid)
            call = state["call"]["exercise_call"]
            require(call.get("attempt_id") == attempt_id, "Exercise attempt changed")
            if call.get("provider_outcome") != outcome:
                call["provider_outcome"] = outcome
                emit(db, state, self.clock(), "desk_exercise_outcome_recorded", actor="coordinator")
                save(db, state)
            return public(state, "coordinator")

    def snapshot(self, role, iid):
        with self.transaction() as db:
            return public(fetch(db, iid), role)

    def queue(self, role):
        with self.transaction() as db:
            states = (json.loads(r[0]) for r in db.execute("SELECT state FROM cases"))
            return [public(s, role) for s in states if s["activation_state"] == "active"]

    def history(self, iid, after):
        with self.transaction() as db:
            fetch(db, iid)
            rows = db.execute("""SELECT seq,event,actor,kind,recorded_at FROM evidence
                              WHERE incident=? AND seq>? ORDER BY seq LIMIT 200""", (iid, after))
            events = [dict(row) for row in rows]
            for entry in events:
                entry["links"] = dict(db.execute(
                    "SELECT relation,target FROM edges WHERE incident=? AND event=?", (iid, entry["event"])))
            return events
