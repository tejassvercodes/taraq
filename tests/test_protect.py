"""What the server refuses, whoever is asking. A bad request is never a server error."""

import json

import pytest
from helpers import ASSIGN, PATH, SOS, START, auth
from starlette.websockets import WebSocketDisconnect

ELSEWHERE = {"Origin": "http://evil.example"}
BIG = b"x" * 65_537


def in_pieces():
    yield BIG[:40_000]
    yield BIG[40_000:]


@pytest.mark.parametrize("body", [BIG, in_pieces()], ids=["with a length", "without a length"])
def test_a_large_body_is_refused_before_login(client, body):
    assert client.post("/incidents", content=body, headers={"Authorization": ""}).status_code == 413


def test_an_unknown_host_is_refused(client):
    assert client.get("/health", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/health", headers={"Host": "localhost:8040"}).status_code == 200


def test_another_website_cannot_use_the_server(client):
    assert client.post("/incidents", json=START, headers=ELSEWHERE).status_code == 403
    with pytest.raises(WebSocketDisconnect) as closed, client.websocket_connect("/x", headers=ELSEWHERE):
        pass
    assert closed.value.code == 1008


def test_the_car_and_the_own_pages_are_allowed(client):
    assert client.post("/incidents", json=START).status_code == 200
    own = {"Origin": "http://127.0.0.1:8040"}
    assert client.post("/incidents", json=START, headers=own).status_code == 200


def test_pages_may_only_use_their_own_files(client):
    for page in ("/console", "/simulator", "/dispatcher"):
        response = client.get(page)
        policy = response.headers["content-security-policy"]
        assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
        assert "unsafe-inline" not in policy and "<style" not in response.text
        assert " style=" not in response.text and " onclick=" not in response.text
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"


def test_incident_data_is_not_kept_by_the_browser(client):
    client.post("/incidents", json=START)
    assert client.get(PATH).headers["cache-control"] == "no-store"


def test_there_is_no_public_description_of_the_api(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


@pytest.mark.parametrize("year", ["1960", "0001", "9999"])
def test_an_impossible_time_is_refused(client, year):
    body = dict(SOS, occurred_at=f"{year}-01-01T00:00:00+00:00")
    assert client.post("/incidents", json=body).status_code == 422


@pytest.mark.parametrize("after", ["-1", str(10**30)])
def test_an_impossible_position_in_the_history_is_refused(client, after):
    client.post("/incidents", json=START)
    url = f"{PATH}/events?after={after}"
    assert client.get(url, headers=auth("supervisor")).status_code == 422


def test_a_huge_sequence_number_is_refused(client, post):
    client.post("/incidents", json=SOS)
    assert post("dispatcher", "dispatch", **dict(ASSIGN, dispatch_sequence=10**30)).status_code == 422


@pytest.mark.parametrize(
    "path,body",
    [
        ("/pair/exchange", '{"page":"console","code":"\\ud800"}'),
        ("/incidents", json.dumps(SOS).replace("Manguli", "\\ud800")),
        ("/incidents", '{"\\ud800": 1}'),
        ("/incidents", "[" * 5_000),
        ("/incidents", '{"mode": ' + "9" * 5_000 + "}"),
    ],
)
def test_unreadable_text_is_refused(client, path, body):
    response = client.post(path, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code in (400, 422)


def test_a_refusal_does_not_repeat_what_was_sent(client):
    response = client.post("/incidents", json=dict(START, mode="+919000000000"))
    assert response.status_code == 422 and "9000000000" not in response.text


@pytest.mark.parametrize("first", [b"\x00\x01", "wrong token"])
def test_an_unreadable_first_message_closes_the_live_page(client, first):
    client.post("/incidents", json=START)
    with client.websocket_connect(PATH + "/updates") as page:
        page.send_bytes(first) if isinstance(first, bytes) else page.send_text(first)
        with pytest.raises(WebSocketDisconnect) as closed:
            page.receive_json()
    assert closed.value.code == 1008
