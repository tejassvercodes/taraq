import secrets
FIXTURE0 = "+" + str(10**10+secrets.randbelow(10**10))
from fastapi.testclient import TestClient

from backend.communications import contact_digest
from backend.contact_inbox import create_inbox
from test_stage1 import START, PATH, auth, env  # noqa: F401


def test_console_uses_existing_role_permissions(env):
    client, _, _ = env
    assert client.get("/console").status_code == 200
    assert client.get("/console/session").status_code == 403
    assert client.get("/console/session", headers=auth("dispatcher")).json() == {"role": "dispatcher"}
    assert client.get("/console/map", headers=auth("dispatcher")).status_code == 403
    assert client.get("/console/map", headers=auth("coordinator")).text.startswith(("W|", "L|", "#"))

    assert client.post("/incidents", json=dict(START, trigger="manual_sos")).status_code == 200
    for role in ("intake", "dispatcher", "hospital", "coordinator", "supervisor"):
        assert client.get("/console/queue", headers=auth(role)).json()[0]["incident_id"] == START["incident_id"]
    row = client.get("/console/queue", headers=auth("hospital")).json()[0]
    assert "location" not in row and "contact_notifications" not in row and "call" not in row


def test_phone_inbox_is_private_scoped_and_expiring(env):
    client, now, _ = env
    inbox = TestClient(create_inbox("temporary-inbox-key", contact_digest(FIXTURE0),
                                   db_path=client.app.state.store.path, clock=lambda: now[0]))
    key = {"Authorization": "Bearer temporary-inbox-key"}
    assert inbox.get("/").status_code == 200
    assert inbox.get("/notification").status_code == 401
    assert inbox.get("/notification", headers=auth("coordinator")).status_code == 401
    assert inbox.get("/notification", headers=key).json() == {"notification": None}
    assert inbox.get("/incidents", headers=key).status_code == 404
    client.post("/incidents", json=dict(START, trigger="manual_sos", contact_digest=contact_digest(FIXTURE0))).raise_for_status()
    notification = inbox.get("/notification", headers=key).json()["notification"]
    assert set(notification) == {"status", "activated_at"}
    assert notification["status"] == "simulated"
    client.post(PATH + "/decision", json={"event_id":"safe", "decision":"cancel_confirmed",
                                         "activation_revision":2, "channel":"touch"}).raise_for_status()
    assert inbox.get("/notification", headers=key).json() == {"notification": None}
    now[0] += 2700
    assert inbox.get("/notification", headers=key).status_code == 401
