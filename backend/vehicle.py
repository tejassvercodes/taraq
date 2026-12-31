"""Signals from the crash simulator, and what the car decided about each one."""

import json
from collections.abc import Callable
from pathlib import Path
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import Field

from .auth import Identity
from .cases import require
from .models import Record
from .routes_console import ROADS, WEB
from .store import Store

CONFIG = Path(__file__).resolve().parents[1] / "data" / "vehicle.json"
FRESH_FOR = 4  # seconds before a signal is too old for the car to use


class Result(Record):
    result: Literal["below threshold", "possible crash", "rejected"]
    reason: str = Field(min_length=1, max_length=120)


class Signal(Record):
    speed: float = Field(ge=0, le=240)
    g: float = Field(ge=0, le=100)
    direction: Literal["Front", "Rear", "Left", "Right"]
    belt: bool
    airbag: bool
    rollover: bool
    engine: bool
    response: Literal["unknown", "no reply", "responsive"]
    accuracy: float = Field(gt=0, le=1000)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    network: bool
    impact: bool


def load_config() -> dict[str, Any]:
    """The crash threshold, and one stretch of real road for each direction."""
    config: dict[str, Any] = json.loads(CONFIG.read_text(encoding="utf8"))
    if not 1.2 < config["threshold"] <= 8 or not 0 < config["accuracy"] <= 1000:
        raise ValueError("vehicle.json")
    lines = ROADS.read_text(encoding="utf8").splitlines()
    routes = {}
    for side in config["routes"]:
        way = max((line for line in lines if line.startswith(f"W|NH-16|{side}|")), key=len)
        routes[side] = [[float(part) for part in point.split(",")] for point in way.split("|")[-1].split(";")]
    config["routes"] = routes
    return config


class Signals:
    """Holds only the latest signal. Impacts are also written to the database."""

    def __init__(self, store: Store, clock: Callable[[], float], threshold: float) -> None:
        self.store, self.clock, self.threshold = store, clock, threshold
        self.lock = Lock()
        self.latest: dict[str, Any] = {}

    def publish(self, body: Signal) -> str:
        with self.lock:
            now = self.clock()
            require(not self.latest.get("impact") or now - self.latest["at"] >= 2, "Impact still pending")
            self.latest = {**body.model_dump(), "at": now, "id": uuid4().hex, "threshold": self.threshold}
            if body.impact:
                with self.store.transaction(True) as db:
                    db.execute("INSERT INTO impacts(id,created) VALUES(?,?)", (self.latest["id"], now))
            return str(self.latest["id"])

    def current(self) -> dict[str, Any]:
        with self.lock:
            fresh = self.latest and self.clock() - self.latest["at"] < FRESH_FOR
            return dict(self.latest) if fresh else {}

    def record(self, sample: str, body: Result) -> None:
        with self.store.transaction(True) as db:
            row = db.execute("SELECT result,reason FROM impacts WHERE id=?", (sample,)).fetchone()
            require(row, "Unknown impact")
            same = tuple(row) == (body.result, body.reason)
            require(row["result"] is None or same, "Decision already recorded")
            if row["result"] is None:
                db.execute(
                    "UPDATE impacts SET result=?,reason=?,reported=? WHERE id=?",
                    (body.result, body.reason, self.clock(), sample),
                )

    def result(self, sample: str) -> dict[str, Any]:
        with self.store.transaction() as db:
            row = db.execute("SELECT result,reason,reported FROM impacts WHERE id=?", (sample,)).fetchone()
            require(row, "Unknown impact")
            return dict(row)


def router(store: Store, identity: Identity, clock: Callable[[], float]) -> APIRouter:
    routes, allow = APIRouter(), identity.allow
    config = load_config()
    signals = Signals(store, clock, config["threshold"])

    @routes.get("/simulator")
    def simulator() -> FileResponse:
        return FileResponse(WEB / "simulator.html")

    @routes.get("/signals/config")
    def setup(role: str = allow("simulator")) -> dict[str, Any]:
        return config

    @routes.post("/signals")
    def publish(body: Signal, role: str = allow("simulator")) -> dict[str, str]:
        return {"id": signals.publish(body)}

    @routes.get("/signals")
    def latest(role: str = allow("vehicle")) -> dict[str, Any]:
        return signals.current()

    @routes.post("/signals/{sample}/result")
    def report(sample: str, body: Result, role: str = allow("vehicle")) -> dict[str, bool]:
        signals.record(sample, body)
        return {"recorded": True}

    @routes.get("/signals/{sample}/result")
    def result(sample: str, role: str = allow("simulator")) -> dict[str, Any]:
        return signals.result(sample)

    return routes
