"""The only code that talks to Fast2SMS. Its replies, our key and phone numbers are never stored."""

import logging
import re
from typing import Any

import httpx

from . import describe
from .settings import Settings, mobile
from .state import CaseState, TextKind, TextStatus

logger = logging.getLogger("taraq.fast2sms")
URL = "https://www.fast2sms.com/dev/bulkV2"
LENGTH = 160
START = "TARAQ TRAINING DRILL"
REASONS = {
    "411": "Invalid mobile number",
    "412": "API key or IP access problem",
    "413": "API key or IP access problem",
    "414": "API key or IP access problem",
    "416": "Low balance",
    "427": "Number blocked",
    "428": "Quick API Access is off",
    "998": "Account limited to DLT",
    "999": "Rs 100 recharge required",
}
UNIT_ENDINGS = {
    "assigned": "assigned. Arrival time unknown.",
    "cancelled": "cancelled. Replacement not confirmed.",
}
Outcome = tuple[TextStatus, str]


def clean(value: str | None, size: int) -> str:
    """Keep plain characters only, and never a long number that could be a phone."""
    text = re.sub(r"[^a-zA-Z0-9.,: _-]", " ", value or "")
    text = re.sub(r"(?:\d[ -]*){8,}", "unknown", text)
    return " ".join(text.split())[:size].strip() or "unknown"


def render(s: CaseState, kind: TextKind, unit: str | None) -> str:
    ref = clean(s["incident_id"][:8], 8)
    if kind != "alert":
        return f"{START}. Ref {ref}: unit {clean(unit, 48)} {UNIT_ENDINGS[kind]}"
    road, direction = clean(describe.road(s), 12), clean(describe.direction(s), 24)
    start = f"{START}, not a real emergency. Possible crash {describe.crash_time(s, '%H:%M IST')} near "
    end = f", {road}, {direction}. Ambulance not confirmed. Ref {ref}"
    if len(start + end) > LENGTH - 7:
        short = direction.replace("towards ", "")[:16]
        end = f", {road[:8]}, {short}. Ambulance not confirmed. Ref {ref}"
    where = describe.place(s) or describe.coordinates(s, 4)
    return start + clean(where, LENGTH - len(start + end)) + end


def _refusal(response: httpx.Response, data: dict[str, Any], message: str) -> str | None:
    """Why the provider definitely did not send the text, or None."""
    code = str(data.get("status_code", data.get("code", response.status_code)))
    if code in REASONS:
        return code + " " + REASONS[code]
    refused = data.get("return") is False
    if refused and ("pending" in message or "approval" in message):
        return "Provider blocked new SMS. Check pending approvals"
    if refused or 400 <= response.status_code < 500:
        return "Provider rejected request"
    return None


def _outcome(response: httpx.Response) -> Outcome:
    if response.is_redirect:
        return "failed", "Redirect refused"
    data = response.json()
    if not isinstance(data, dict):
        return "unknown", "Malformed reply"
    message = str(data.get("message", "")).lower()
    refusal = _refusal(response, data, message)
    if refusal:
        return "failed", refusal
    if not response.is_success or data.get("return") is not True:
        return "unknown", "Unexpected reply"
    if not str(data.get("request_id") or "").strip():
        return "unknown", "Missing request ID"
    if "approv" in message or "manual review" in message:
        return "awaiting_approval", "Manual review pending"
    return "submitted", "Accepted, delivery unknown"


def submit(
    settings: Settings, number: str, message: str, transport: httpx.BaseTransport | None = None
) -> Outcome:
    """Send one text. If the answer is unclear the text is never sent again."""
    if not settings.sms or settings.provider != "fast2sms" or not settings.fast_key:
        return "skipped", "Check LIVE_SMS, SMS_PROVIDER and FAST2SMS_API_KEY"
    if number not in settings.sms_numbers.values():
        return "skipped", "Recipient not approved"
    if not message.startswith(START) or len(message) > LENGTH:
        return "skipped", "Invalid drill text"
    try:
        body = {"route": "q", "message": message, "numbers": mobile(number)[3:]}
        with httpx.Client(timeout=15, follow_redirects=False, trust_env=False, transport=transport) as client:
            return _outcome(client.post(URL, headers={"authorization": settings.fast_key}, json=body))
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("Fast2SMS gave no reliable answer: %s", type(error).__name__)
        return "unknown", "No reliable reply. Do not resend"
