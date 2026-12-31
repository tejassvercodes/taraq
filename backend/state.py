"""The shape of one stored incident, and every status it can have."""

from typing import Any, Literal, TypedDict

Activation = Literal["countdown", "active", "cancelled", "closed"]
Assignment = Literal["unconfirmed", "verified", "stale", "disputed", "cancelled"]
Check = Literal["pending", "due", "reconfirm", "watching", "escalated"]
CallStatus = Literal[
    "queued", "held", "blocked", "suppressed", "limit_reached", "simulated",
    "result_unknown", "accepted", "failed", "unanswered", "answered", "completed",
]  # fmt: skip
TextStatus = Literal[
    "queued", "skipped", "simulated", "sending", "submitted", "awaiting_approval", "failed", "unknown"
]
TextKind = Literal["alert", "assigned", "cancelled"]
Links = dict[str, str | None]


class CaseState(TypedDict, total=False):
    """Saved as JSON. Keys added after the first release are read with .get, so older cases still open."""

    incident_id: str
    mode: str
    version: int
    trigger: str
    first_event: str
    crash_time: str
    vehicle: dict[str, Any]
    response: str
    medical_condition: str
    # Countdown and activation
    activation_state: Activation
    activation_revision: int
    activation_event: str
    activation_reason: str
    activated_at: str
    due: float
    deadline_at: str
    # Where it happened
    location: dict[str, Any]
    location_event: str
    location_disputed: bool
    journey: dict[str, Any] | None
    read_back: dict[str, Any] | None
    read_back_check: str | None
    dispute: dict[str, str] | None
    # The unit. Only the dispatcher role can confirm one.
    assignment: Assignment
    unit: str | None
    assignment_event: str | None
    assigned_revision: int
    dispatch_sequence: int
    dispatch_at: str
    status_sequence: int
    notice_sequence: int
    reconfirm_at: float
    reconfirm_due: str | None
    # Who is looking after it
    owner: str | None
    owner_name: str
    owner_due: float
    accepted_at: str
    check: Check
    check_due: float
    escalate_at: float
    flags: list[str]
    # Dispatcher call
    call: dict[str, Any] | None
    call_released_at: float
    activation_time: float
    provider: dict[str, Any]
    reports: list[dict[str, Any]]
    voice_reply: str
    # Trusted contact texts
    contact_digest: str | None
    contact_notifications: dict[str, str]
    channels: list[bool]
    sms_provider: str
    sms_consent: bool
    sms_jobs: dict[str, dict[str, Any]]
    sms_detail: dict[str, str]
    messages: list[dict[str, Any]]
    # Other desks
    intake: str | None
    hospital_report: str
