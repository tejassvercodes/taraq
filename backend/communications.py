"""The only code that talks to Sarvam."""

import hmac
import logging
import re
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, NamedTuple
from urllib.parse import quote

import httpx

logger = logging.getLogger("taraq.sarvam")
SARVAM = "https://apps.sarvam.ai/api"
VARIABLES = ("crash_time", "location", "travel_direction", "driver_response")


class CallRequest(NamedTuple):
    url: str
    headers: dict[str, str]
    body: dict[str, Any]


def phone(value: str) -> str:
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", value):
        raise ValueError("Use an E.164 phone number, including the country code.")
    return value


def contact_digest(number: str, key: bytes) -> str:
    """Lets the server recognise an approved contact whose number stays in the car."""
    return hmac.new(key, number.encode("ascii"), sha256).hexdigest()


def sarvam_request(env: Mapping[str, str], recipient: str) -> CallRequest:
    version = int(env["SARVAM_AGENT_VERSION"])
    if version < 1:
        raise ValueError("SARVAM_AGENT_VERSION must be positive.")
    org, workspace = (quote(env[name], safe="") for name in ("SARVAM_ORG_ID", "SARVAM_WORKSPACE_ID"))
    connection = {
        "connection_id": env["SARVAM_CONNECTION_ID"],
        "agent_phone_number": phone(env["SARVAM_FROM_NUMBER"]),
    }
    app = {"app_id": env["SARVAM_AGENT_ID"], "app_version": version, "connection_config": connection}
    return CallRequest(
        f"{SARVAM}/outbounds/v1/orgs/{org}/workspaces/{workspace}/outbounds",
        {"X-API-Key": env["SARVAM_API_KEY"]},
        {"app_config": app, "user_config": {"user_phone_number": recipient}},
    )


def with_variables(request: CallRequest, variables: dict[str, str]) -> CallRequest:
    app = {**request.body["app_config"], "agent_variables": variables}
    return request._replace(body={**request.body, "app_config": app})


def _rejection(response: httpx.Response) -> str:
    """Name only fields we sent. Provider text can echo personal data."""
    text = response.text[:4096].lower()
    fields = [name for name in VARIABLES if re.search(rf"\b{name}\b", text)]
    if response.status_code == 422 and fields and "variable" in text:
        return "HTTP 422 · Check published agent variables: " + ", ".join(fields)
    return f"HTTP {response.status_code}"


def submit_call(
    request: CallRequest, report_error: Callable[[str], None] = lambda message: None
) -> tuple[str, str | None]:
    """Ask for one call. Returns submitted, rejected or result_unknown, and Sarvam's attempt ID."""
    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            response = client.post(request.url, headers=request.headers, json=request.body)
        if not response.is_success:
            logger.warning("Sarvam refused the call with HTTP %s", response.status_code)
            report_error(_rejection(response))
            return ("rejected" if response.status_code < 500 else "result_unknown"), None
        attempt = response.json().get("attempt_id")
        if isinstance(attempt, str) and attempt:
            return "submitted", attempt
    except (httpx.RequestError, ValueError, AttributeError) as error:
        logger.warning("Sarvam gave no reliable answer to the call request: %s", type(error).__name__)
    return "result_unknown", None


def interactions(request: CallRequest, started: float, now: float, attempt: str) -> dict[str, Any] | None:
    """What Sarvam recorded about one call, or None while there is nothing yet."""
    scope = request.url.split("/orgs/")[1].removesuffix("/outbounds").replace("/workspaces/", "/")
    agent = quote(request.body["app_config"]["app_id"], safe="")
    start, end = (datetime.fromtimestamp(t, timezone.utc).isoformat() for t in (started - 60, now))
    with httpx.Client(timeout=5, trust_env=False) as client:
        response = client.get(
            f"{SARVAM}/analytics/v1/{scope}/{agent}/interactions",
            headers=request.headers,
            params={"start_datetime": start, "end_datetime": end, "limit": 100},
        )
    response.raise_for_status()
    return next((item for item in response.json()["items"] if item.get("job_id") == attempt), None)
