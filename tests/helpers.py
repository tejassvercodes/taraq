"""Shared test data. Phone numbers are random or fictional, and nothing here contacts a provider."""

import secrets
import string
from datetime import datetime, timezone

from backend import dialler, texts
from backend.communications import CallRequest, contact_digest
from backend.config import ROLES, contact_key
from backend.main import create_app
from backend.models import Dispatch, FollowUp, Incident
from backend.settings import Settings

KEYS = {role: "token-" + role for role in ROLES}
BASE = 1800000000  # 15 January 2027, 08:00 UTC, 13:30 in India
STAMP = datetime.fromtimestamp(BASE, timezone.utc).isoformat()
PATH = "/incidents/D1"
START = dict(
    incident_id="D1",
    trigger_id="impact1",
    event_id="first",
    source_id="sim",
    occurred_at=STAMP,
    mode="training",
    trigger="simulated_impact",
    location=dict(status="landmark_only", landmark="Manguli"),
)
SOS = dict(START, trigger="manual_sos")
ASSIGN = dict(
    event_id="a",
    kind="unit_assigned",
    dispatch_sequence=1,
    location_revision=1,
    occurred_at=STAMP,
    unit_id="U1",
)
CANCEL_UNIT = dict(ASSIGN, event_id="b", kind="unit_cancelled", dispatch_sequence=2, supersedes="a")
CANCEL = dict(event_id="stop", decision="cancel_confirmed", activation_revision=1, channel="touch")
JOURNEY = dict(
    event_id="ctx",
    kind="journey_context",
    location_revision=1,
    observed_at=STAMP,
    age_at_trigger_s=3,
    accuracy_m=12,
    supporting_observations=["fix-1", "fix-2"],
    map_version="nh16-synthetic-1",
    road=dict(value="NH-16", status="estimated"),
    travel_direction=dict(value="towards Cuttack", status="estimated"),
)
SIGNAL = dict(
    speed=60,
    g=8,
    airbag=True,
    direction="Front",
    response="unknown",
    lat=20.5,
    lon=85.9,
    accuracy=5,
    impact=True,
    network=True,
    engine=True,
    belt=True,
    rollover=False,
)
LINE = CallRequest(
    "https://sarvam.invalid/orgs/o/workspaces/w/outbounds", {}, {"app_config": {"app_id": "x"}}
)


def auth(role="vehicle"):
    return {"Authorization": "Bearer " + KEYS[role], "Host": "127.0.0.1:8040"}


def number():
    return "+91" + secrets.choice("6789") + "".join(secrets.choice(string.digits) for _ in range(9))


def digest(phone):
    return contact_digest(phone, contact_key())


def live_calls():
    """Settings with calls switched on and a line that cannot reach anyone."""
    settings = Settings({})
    settings.calls, settings.request = True, LINE
    return settings


class Drill:
    """One incident driven directly through the store, with a clock the test controls."""

    def __init__(self, path, settings=None, **start):
        self.path, self.settings, self.now = path / "drill.sqlite", settings or Settings({}), [BASE]
        self.store = self.restart()
        body = dict(START, contact_digest=digest(number()), sms_consent=True)
        self.start = Incident(**{**body, **start})
        self.store.write("vehicle", "D1", "create", self.start)

    def restart(self):
        self.store = create_app(
            self.path, KEYS, lambda: self.now[0], self.settings, workers=False
        ).state.store
        return self.store

    def at(self, seconds):
        """Move the clock to this many seconds after the crash."""
        self.now[0] = BASE + seconds
        self.store.tick()
        return self.view()

    def work(self):
        dialler.dial_all(self.store)
        dialler.poll_due(self.store)
        texts.send_next(self.store)

    def dispatch(self, event):
        return self.store.write("dispatcher", "D1", "dispatch", Dispatch(**event))

    def accept(self):
        self.store.write(
            "coordinator", "D1", "follow-up", FollowUp(event_id="own", action="accept", name="Asha")
        )

    def view(self, role="coordinator"):
        return self.store.snapshot(role, "D1")

    def kinds(self):
        return [entry["kind"] for entry in self.store.history("D1", 0)]

    def rows(self, query):
        with self.store.transaction() as db:
            return [tuple(row) for row in db.execute(query)]
