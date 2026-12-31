"""What each role may see. Anything not listed here is never sent."""

from typing import Any

from .state import CaseState

EVERYONE = {
    "incident_id", "version", "mode", "activation_state", "activation_revision", "deadline_at",
    "activated_at", "medical_condition",
}  # fmt: skip
SCENE = {"location", "location_disputed", "assignment", "owner", "journey"}
# These desks work together, so they see who is responsible.
NAMED = ("coordinator", "supervisor", "dispatcher")
UNIT = {"crash_time", "unit", "dispatch_sequence", "dispatch_at", "status_sequence"}
LEAD = {
    *EVERYONE, *SCENE, *UNIT, "owner_name", "read_back", "read_back_check", "dispute", "response", "intake",
    "assignment_event", "check", "flags", "call", "hospital_report", "accepted_at", "activation_reason",
    "reconfirm_due", "vehicle", "reports", "messages", "provider", "sms_detail", "contact_notifications",
}  # fmt: skip
FIELDS: dict[str, set[str]] = {
    "coordinator": LEAD,
    "supervisor": LEAD,
    "dispatcher": {
        *EVERYONE, *SCENE, *UNIT, "owner_name", "assignment_event", "assigned_revision", "reconfirm_due",
    },
    "intake": {*EVERYONE, *SCENE, "read_back_check", "dispute"},
    "hospital": {*EVERYONE, "hospital_report"},
    "voice": EVERYONE,
    "vehicle": {
        *EVERYONE, *SCENE, *UNIT, "call", "contact_notifications", "hospital_report", "response",
        "sms_detail",
    },
}  # fmt: skip


def overdue(s: CaseState) -> dict[str, str | None] | None:
    """What is late, and the name of the person who must do it."""
    late = s["check"] == "escalated"
    unowned = not s["owner"] and "unowned" in s["flags"]
    if s["activation_state"] != "active" or not (late or unowned):
        return None
    if late and "unit_not_reconfirmed" in s["flags"]:
        what = "check_unit"
    elif late and "call_not_answered" in s["flags"]:
        what = "phone_desk"
    else:
        what = "accept" if unowned else "check_request"
    return {"who": s.get("owner_name"), "what": what}


def _reply_still_applies(s: CaseState) -> bool:
    """The car shows what the call taker said only while it is the latest news."""
    return bool(
        s.get("voice_reply")
        and s["assignment"] == "unconfirmed"
        and s["activation_state"] == "active"
        and not s.get("location_disputed")
        and s["provider"]["revision"] == s["location"]["revision"]
        and s["provider"]["status"] == "completed"
    )


def _for_dispatcher(s: CaseState) -> dict[str, Any]:
    result: dict[str, Any] = {"reports": s.get("reports", [])}
    if call := s.get("call"):
        result["call"] = {key: call.get(key) for key in ("adapter", "status", "desk_name")}
    if provider := s.get("provider"):
        result["provider"] = {key: provider.get(key) for key in ("updated", "status", "answer_source")}
        if provider.get("error_detail"):
            result["provider"]["error_detail"] = provider["error_detail"]
    return result


def public(s: CaseState, role: str) -> dict[str, Any]:
    allowed = FIELDS.get(role, EVERYONE)
    result = {key: value for key, value in s.items() if key in allowed}
    if role == "vehicle" and _reply_still_applies(s):
        result["voice_reply"] = s["voice_reply"]
    if role in NAMED:
        result["overdue"] = overdue(s)
    if role == "dispatcher":
        result.update(_for_dispatcher(s))
    return result
