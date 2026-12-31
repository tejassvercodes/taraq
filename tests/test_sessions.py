"""A borrowed session ends when it should, and cannot make more sessions."""

import pytest
from helpers import KEYS, PATH, SOS, auth
from starlette.websockets import WebSocketDisconnect


@pytest.fixture
def session(client):
    client.post("/incidents", json=SOS)
    code = client.post("/pair/new", headers=auth("dispatcher")).json()["code"]
    body = dict(page="dispatcher", code=code)
    return client.post("/pair/exchange", json=body).json()["session"]


def bearer(token):
    return {"Authorization": "Bearer " + token}


def test_only_a_permanent_token_makes_codes(client, session):
    assert client.post("/pair/new", headers=bearer(session)).status_code == 403


def test_signing_out_ends_the_session(client, session):
    assert client.get("/console/session", headers=bearer(session)).status_code == 200
    assert client.post("/session/end", headers=bearer(session)).status_code == 204
    assert client.get("/console/session", headers=bearer(session)).status_code == 401
    assert client.post("/session/end", headers=bearer(KEYS["dispatcher"])).status_code == 204
    assert client.get("/console/session", headers=auth("dispatcher")).status_code == 200


@pytest.mark.parametrize("ending", ["signed out", "an hour later"])
def test_the_live_page_closes_with_the_session(client, session, now, ending):
    with client.websocket_connect(PATH + "/updates") as page:
        page.send_text(session)
        assert page.receive_json()["incident_id"] == "D1"
        if ending == "signed out":
            client.post("/session/end", headers=bearer(session))
        else:
            now[0] += 3601
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                page.receive_json()
    assert closed.value.code == 1008
