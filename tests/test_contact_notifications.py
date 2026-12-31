import secrets
FIXTURE0 = "+" + str(10**10+secrets.randbelow(10**10))
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

from backend.communications import contact_digest
from backend.models import Decision, Incident
from backend.store import Store


@pytest.mark.parametrize("trigger,cancel", [
    ("manual_sos", False), ("simulated_impact", False), ("simulated_impact", True),
])
def test_activation_reserves_only_one_call(tmp_path, trigger, cancel):
    now = [1800000000]
    store = Store(tmp_path / "cases.sqlite", clock=lambda: now[0])
    digest = contact_digest(FIXTURE0)
    event = Incident(event_id="first", incident_id="test", trigger_id="trigger", mode="training",
                     source_id="fixture", trigger=trigger, contact_digest=digest,
                     occurred_at=datetime.fromtimestamp(now[0], timezone.utc))
    store.write("vehicle", "test", "create", event)
    if trigger == "simulated_impact":
        assert store.claim_contact_call(digest, True) is None
        if cancel:
            decision = Decision(event_id="cancel", decision="cancel_confirmed",
                                channel="touch", activation_revision=1)
            store.write("vehicle", "test", "decision", decision)
        now[0] += 35
        store.tick()

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda _: store.claim_contact_call(digest, True), range(2)))
    state = store.snapshot("vehicle", "test")
    assert "contact_digest" not in state
    if cancel:
        assert claims == [None, None]
        assert "contact_notifications" not in state
    else:
        assert claims.count("test") == 1
        assert state["contact_notifications"] == {"call": "result_unknown", "sms": "simulated"}
        store.finish_contact_call("test", "submitted")
        assert store.claim_contact_call(digest, True) is None
        assert store.snapshot("vehicle", "test")["contact_notifications"]["call"] == "submitted"


@pytest.mark.parametrize("enabled,approved,status", [
    (False, True, "disabled"), (True, False, "contact_not_approved"),
])
def test_call_requires_enablement_and_matching_contact(tmp_path, enabled, approved, status):
    now = 1800000000
    store = Store(tmp_path / "cases.sqlite", clock=lambda: now)
    digest = contact_digest(FIXTURE0)
    event = Incident(event_id="first", incident_id="test", trigger_id="trigger", mode="training",
                     source_id="fixture", trigger="manual_sos", contact_digest=digest,
                     occurred_at=datetime.fromtimestamp(now, timezone.utc))
    store.write("vehicle", "test", "create", event)
    assert store.claim_contact_call(digest if approved else "other", enabled) is None
    assert store.snapshot("vehicle", "test")["contact_notifications"]["call"] == status
