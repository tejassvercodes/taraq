"""SQLite storage. Every change to an incident happens in one write transaction."""

import json
import logging
import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from fastapi import HTTPException

from .cases import Database, emit, fetch, iso, require, save
from .changes import Changes
from .directory import HospitalDesk
from .engine import Change, advance, apply, initial
from .models import Event, Incident
from .settings import Settings
from .state import CaseState
from .views import overdue, public

logger = logging.getLogger("taraq.store")
RETRY_UNREADABLE = 60

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS cases (
 id TEXT PRIMARY KEY, source TEXT, trigger_id TEXT, state TEXT, next_due REAL, activation_state TEXT,
 UNIQUE(source, trigger_id)
);
CREATE INDEX IF NOT EXISTS scheduled ON cases(next_due);
CREATE INDEX IF NOT EXISTS active_cases ON cases(activation_state);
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
CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY, incident TEXT, channel TEXT, seq INTEGER, created REAL, status TEXT, live INTEGER,
 UNIQUE(incident,channel,seq)
);
CREATE TABLE IF NOT EXISTS prior_sms_allowance (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), reset_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS prior_call_allowance (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), reset_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS impacts (
 id TEXT PRIMARY KEY, created REAL NOT NULL, result TEXT, reason TEXT, reported REAL
);
"""


def _signature(role: str, operation: str, event: Event) -> str:
    """Identifies a request, so the same event sent twice gets the same answer.

    Fields added after the first release are left out when unset, so older requests still match.
    """
    data = event.model_dump(mode="json")
    for name in ("contact_digest", "sms_consent", "name"):
        if not data.get(name):
            data.pop(name, None)
    return json.dumps([role, operation, data], sort_keys=True)


class Store:
    timeout = 5.0

    def __init__(
        self,
        path: Path | str,
        clock: Callable[[], float] = time.time,
        desks: Sequence[HospitalDesk] = (),
        settings: Settings | None = None,
    ) -> None:
        self.path, self.clock, self.desks = path, clock, desks
        self.settings = settings or Settings({})
        self.changes = Changes()
        # Kept open so SQLite does not delete and rebuild its log after every request.
        self.keeper = sqlite3.connect(path, timeout=self.timeout, check_same_thread=False)
        self._upgrade()
        self.keeper.executescript(SCHEMA)

    def _upgrade(self) -> None:
        """The first release had no column for the state, so every list read every incident."""
        columns = [row[1] for row in self.keeper.execute("PRAGMA table_info(cases)")]
        if columns and "activation_state" not in columns:
            with self.keeper as db:
                db.execute("ALTER TABLE cases ADD COLUMN activation_state TEXT")
                db.execute(
                    """UPDATE cases SET activation_state=json_extract(state,'$.activation_state')
                    WHERE json_valid(state)"""
                )

    def close(self) -> None:
        self.keeper.close()

    @contextmanager
    def transaction(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=self.timeout, factory=Database)) as db:
            with db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
            for incident in db.changed:
                self.changes.publish(incident)

    def tick(self) -> None:
        """Move on every incident whose time has come."""
        with self.transaction(True) as db:
            now = self.clock()
            for row in db.execute("SELECT id,state FROM cases WHERE next_due<=?", (now,)).fetchall():
                # One damaged incident must never stop the timers of the others.
                db.execute("SAVEPOINT incident")
                try:
                    s = cast(CaseState, json.loads(row["state"]))
                    advance(db, s, now, self.desks)
                    save(db, s)
                except (ValueError, TypeError, KeyError) as error:
                    db.execute("ROLLBACK TO incident")
                    db.execute("UPDATE cases SET next_due=? WHERE id=?", (now + RETRY_UNREADABLE, row["id"]))
                    logger.error("Incident %s cannot be read: %s", row["id"], type(error).__name__)
                db.execute("RELEASE incident")

    def write(self, role: str, incident: str, operation: str, event: Event) -> dict[str, Any]:
        signature = _signature(role, operation, event)
        with self.transaction(True) as db:
            old = db.execute(
                "SELECT request,result FROM requests WHERE incident=? AND event=?", (incident, event.event_id)
            ).fetchone()
            if old:
                require(old["request"] == signature, "Event ID already used with different data")
                return cast(dict[str, Any], json.loads(old["result"]))
            require(not event.event_id.startswith("sys-"), "Reserved event prefix")
            now = self.clock()
            if isinstance(event, Incident):
                s, result = self._create(db, now, role, event)
            else:
                s = fetch(db, incident)
                advance(db, s, now, self.desks)
                apply(Change(db, s, now, role, event, self.desks), operation)
                result = public(s, role)
            save(db, s)
            db.execute(
                "INSERT INTO requests VALUES(?,?,?,?)",
                (incident, event.event_id, signature, json.dumps(result)),
            )
            return result

    def _create(
        self, db: sqlite3.Connection, now: float, role: str, event: Incident
    ) -> tuple[CaseState, dict[str, Any]]:
        s = initial(event, now)
        s["sms_provider"] = self.settings.provider
        s["channels"] = [self.settings.calls, self.settings.sms]
        try:
            db.execute(
                "INSERT INTO cases(id,source,trigger_id) VALUES(?,?,?)",
                (event.incident_id, event.source_id, event.trigger_id),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Duplicate incident or trigger, replay original request") from None
        s["first_event"] = emit(db, s, now, "stored", role, event)
        if event.cancelled_before_upload:
            s["activation_state"] = "cancelled"
            s["activation_revision"] = 2
            emit(db, s, now, "cancelled_locally", links={"trigger": event.event_id})
        else:
            advance(db, s, now, self.desks)
        return s, {
            "incident_id": event.incident_id,
            "receipt_id": uuid4().hex,
            "event_id": event.event_id,
            "status": "stored",
            "server_sequence": s["version"],
            "committed_at": iso(now),
            "activation_state": s["activation_state"],
            "activation_revision": s["activation_revision"],
            "deadline_at": s["deadline_at"],
        }

    def snapshot(self, role: str, incident: str) -> dict[str, Any]:
        with self.transaction() as db:
            return public(fetch(db, incident), role)

    def queue(self, role: str) -> list[dict[str, Any]]:
        with self.transaction() as db:
            rows = db.execute(
                "SELECT id,state FROM cases WHERE activation_state='active' ORDER BY rowid"
            ).fetchall()
        cases = []
        for row in rows:
            try:
                s = json.loads(row["state"])
                cases.append((overdue(s) is None, public(s, role)))
            except (ValueError, TypeError, KeyError) as error:
                logger.error("Incident %s cannot be listed: %s", row["id"], type(error).__name__)
        # Overdue ones first, and otherwise in the order they arrived.
        return [case for _, case in sorted(cases, key=lambda entry: entry[0])]

    def history(self, incident: str, after: int) -> list[dict[str, Any]]:
        with self.transaction() as db:
            fetch(db, incident)
            rows = db.execute(
                """SELECT seq,event,actor,kind,recorded_at FROM evidence
                WHERE incident=? AND seq>? ORDER BY seq LIMIT 200""",
                (incident, after),
            )
            events = [dict(row) for row in rows]
            for entry in events:
                links = db.execute(
                    "SELECT relation,target FROM edges WHERE incident=? AND event=?",
                    (incident, entry["event"]),
                )
                entry["links"] = {row["relation"]: row["target"] for row in links}
            return events
