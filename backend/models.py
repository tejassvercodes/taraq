"""Everything a caller may send. Unknown fields and impossible values are refused."""

from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from typing_extensions import Self

ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")]
Text = Annotated[str, Field(min_length=1, max_length=240)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]

# Impossible times would break the clock arithmetic, and impossible counts the database.
MOST = 2**31
Moment = Annotated[
    AwareDatetime,
    Field(ge=datetime(2020, 1, 1, tzinfo=timezone.utc), lt=datetime(2100, 1, 1, tzinfo=timezone.utc)),
]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Position(Record):
    status: Literal["missing", "landmark_only", "fix"] = "missing"
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    accuracy_m: float | None = Field(None, ge=0)
    observed_at: Moment | None = None
    age_at_trigger_s: float | None = Field(None, ge=0)
    source: ID = "unknown"
    revision: int = Field(1, ge=1, le=MOST)
    road: Text | None = None
    landmark: Text | None = None
    direction: Text | None = None

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.status == "fix":
            if None in (self.latitude, self.longitude, self.accuracy_m, self.observed_at):
                raise ValueError("Fix needs coordinates, accuracy and timestamp")
        elif self.latitude is not None or self.longitude is not None:
            raise ValueError("Coordinates require fix status")
        if self.status == "landmark_only" and not self.landmark:
            raise ValueError("Missing landmark")
        return self


class Vehicle(Record):
    impact_g: float | None = Field(None, ge=0, le=100)
    impact_direction: Literal["Front", "Rear", "Left", "Right"] | None = None
    belt: bool | None = None
    rollover: bool | None = None
    engine: bool | None = None
    driver_response: Literal["unknown", "no reply", "responsive"] = "unknown"
    airbag_signal: bool | None = None
    pre_event_speed_kmh: float | None = Field(None, ge=0)
    source: ID = "injected_fixture"


class Event(Record):
    event_id: ID


class Incident(Event):
    mode: Literal["training"]
    incident_id: ID
    source_id: ID
    trigger_id: ID
    trigger: Literal["simulated_impact", "manual_sos"]
    occurred_at: Moment
    location: Position = Field(default_factory=Position)
    vehicle: Vehicle = Field(default_factory=Vehicle)
    cancelled_before_upload: bool = False
    sms_consent: bool = False
    contact_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None


class Decision(Event):
    decision: Literal["cancel_confirmed", "help_now"]
    channel: Literal["touch", "voice"]
    activation_revision: int = Field(ge=1, le=MOST)
    confirmation_turn: ID | None = None
    intent_turn: ID | None = None

    @model_validator(mode="after")
    def confirmed(self) -> Self:
        two_turns = self.intent_turn and self.confirmation_turn and self.intent_turn != self.confirmation_turn
        if self.decision == "cancel_confirmed" and self.channel == "voice" and not two_turns:
            raise ValueError("Two separate voice turns required")
        return self


class Observation(Event):
    response: Literal[
        "no_reply_detected",
        "mic_unavailable",
        "unclear_audio",
        "speech_timeout",
        "driver_interruption",
        "driver_correction",
    ]


class Estimate(Record):
    value: Text | None = None
    status: Literal["observed", "estimated", "unknown"] = "unknown"

    @model_validator(mode="after")
    def stated(self) -> Self:
        if (self.value is None) != (self.status == "unknown"):
            raise ValueError("A value needs a known status, and unknown must have no value")
        return self


class JourneyContext(Event):
    """Derived pre-impact summary. The raw trace stays in the vehicle."""

    kind: Literal["journey_context"]
    location_revision: int = Field(ge=1, le=MOST)
    observed_at: Moment
    age_at_trigger_s: float = Field(ge=0)
    accuracy_m: float = Field(ge=0)
    supporting_observations: list[ID] = Field(max_length=30)
    map_version: ID
    road: Estimate = Field(default_factory=Estimate)
    landmark: Estimate = Field(default_factory=Estimate)
    travel_direction: Estimate = Field(default_factory=Estimate)
    carriageway: Estimate = Field(default_factory=Estimate)
    access: Estimate = Field(default_factory=Estimate)


class FollowUp(Event):
    action: Literal["accept", "check", "close"]
    reason: Text | None = None
    name: Name | None = None

    @model_validator(mode="after")
    def someone_is_responsible(self) -> "FollowUp":
        if self.action == "accept" and not self.name:
            raise ValueError("Accepting needs the name of the person responsible")
        return self


class Claim(Event):
    claim: Literal["dispatch_reported", "dispatch_denied", "location_disputed", "unclear"]
    quote: Text
    evidence_turn: ID


class Dispatch(Event):
    kind: Literal["unit_assigned", "unit_cancelled", "unit_reconfirmed"]
    unit_id: ID
    dispatch_sequence: int = Field(ge=1, le=MOST)
    location_revision: int = Field(ge=1, le=MOST)
    supersedes: ID | None = None
    occurred_at: Moment


class ReadBack(Record):
    road: Text | None = None
    direction: Text | None = None
    landmark: Text | None = None


class Intake(Event):
    reference: ID
    read_back: ReadBack | None = None


class DeskChoice(Event):
    desk_id: ID
    reason: Text


class Desk(Event):
    readiness: Literal["ready", "unavailable", "unknown"]


class Correction(Event):
    location: Position
    reason: Text
