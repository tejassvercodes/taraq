"""What is sent to Sarvam, and how each kind of answer is understood. Nothing leaves this computer."""

import json
import logging

import httpx
import pytest
from helpers import BASE

from backend import communications as c

KEY, FROM, TO = "sarvam-key-1234567890", "+15550100001", "+15550100000"
ENV = dict(
    SARVAM_API_KEY=KEY,
    SARVAM_ORG_ID="org/1",
    SARVAM_WORKSPACE_ID="ws",
    SARVAM_AGENT_VERSION="3",
    SARVAM_AGENT_ID="agent",
    SARVAM_CONNECTION_ID="line",
    SARVAM_FROM_NUMBER=FROM,
)
FACTS = dict(crash_time="now", location="Manguli", travel_direction="unknown", driver_response="unknown")


@pytest.fixture
def sarvam(monkeypatch, caplog):
    """A pretend Sarvam. Give it an answer and it returns what was sent. Nothing private may be logged."""
    caplog.set_level(logging.DEBUG)
    real, sent = httpx.Client, []

    def answer(reply):
        def handle(request):
            sent.append(request)
            if isinstance(reply, Exception):
                raise reply
            return reply

        def client(**options):
            assert options.pop("trust_env") is False
            return real(transport=httpx.MockTransport(handle), **options)

        monkeypatch.setattr(httpx, "Client", client)
        return sent

    yield answer
    assert KEY not in caplog.text and TO not in caplog.text and FROM not in caplog.text


def request():
    return c.with_variables(c.sarvam_request(ENV, TO), FACTS)


def test_one_call_is_asked_for_with_the_key_in_a_header(sarvam):
    sent = sarvam(httpx.Response(200, json=dict(attempt_id="a1")))
    assert c.submit_call(request()) == ("submitted", "a1")
    (call,) = sent
    assert call.method == "POST" and KEY not in str(call.url)
    assert str(call.url) == c.SARVAM + "/outbounds/v1/orgs/org%2F1/workspaces/ws/outbounds"
    assert call.headers["x-api-key"] == KEY
    assert json.loads(call.content) == dict(
        app_config=dict(
            app_id="agent",
            app_version=3,
            connection_config=dict(connection_id="line", agent_phone_number=FROM),
            agent_variables=FACTS,
        ),
        user_config=dict(user_phone_number=TO),
    )


@pytest.mark.parametrize(
    "reply,result",
    [
        (httpx.Response(422, text="bad"), "rejected"),
        (httpx.Response(429, headers={"Retry-After": "20"}), "rejected"),
        (httpx.Response(500), "result_unknown"),
        (httpx.Response(200, content=b"{"), "result_unknown"),
        (httpx.Response(200, json=[]), "result_unknown"),
        (httpx.Response(200, json={}), "result_unknown"),
        (httpx.Response(200, json=dict(attempt_id="")), "result_unknown"),
        (httpx.ReadTimeout("slow"), "result_unknown"),
        (httpx.ConnectError("down"), "result_unknown"),
    ],
)
def test_any_other_answer_is_never_a_placed_call(sarvam, reply, result):
    sent = sarvam(reply)
    assert c.submit_call(request()) == (result, None)
    assert len(sent) == 1


def test_a_refusal_names_our_field_and_repeats_nothing_else(sarvam):
    errors = []
    sarvam(httpx.Response(422, text=f"variable travel_direction is missing for {TO}"))
    c.submit_call(request(), errors.append)
    assert errors == ["HTTP 422 · Check published agent variables: travel_direction"]
    sarvam(httpx.Response(400, text=f"cannot call {TO}"))
    c.submit_call(request(), errors.append)
    assert errors[1] == "HTTP 400"


def test_the_record_of_our_own_call_is_found(sarvam):
    items = [dict(job_id="other"), dict(job_id="a1", failure_reason="x")]
    sent = sarvam(httpx.Response(200, json=dict(items=items)))
    assert c.interactions(request(), BASE, BASE + 30, "a1") == items[1]
    asked = sent[0].url
    assert asked.path.endswith("/analytics/v1/org/1/ws/agent/interactions")
    assert asked.params["start_datetime"] == "2027-01-15T07:59:00+00:00"
    assert asked.params["end_datetime"] == "2027-01-15T08:00:30+00:00"
    assert sent[0].headers["x-api-key"] == KEY
    assert c.interactions(request(), BASE, BASE + 30, "a2") is None


def test_a_failed_lookup_is_reported_to_the_caller(sarvam):
    sarvam(httpx.Response(429, headers={"Retry-After": "20"}))
    with pytest.raises(httpx.HTTPStatusError):
        c.interactions(request(), BASE, BASE + 30, "a1")


@pytest.mark.parametrize("change", [dict(SARVAM_AGENT_VERSION="0"), dict(SARVAM_FROM_NUMBER="112")])
def test_an_unusable_line_is_refused(change):
    with pytest.raises(ValueError):
        c.sarvam_request({**ENV, **change}, TO)
