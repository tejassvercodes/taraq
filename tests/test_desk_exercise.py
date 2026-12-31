import secrets
FIXTURE0 = "+" + str(10**10+secrets.randbelow(10**10))
from fastapi.testclient import TestClient

from backend import main
from test_stage1 import BASE, KEYS, PATH, auth
from test_stage3 import SOS


def test_supervised_desk_call_uses_approved_route_and_submits_once(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setenv("TARAQ_ENABLE_CONTACT_CALLS", "0")
    monkeypatch.setenv("TARAQ_ENABLE_DESK_EXERCISE", "1")
    monkeypatch.setenv("TARAQ_DESK_TEST_ID", "SIM-DESK-A")
    monkeypatch.setenv("TARAQ_CALL_TEST_TO", FIXTURE0)
    monkeypatch.setattr(main, "sarvam_request", lambda recipient: (
        "https://example.invalid", {"json": {"app_config": {}, "user_config": {"user_phone_number": recipient}}},
        "attempt_id",
    ))
    submissions = []

    def submit(request):
        submissions.append(request[1]["json"])
        return "submitted", "exercise-attempt"

    monkeypatch.setattr(main, "submit_call", submit)
    monkeypatch.setattr(main, "desk_call_outcome", lambda *_: {"connectivity_status": "connected",
                                                               "language_name": "English"})
    with TestClient(main.create_app(keys=KEYS, clock=lambda: BASE)) as client:
        assert client.post("/incidents", json=SOS, headers=auth()).status_code == 200

        def request(role="coordinator", revision=1):
            return client.post(PATH + "/desk-exercise", headers=auth(role),
                               json={"location_revision": revision})

        assert request().status_code == 409
        assert request("vehicle").status_code == 403
        client.post(PATH + "/follow-up", headers=auth("coordinator"),
                    json={"event_id": "accept", "action": "accept"}).raise_for_status()
        assert request(revision=2).status_code == 409
        response = request().raise_for_status().json()
        exercise = response["call"]["exercise_call"]
        assert exercise["status"] == "submitted"
        assert exercise["location_revision"] == 1 and exercise["attempt_id"] == "exercise-attempt"
        assert response["assignment"] == "unconfirmed"
        assert request().status_code == 409
        outcome = client.post(PATH + "/desk-exercise/reconcile", headers=auth("coordinator")).raise_for_status().json()
        assert outcome["case"]["call"]["exercise_call"]["provider_outcome"]["language_name"] == "English"
        assert outcome["case"]["assignment"] == "unconfirmed"

    assert len(submissions) == 1
    assert submissions[0]["user_config"]["user_phone_number"] == FIXTURE0
    context = submissions[0]["app_config"]["agent_variables"]
    assert context["taraq_case"] == SOS["incident_id"]
    assert "Manual SOS" in context["taraq_trigger"]
    assert str(SOS["location"]["latitude"]) not in context["taraq_scene"]
