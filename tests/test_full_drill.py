"""Replay a drill that uses every operation and compare it with a saved recording.

Set TARAQ_RECORD=1 to save a new recording after a deliberate change of behaviour.
"""

import json
import os
import re
from pathlib import Path

from fastapi.testclient import TestClient
from helpers import BASE, KEYS, STAMP, START, auth

from backend import dialler, texts
from backend.main import create_app

RECORDING = Path(__file__).parent / "recordings" / "full_drill.json"
FIX = dict(
    status="fix", latitude=20.4625, longitude=85.9832, accuracy_m=9, source="simulator", observed_at=STAMP
)
JOURNEY = dict(
    kind="journey_context",
    location_revision=1,
    observed_at=STAMP,
    age_at_trigger_s=1,
    accuracy_m=9,
    supporting_observations=["p1", "p2"],
    map_version="m1",
    road=dict(value="NH-16", status="estimated"),
    travel_direction=dict(value="towards Cuttack", status="estimated"),
)


def unit(kind, sequence, name, revision=1, supersedes=None):
    return (
        "dispatch",
        "dispatcher",
        dict(
            kind=kind,
            unit_id=name,
            dispatch_sequence=sequence,
            occurred_at=STAMP,
            location_revision=revision,
            supersedes=supersedes,
        ),
    )


def step(op, role, **body):
    return op, role, body


NEAR = [
    step("observations", "vehicle", **JOURNEY),
    step("observations", "vehicle", response="no_reply_detected"),
    35,
    step("follow-up", "coordinator", action="check", reason="not the owner yet"),
    step("follow-up", "coordinator", action="accept", name="Asha"),
    step("claims", "voice", claim="dispatch_reported", quote="sending one", evidence_turn="t1"),
    unit("unit_assigned", 1, "U1"),
    step("follow-up", "coordinator", action="check", reason="asked the desk"),
    60,
    unit("unit_reconfirmed", 2, "U1", supersedes="step-6"),
    121,
    30,
    step("follow-up", "coordinator", action="check", reason="phoned the dispatcher"),
    30,
    unit("unit_reconfirmed", 3, "U1", supersedes="step-6"),
    unit("unit_assigned", 4, "U2", supersedes="step-6"),
    unit("unit_cancelled", 5, "U2", supersedes="step-15"),
    unit("unit_cancelled", 6, "U2", supersedes="step-15"),
    1,
    1,
    step("intake", "intake", reference="R-1", read_back=dict(road="NH 16", direction="towards Balasore")),
    step("intake", "intake", reference="R-1", read_back=dict(road="NH 16", direction="towards Bhubaneswar")),
    step("claims", "voice", claim="location_disputed", quote="wrong place", evidence_turn="t2"),
    unit("unit_assigned", 6, "U3"),
    step(
        "location",
        "coordinator",
        reason="confirmed by phone",
        location=dict(status="landmark_only", landmark="Manguli toll", revision=2, source="coordinator"),
    ),
    unit("unit_assigned", 6, "U3", revision=2),
    step("claims", "voice", claim="dispatch_denied", quote="no unit", evidence_turn="t3"),
    step("decision", "vehicle", decision="cancel_confirmed", activation_revision=2, channel="touch"),
    step("hospital", "hospital", readiness="unavailable"),
    step("follow-up", "coordinator", action="close", reason="finished"),
    step("hospital", "hospital", readiness="ready"),
]
FAR = [
    0,
    40,
    step("follow-up", "coordinator", action="accept", name="Asha"),
    step("desk", "coordinator", desk_id="NOT-A-DESK", reason="typing error"),
    step("desk", "coordinator", desk_id="SIM-DESK-A", reason="nearest known"),
    1,
]


def tidy(value):
    """Random IDs differ on every run."""
    text = json.dumps(value, sort_keys=True)
    text = re.sub(r'"(sys-)?[0-9a-f]{32}([0-9a-f]{32})?"', r'"\1random"', text)
    return json.loads(text)


def replay(path, steps, **start):
    now = [BASE]
    client = TestClient(create_app(path, KEYS, lambda: now[0], workers=False), headers=auth())
    store = client.app.state.store

    def views(*roles):
        return {role: client.get("/incidents/D1", headers=auth(role)).json() for role in roles}

    log = [client.post("/incidents", headers=auth(), json={**START, **start}).json()]
    for number, item in enumerate(steps):
        if isinstance(item, tuple):
            op, role, body = item
            reply = client.post(
                f"/incidents/D1/{op}", headers=auth(role), json=dict(body, event_id=f"step-{number}")
            )
            log.append(
                [op, reply.status_code, reply.json() if reply.status_code != 200 else reply.json()["version"]]
            )
        else:
            now[0] += item
            store.tick()
            dialler.dial(store)
            texts.send_next(store)
            log.append([f"+{item}s", views("supervisor")])
    log.append(client.get("/incidents/D1/events", headers=auth("supervisor")).json())
    with store.transaction() as db:
        log.append([list(row) for row in db.execute("SELECT status FROM outbox")])
        log.append(
            [
                list(row)
                for row in db.execute("SELECT channel,seq,created,status,live FROM jobs ORDER BY rowid")
            ]
        )
    return tidy([*log, views("vehicle", "coordinator", "dispatcher", "intake", "hospital")])


def test_every_operation_behaves_as_recorded(tmp_path):
    drill = dict(
        near=replay(tmp_path / "near.sqlite", NEAR, location=FIX, contact_digest="a" * 64, sms_consent=True),
        far=replay(tmp_path / "far.sqlite", FAR, trigger="manual_sos", location=dict(status="missing")),
    )
    if os.environ.get("TARAQ_RECORD") == "1":
        RECORDING.parent.mkdir(exist_ok=True)
        RECORDING.write_text(json.dumps(drill, indent=1), encoding="utf8")
    assert drill == json.loads(RECORDING.read_text(encoding="utf8"))
