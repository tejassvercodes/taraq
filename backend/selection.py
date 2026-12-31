"""Deterministic desk choice and read-back comparison. No model is involved."""

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from .directory import HospitalDesk

MAX_ACCURACY_M = 100
MAX_AGE_S = 60
MAX_RANGE_KM = 50

# Around Manguli, Cuttack and Bhubaneswar lie the same way along NH-16.
SIDES = {
    "SW": ("cuttack", "bhubaneswar", "jagatpur", "puri"),
    "NE": ("chandikhol", "bhadrak", "balasore", "jajpur", "kolkata", "paradip"),
}


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine)."""
    p, q = math.radians(lat1), math.radians(lat2)
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def eligible(desk: HospitalDesk) -> bool:
    return desk.emergency_capable and desk.consented and desk.available


def _nobody(reason: str) -> dict[str, Any]:
    empty = dict.fromkeys(("desk_id", "desk_name", "distance_km"))
    return {"selection": "none", **empty, "reason": reason, "alternatives": []}


def _ranked(
    selection: str, desks: Sequence[HospitalDesk], distances: Sequence[float | None]
) -> dict[str, Any]:
    options = [
        {"desk_id": desk.desk_id, "desk_name": desk.name, "distance_km": km}
        for desk, km in zip(desks, distances, strict=True)
    ]
    return {"selection": selection, "reason": None, "alternatives": options[1:], **options[0]}


def _by_landmark(desks: Sequence[HospitalDesk], landmark: str) -> dict[str, Any]:
    """A landmark is not a coordinate, so this desk is never described as nearest."""

    def covers(desk: HospitalDesk) -> bool:
        areas = (re.escape(area.casefold()) for area in desk.coverage)
        return any(re.search(rf"\b{area}\b", landmark.casefold()) for area in areas)

    found = sorted((desk for desk in desks if covers(desk)), key=lambda desk: desk.desk_id)
    if not found:
        return _nobody("no_coverage_desk")
    return _ranked("configured_coverage", found, [None] * len(found))


def _by_distance(desks: Sequence[HospitalDesk], lat: float, lon: float) -> dict[str, Any]:
    near = sorted(
        ((distance_km(lat, lon, desk.latitude, desk.longitude), desk) for desk in desks),
        key=lambda pair: (round(pair[0], 3), pair[1].desk_id),
    )
    near = [pair for pair in near if pair[0] <= MAX_RANGE_KM]
    if not near:
        return _nobody("no_desk_in_range")
    return _ranked("nearest", [desk for _, desk in near], [round(km, 1) for km, _ in near])


def choose(
    desks: Sequence[HospitalDesk], location: Mapping[str, Any], disputed: bool = False
) -> dict[str, Any]:
    """Pick one desk, or explain why a coordinator must."""
    usable = [desk for desk in desks if eligible(desk)]
    age = location.get("age_at_trigger_s")
    if disputed:
        return _nobody("location_disputed")
    if location["status"] == "landmark_only":
        return _by_landmark(usable, location["landmark"])
    if location["status"] != "fix":
        return _nobody("location_missing")
    if location["accuracy_m"] > MAX_ACCURACY_M:
        return _nobody("location_inaccurate")
    if age is None or age > MAX_AGE_S:
        return _nobody("location_stale")
    return _by_distance(usable, location["latitude"], location["longitude"])


def side(text: str | None) -> str | None:
    """Which way along the road these words point, or None when they do not say."""
    words = set(re.findall(r"[a-z]+", (text or "").casefold()))
    found = [key for key, places in SIDES.items() if words & set(places)]
    return found[0] if len(found) == 1 else None


def road(text: str | None) -> str | None:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper()) or None


def compare(
    journey: Mapping[str, Any] | None, heard: Mapping[str, Any] | None
) -> tuple[str | None, str | None]:
    """Return (result, conflicting field). Unrecognised words are never treated as a match."""
    if not journey or not heard:
        return None, None
    checks = []
    for field, key, normal in (("road", "road", road), ("travel_direction", "direction", side)):
        if not heard.get(key):
            continue
        ours, theirs = normal(journey[field]["value"]), normal(heard[key])
        if ours and theirs and ours != theirs:
            return "conflict", field
        checks.append(bool(ours and theirs))
    return ("matched" if checks and all(checks) else "unverified"), None
