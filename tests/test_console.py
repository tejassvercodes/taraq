from helpers import SOS, START, auth


def test_console_uses_existing_role_permissions(client):
    assert client.get("/console").status_code == 200
    assert client.get("/console/session").status_code == 403
    assert client.get("/console/session", headers=auth("dispatcher")).json() == {"role": "dispatcher"}
    assert client.get("/console/map", headers=auth("dispatcher")).status_code == 403
    assert client.get("/console/map", headers=auth("coordinator")).text.startswith(("W|", "L|", "#"))

    assert client.post("/incidents", json=SOS).status_code == 200
    for role in ("intake", "dispatcher", "hospital", "coordinator", "supervisor"):
        assert (
            client.get("/console/queue", headers=auth(role)).json()[0]["incident_id"] == START["incident_id"]
        )
    row = client.get("/console/queue", headers=auth("hospital")).json()[0]
    assert "location" not in row and "contact_notifications" not in row and "call" not in row


def test_console_scripts_are_served_as_modules(client):
    assert '<script type="module" src="/console/static/console.js">' in client.get("/console").text
    for name in ("console.js", "logic.js"):
        response = client.get("/console/static/" + name)
        assert response.status_code == 200 and response.headers["content-type"].startswith("text/javascript")
