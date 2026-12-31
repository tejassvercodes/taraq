"""Texts to the one trusted contact.

A text is reserved in the database before the provider is contacted, so a crash can never send it twice.
"""

from hashlib import sha256
from sqlite3 import Connection, Row
from typing import TYPE_CHECKING, Any, NamedTuple

import httpx

from .allowance import available
from .cases import emit, fetch, iso, save
from .fast2sms import render, submit
from .settings import Settings
from .state import CaseState, TextKind, TextStatus

if TYPE_CHECKING:
    from .store import Store

AT_ONCE = 20
WINDOW = 60  # seconds before an update is too old to send
KINDS: dict[str, TextKind] = {"unconfirmed": "alert", "verified": "assigned", "cancelled": "cancelled"}


class Text(NamedTuple):
    row: Row
    number: str
    message: str


def notice_sequence(s: CaseState) -> int:
    """The latest dispatch the contact is told about. Reconfirming a unit sends nothing."""
    return s.get("notice_sequence", s["dispatch_sequence"])


def queue_text(
    db: Connection, s: CaseState, now: float, previous: str | None = None, unit: str | None = None
) -> None:
    kind = KINDS[s["assignment"]]
    event = previous if kind == "cancelled" else s.get("assignment_event") or s["activation_event"]
    job = sha256(repr((s["incident_id"], kind, event)).encode()).hexdigest()
    s.setdefault("sms_jobs", {})[job] = {"kind": kind, "event": event, "unit": unit or s.get("unit")}
    s["sms_detail"] = {"status": "queued", "at": iso(now), "masked": "unknown", "reason": ""}
    s["contact_notifications"]["sms"] = "queued"
    db.execute(
        "INSERT OR IGNORE INTO jobs VALUES(?,?,'SMS',?,?,'queued',0)",
        (job, s["incident_id"], s["dispatch_sequence"], now),
    )
    emit(db, s, now, "sms_queued")


def update(
    db: Connection,
    s: CaseState,
    row: Row,
    now: float,
    status: TextStatus,
    reason: str,
    mask: str | None = None,
    message: str | None = None,
) -> None:
    db.execute(
        "UPDATE jobs SET status=?,live=CASE WHEN ?='sending' THEN 1 ELSE live END WHERE id=?",
        (status, status, row["id"]),
    )
    entries = s.setdefault("messages", [])
    entry = next((m for m in entries if m["id"] == row["id"]), None)
    if entry is None:
        entry = {"id": row["id"], "seq": row["seq"], "text": message or "Withheld"}
        entries.append(entry)
    detail = {
        "status": status,
        "at": iso(now),
        "masked": mask or entry.get("masked", "unknown"),
        "reason": reason,
    }
    entry.update(detail)
    if row["seq"] == notice_sequence(s):
        s["contact_notifications"]["sms"] = status
        s["sms_detail"] = detail
    emit(db, s, now, "sms_" + status, s.get("sms_provider", "simulated"))
    save(db, s)


def _why_not(s: CaseState, row: Row, now: float, settings: Settings, meta: dict[str, Any]) -> str | None:
    """The first reason this text must not go out, or None."""
    live = settings.provider == "fast2sms"
    changed = s.get("sms_provider") != settings.provider or live and not (settings.sms and s["channels"][1])
    reviewed = s["activation_state"] != "active" or "late_cancellation_review" in s["flags"]
    expired = now - row["created"] > WINDOW or "stale_upload_review" in s["flags"]
    outdated = s.get("location_disputed") or notice_sequence(s) != row["seq"] or not meta
    checks = (
        (changed, "LIVE_SMS disabled or SMS_PROVIDER changed"),
        (not s.get("contact_digest"), "No contact saved"),
        (not s.get("sms_consent"), "No consent or consent withdrawn"),
        (live and s.get("contact_digest") not in settings.sms_numbers, "Recipient not approved"),
        (reviewed, "Incident inactive or under review"),
        (expired, "Expired update"),
        (outdated, "Outdated or disputed update"),
        (KINDS.get(s["assignment"]) != meta.get("kind"), "Assignment changed"),
        (
            meta.get("kind") == "assigned" and meta.get("event") != s["assignment_event"],
            "Unit replaced",
        ),
    )
    return next((reason for blocked, reason in checks if blocked), None)


def reserve(store: "Store") -> Text | None:
    """Decide what happens to the next queued text. Only a live one is returned for sending."""
    settings = store.settings
    with store.transaction(True) as db:
        row = db.execute(
            "SELECT * FROM jobs WHERE channel='SMS' AND status='queued' ORDER BY rowid LIMIT 1"
        ).fetchone()
        if not row:
            return None
        s, now = fetch(db, row["incident"]), store.clock()
        meta = s.get("sms_jobs", {}).get(row["id"], {})
        number = settings.sms_numbers.get(s.get("contact_digest") or "", "")
        mask = "**" + number[-2:] if number else "unknown"
        reason = _why_not(s, row, now, settings, meta)
        live = settings.provider == "fast2sms"
        if not reason and live and not available(db, settings, "SMS", row["incident"]):
            reason = "SMS limit reached"
        if reason:
            update(db, s, row, now, "skipped", reason, mask)
            return None
        message = render(s, meta["kind"], meta["unit"])
        update(db, s, row, now, "sending" if live else "simulated", "", mask, message)
        return Text(row, number, message) if live else None


def send_next(store: "Store", transport: httpx.BaseTransport | None = None) -> None:
    text = reserve(store)
    if not text:
        return
    status, reason = submit(store.settings, text.number, text.message, transport)
    with store.transaction(True) as db:
        update(db, fetch(db, text.row["incident"]), text.row, store.clock(), status, reason)


def send_all(store: "Store") -> int:
    with store.transaction() as db:
        query = "SELECT count(*) FROM jobs WHERE channel='SMS' AND status='queued'"
        waiting: int = db.execute(query).fetchone()[0]
    for _ in range(min(waiting, AT_ONCE)):
        send_next(store)
    return waiting


def recover(store: "Store") -> None:
    """After a restart, a text that was being sent is marked unknown. It is never sent again."""
    with store.transaction(True) as db:
        for row in db.execute("SELECT * FROM jobs WHERE channel='SMS' AND status='sending'").fetchall():
            if db.execute("SELECT 1 FROM cases WHERE id=?", (row["incident"],)).fetchone():
                s = fetch(db, row["incident"])
                update(db, s, row, store.clock(), "unknown", "Interrupted during send. Do not retry")
            else:
                db.execute("UPDATE jobs SET status='unknown' WHERE id=?", (row["id"],))


def withdraw(store: "Store", incident: str) -> dict[str, bool]:
    with store.transaction(True) as db:
        s = fetch(db, incident)
        if s.get("sms_consent"):
            s["sms_consent"] = False
            emit(db, s, store.clock(), "sms_consent_removed", "vehicle")
            save(db, s)
    return {"withdrawn": True}
