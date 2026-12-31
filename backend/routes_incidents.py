"""Everything that creates, reads or changes an incident."""

from typing import Annotated, Any

from fastapi import APIRouter, Query

from . import models as m
from . import texts
from .auth import LEADS, STAFF, Identity
from .store import Store

Position = Annotated[int, Query(ge=0, le=2**62)]
# Operation, what it accepts, and the only role that may use it.
OPERATIONS: tuple[tuple[str, Any, str], ...] = (
    ("decision", m.Decision, "vehicle"),
    ("observations", m.Observation | m.JourneyContext, "vehicle"),
    ("follow-up", m.FollowUp, "coordinator"),
    ("desk", m.DeskChoice, "coordinator"),
    ("location", m.Correction, "coordinator"),
    ("claims", m.Claim, "voice"),
    ("dispatch", m.Dispatch, "dispatcher"),
    ("intake", m.Intake, "intake"),
    ("hospital", m.Desk, "hospital"),
)


def router(store: Store, identity: Identity) -> APIRouter:
    routes, allow = APIRouter(prefix="/incidents"), identity.allow

    @routes.post("")
    def create(body: m.Incident, role: str = allow("vehicle")) -> dict[str, Any]:
        return store.write(role, body.incident_id, "create", body)

    @routes.get("")
    def active(role: str = allow(*LEADS)) -> list[dict[str, Any]]:
        return store.queue(role)

    @routes.get("/{incident}")
    def snapshot(incident: m.ID, role: str = allow("vehicle", *STAFF, "voice")) -> dict[str, Any]:
        return store.snapshot(role, incident)

    @routes.get("/{incident}/events")
    def history(incident: m.ID, after: Position = 0, role: str = allow(*LEADS)) -> list[dict[str, Any]]:
        return store.history(incident, after)

    @routes.post("/{incident}/withdraw-sms")
    def withdraw(incident: m.ID, role: str = allow("vehicle")) -> dict[str, bool]:
        return texts.withdraw(store, incident)

    def register(operation: str, model: Any, allowed: str) -> None:
        def change(incident: m.ID, body: model, role: str = allow(allowed)) -> dict[str, Any]:
            return store.write(role, incident, operation, body)

        routes.post("/{incident}/" + operation, name=operation)(change)

    for entry in OPERATIONS:
        register(*entry)
    return routes
