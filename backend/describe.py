"""One wording for where and when a crash happened, shared by calls, texts and logs."""

import re
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

INDIA = timezone(timedelta(hours=5, minutes=30))
Case = Mapping[str, Any]


def _stated(s: Case, location_field: str, journey_field: str) -> str | None:
    """A stated or corrected location wins over the car's own estimate."""
    stated = (s.get("location") or {}).get(location_field)
    return stated or ((s.get("journey") or {}).get(journey_field) or {}).get("value")


def place(s: Case) -> str | None:
    return _stated(s, "landmark", "landmark")


def road(s: Case) -> str | None:
    return _stated(s, "road", "road")


def direction(s: Case) -> str | None:
    return _stated(s, "direction", "travel_direction")


# The only words that may reach a voice agent. Free text could carry instructions for it.
PLACES = (
    "Manguli Square",
    "Manguli",
    "Choudwar",
    "Nirgundi",
    "Jagatpur Industrial Estate",
    "Jagatpur",
    "Tarol",
)
TOWNS = (
    "Cuttack",
    "Bhubaneswar",
    "Jagatpur",
    "Puri",
    "Chandikhol",
    "Bhadrak",
    "Balasore",
    "Jajpur",
    "Kolkata",
    "Paradip",
)
UNSURE = "a location the coordinator will confirm"


def _known(text: str | None, words: tuple[str, ...]) -> str | None:
    return next((word for word in words if text and text.strip().casefold() == word.casefold()), None)


def spoken_place(s: Case) -> str:
    number = re.fullmatch(r"([NS]H)[ -]?(\d{1,3}[A-Z]?)", (road(s) or "").strip().upper())
    parts = [number.expand(r"\1-\2") if number else None, _known(place(s), PLACES)]
    return " near ".join(part for part in parts if part) or coordinates(s, 5) or UNSURE


def spoken_direction(s: Case) -> str:
    said = set(re.findall(r"[a-z]+", (direction(s) or "").casefold()))
    towns = [town for town in TOWNS if town.casefold() in said]
    return "towards " + towns[0] if len(towns) == 1 else "unknown"


def coordinates(s: Case, digits: int) -> str | None:
    location = s.get("location") or {}
    if location.get("status") != "fix":
        return None
    return f"{location['latitude']:.{digits}f}, {location['longitude']:.{digits}f}"


def crash_time(s: Case, pattern: str) -> str:
    try:
        return datetime.fromisoformat(s["crash_time"]).astimezone(INDIA).strftime(pattern)
    except (KeyError, ValueError, TypeError):
        return "unknown"
