"""Nothing live can start by accident, and the default server is the one that ships."""

import json

import pytest
from helpers import SOS, number

from backend import config
from backend.config import ROLES, credentials
from backend.settings import Settings


def live(**changes):
    dispatcher = "+15550100000"
    names = ["ORG_ID", "WORKSPACE_ID", "API_KEY", "AGENT_ID", "CONNECTION_ID"]
    env = {"SARVAM_" + name: "test-value" for name in names}
    env.update(SARVAM_AGENT_VERSION="3", SARVAM_FROM_NUMBER="+15550100001", DISPATCHER_NUMBER=dispatcher)
    env.update(APPROVED_RECIPIENTS=dispatcher + ",", DRILL_AGENT_CONFIRMED="true", LIVE_CALLS="true")
    return {**env, **changes}


def test_everything_is_simulated_without_settings():
    settings = Settings({})
    assert not settings.calls and not settings.sms and settings.request is None
    assert settings.provider == "simulated"


def test_a_complete_live_setup_calls_only_the_approved_dispatcher():
    request = Settings(live()).request
    assert request.body["user_config"] == {"user_phone_number": "+15550100000"}


@pytest.mark.parametrize(
    "change,message",
    [
        (dict(DRILL_AGENT_CONFIRMED="false"), "DRILL_AGENT_CONFIRMED"),
        (dict(DISPATCHER_NUMBER="+15550100009"), "DISPATCHER_NUMBER"),
        (dict(APPROVED_RECIPIENTS="112"), "E.164"),
        (dict(SARVAM_API_KEY=""), "SARVAM_API_KEY"),
        (dict(SARVAM_AGENT_VERSION="0"), "SARVAM_AGENT_VERSION"),
        (dict(LIVE_CALLS="yes"), "LIVE_CALLS"),
        (dict(LIVE_SMS="true"), "SMS_APPROVED_RECIPIENTS"),
        (dict(SMS_PROVIDER="phone"), "SMS_PROVIDER"),
        (dict(CALL_TOTAL="9"), "CALL_TOTAL"),
        (dict(CALL_PER_CASE="2"), "CALL_PER_CASE"),
        (dict(SMS_MAX_TOTAL="16"), "SMS_MAX_TOTAL"),
    ],
)
def test_an_unsafe_setting_stops_the_server(change, message):
    with pytest.raises(ValueError, match=message) as error:
        Settings(live(**change))
    assert "+1555" not in str(error.value)


def test_the_default_server_runs_the_mode_that_ships(client, read):
    client.post("/incidents", json=dict(SOS, contact_digest="a" * 64, sms_consent=True))
    state = read()
    assert state["contact_notifications"] == {"call": "queued", "sms": "queued"}
    assert state["call"]["voice_agent"] == "dispatcher"
    health = client.get("/health").json()
    assert health["mode"] == "training" and not health["live_calls"] and not health["live_sms"]


def test_tokens_made_by_the_submitted_version_still_work(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    old = {role: "old-" + role for role in (*ROLES, "gateway")}
    (tmp_path / "tokens.json").write_text(json.dumps(old), encoding="utf8")
    assert credentials() == {role: "old-" + role for role in ROLES}


def test_new_tokens_are_made_once(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    made = credentials()
    assert set(made) == set(ROLES) and len(set(made.values())) == len(ROLES)
    assert credentials() == made


def test_damaged_tokens_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    (tmp_path / "tokens.json").write_text(json.dumps({role: "same" for role in ROLES}), encoding="utf8")
    with pytest.raises(ValueError):
        credentials()


def test_random_numbers_used_in_tests_look_like_mobiles():
    assert len(number()) == 13
