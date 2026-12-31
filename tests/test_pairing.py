"""Single-use codes, and signals only the car may answer."""

from helpers import SIGNAL, auth


def test_a_code_works_once_for_its_own_page(client, now):
    def issue():
        return client.post("/pair/new", headers=auth("dispatcher")).json()["code"]

    def redeem(code, page="dispatcher"):
        return client.post("/pair/exchange", json=dict(page=page, code=code))

    code = issue()
    assert redeem(code, "simulator").status_code == 401
    session = {"Authorization": "Bearer " + redeem(code).json()["session"]}
    assert redeem(code).status_code == 401
    assert client.get("/console/session", headers=session).json()["role"] == "dispatcher"
    assert client.get("/signals", headers=session).status_code == 403
    expired = issue()
    now[0] += 121
    assert redeem(expired).status_code == 401
    now[0] += 3600
    assert client.get("/console/session", headers=session).status_code == 401


def test_only_the_car_reports_what_it_decided(client):
    simulator = auth("simulator")
    sample = client.post("/signals", headers=simulator, json=SIGNAL).json()["id"]
    url = f"/signals/{sample}/result"
    result = dict(result="rejected", reason="Existing incident")
    assert client.get(url, headers=simulator).json()["result"] is None
    assert client.post(url, headers=simulator, json=result).status_code == 403
    assert client.post(url, json=result).is_success
    assert client.post(url, json=result).is_success
    assert client.post(url, json=dict(result, reason="different")).status_code == 409
    assert client.get(url, headers=simulator).json()["result"] == "rejected"
    assert client.get("/signals/unknown/result", headers=simulator).status_code == 409


def test_a_signal_never_starts_an_incident_and_soon_expires(client, now):
    config = client.get("/signals/config", headers=auth("simulator")).json()
    lat, lon = next(iter(config["routes"].values()))[0]
    signal = dict(SIGNAL, lat=lat, lon=lon, g=1.2, airbag=False)
    assert client.post("/signals", json=signal).status_code == 403
    assert client.post("/signals", json=signal, headers=auth("simulator")).is_success
    assert client.get("/signals").json()["impact"]
    now[0] += 5
    assert client.get("/signals").json() == {}
    assert client.get("/console/queue", headers=auth("coordinator")).json() == []


def test_a_second_impact_waits_for_the_first(client, now):
    simulator = auth("simulator")
    assert client.post("/signals", json=SIGNAL, headers=simulator).is_success
    now[0] += 1.9
    assert client.post("/signals", json=SIGNAL, headers=simulator).status_code == 409
    now[0] += 0.1
    assert client.post("/signals", json=SIGNAL, headers=simulator).is_success
