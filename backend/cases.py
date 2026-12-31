"""Read, change and save one incident inside an open transaction."""

import json
from datetime import datetime, timezone
from sqlite3 import Connection
from typing import Any, cast
from uuid import uuid4

from fastapi import HTTPException

from .models import Event
from .state import CaseState, Links


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def require(condition: object, message: str) -> None:
    if not condition:
        raise HTTPException(409, message)


def flag(s: CaseState, name: str) -> None:
    if name not in s["flags"]:
        s["flags"].append(name)


def unflag(s: CaseState, name: str) -> None:
    s["flags"] = [f for f in s["flags"] if f != name]


def emit(
    db: Connection,
    s: CaseState,
    now: float,
    kind: str,
    actor: str = "system",
    event: Event | None = None,
    links: Links | None = None,
) -> str:
    """Add one line to the evidence record. Lines are never changed or removed."""
    s["version"] += 1
    event_id = event.event_id if event else "sys-" + uuid4().hex
    data = event.model_dump_json() if event else "{}"
    db.execute(
        "INSERT INTO evidence VALUES(?,?,?,?,?,?,?)",
        (s["incident_id"], event_id, s["version"], iso(now), actor, kind, data),
    )
    for relation, target in (links or {}).items():
        if target:
            db.execute("INSERT INTO edges VALUES(?,?,?,?)", (s["incident_id"], event_id, relation, target))
    return event_id


def next_due(s: CaseState) -> float | None:
    """When the timer must look at this incident again."""
    if s["activation_state"] == "countdown":
        return s["due"]
    if s["activation_state"] != "active":
        return None
    times = []
    if not s["owner"] and "unowned" not in s["flags"]:
        times.append(s["owner_due"])
    if s["check"] == "pending":
        times.append(s["check_due"])
    if s["check"] in ("due", "reconfirm"):
        times.append(s["escalate_at"])
    if s["assignment"] == "verified":
        times.append(s.get("reconfirm_at", 0))
    return min(times, default=None)


class Database(Connection):
    """A connection that remembers which incidents it saved, so open pages can be told afterwards."""

    def __init__(self, *args: Any, **options: Any) -> None:
        super().__init__(*args, **options)
        self.changed: set[str] = set()


def save(db: Connection, s: CaseState) -> None:
    db.execute(
        "UPDATE cases SET state=?,next_due=?,activation_state=? WHERE id=?",
        (json.dumps(s), next_due(s), s["activation_state"], s["incident_id"]),
    )
    if isinstance(db, Database):
        db.changed.add(s["incident_id"])


def fetch(db: Connection, incident: str) -> CaseState:
    row = db.execute("SELECT state FROM cases WHERE id=?", (incident,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown incident")
    return cast(CaseState, json.loads(row[0]))
