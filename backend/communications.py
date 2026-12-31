"""Sarvam calls to one approved test contact."""
import hashlib
import logging
import os
import re
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import httpx

logger = logging.getLogger("uvicorn.error")


def setting(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Missing {name}")
    return value


def phone(value):
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", value):
        raise ValueError("Use an E.164 phone number, including the country code.")
    return value


def sarvam_request(recipient):
    org = quote(setting("SARVAM_ORG_ID"), safe="")
    workspace = quote(setting("SARVAM_WORKSPACE_ID"), safe="")
    version = int(setting("SARVAM_AGENT_VERSION"))
    if version < 1:
        raise ValueError("SARVAM_AGENT_VERSION must be positive.")
    return (
        f"https://apps.sarvam.ai/api/outbounds/v1/orgs/{org}/workspaces/{workspace}/outbounds",
        {
            "headers": {"X-API-Key": setting("SARVAM_API_KEY")},
            "json": {
                "app_config": {
                    "app_id": setting("SARVAM_AGENT_ID"),
                    "app_version": version,
                    "connection_config": {
                        "connection_id": setting("SARVAM_CONNECTION_ID"),
                        "agent_phone_number": phone(setting("SARVAM_FROM_NUMBER")),
                    },
                },
                "user_config": {"user_phone_number": recipient},
            },
        },
        "attempt_id",
    )


def contact_digest(number):
    return hashlib.sha256(number.encode("ascii")).hexdigest()


def desk_request(request, context):
    url, options, id_key = request
    options = deepcopy(options)
    options["json"]["app_config"]["agent_variables"] = context
    return url, options, id_key


def desk_call_outcome(request, attempt_id, reserved_at):
    url, options, _ = request
    scope = url.split("/orgs/", 1)[1].removesuffix("/outbounds").replace("/workspaces/", "/")
    app_id = quote(options["json"]["app_config"]["app_id"], safe="")
    started = datetime.fromisoformat(reserved_at)
    end = min(datetime.now(timezone.utc), started + timedelta(hours=1))
    with httpx.Client(timeout=15, trust_env=False) as client:
        result = client.get(f"https://apps.sarvam.ai/api/analytics/v1/{scope}/{app_id}/attempts",
                            headers=options["headers"],
                            params={"start_datetime": (started-timedelta(minutes=1)).isoformat(),
                                    "end_datetime": end.isoformat(), "limit": 100})
        result.raise_for_status()
    payload = result.json()
    for item in payload.get("items", []):
        if item.get("attempt_id") == attempt_id:
            return {name: item[name] for name in ("connectivity_status", "language_name", "interaction_id")
                    if isinstance(item.get(name), str)}
    return None


def call_contact(request):
    return submit_call(request)[0]


def submit_call(request, *, report_error=None):
    url, options, id_key = request
    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            response = client.post(url, **options)
        if not response.is_success:
            logger.warning("Sarvam contact request rejected with HTTP %s", response.status_code)
            if report_error:
                # Keep only known field names. Provider text can echo personal data.
                code = response.status_code
                message = f"HTTP {code}"
                if code == 422:
                    body = response.text[:4096].lower()
                    fields = [name for name in ("crash_time", "location", "travel_direction", "driver_response")
                              if re.search(r"\b" + name + r"\b", body)]
                    if fields and "variable" in body:
                        message += " · Check published agent variables: " + ", ".join(fields)
                report_error(message)
            return ("rejected" if response.status_code < 500 else "result_unknown"), None
        payload = response.json()
        if isinstance(payload, dict) and isinstance(payload.get(id_key), str) and payload[id_key]:
            return "submitted", payload[id_key]
    except (httpx.RequestError, ValueError):
        pass
    return "result_unknown", None
