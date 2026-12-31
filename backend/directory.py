"""The fictional hospital desks that take part in the drill."""

import json
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter

from .models import ID, Record, Text

FILE = Path(__file__).resolve().parents[1] / "data" / "desks.json"


class HospitalDesk(Record):
    desk_id: ID
    name: Text
    fictional: Literal[True]
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    emergency_capable: bool
    consented: bool
    available: bool
    coverage: list[Text] = Field(default_factory=list)


def load_desks(file: Path = FILE) -> list[HospitalDesk]:
    desks = TypeAdapter(list[HospitalDesk]).validate_python(json.loads(file.read_text(encoding="utf8")))
    if len({desk.desk_id for desk in desks}) != len(desks):
        raise ValueError("Desk IDs must be unique")
    return desks
