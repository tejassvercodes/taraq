"""Measure the slowest everyday operations on this computer: python -m tools.bench"""

import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Literal

from backend.directory import load_desks
from backend.models import Incident
from backend.store import Store

CLOSED = 5_000
LIMITS = {"create": 8.0, "queue": 10.0}


def incident(number: int, trigger: Literal["simulated_impact", "manual_sos"]) -> Incident:
    name = f"bench-{number}"
    return Incident(
        event_id=name,
        mode="training",
        source_id="bench",
        incident_id=name,
        trigger_id=name,
        trigger=trigger,
        occurred_at=datetime.now(timezone.utc),
    )


def fill(store: Store) -> None:
    """Add closed incidents by copying one, as a busy year would leave them."""
    store.write("vehicle", "bench-0", "create", incident(0, "manual_sos"))
    with store.transaction(True) as db:
        state = json.loads(db.execute("SELECT state FROM cases").fetchone()[0])
        state["activation_state"] = "closed"
        rows = [(f"old-{i}", "old", f"old-{i}", json.dumps(state), "closed") for i in range(CLOSED)]
        db.executemany(
            "INSERT INTO cases(id,source,trigger_id,state,activation_state) VALUES(?,?,?,?,?)", rows
        )


def measure() -> dict[str, float]:
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / "bench.sqlite", desks=load_desks())
        fill(store)
        times: dict[str, list[float]] = {name: [] for name in LIMITS}
        for number in range(1, 101):
            new = incident(number, "simulated_impact")
            began = time.perf_counter()
            store.write("vehicle", new.incident_id, "create", new)
            times["create"].append(time.perf_counter() - began)
            began = time.perf_counter()
            store.queue("coordinator")
            times["queue"].append(time.perf_counter() - began)
        store.close()
    return {name: round(median(taken) * 1000, 2) for name, taken in times.items()}


def main() -> None:
    results = measure()
    print(f"With {CLOSED:,} closed incidents, median milliseconds:")
    for name, took in results.items():
        print(f"  {name:8}{took:8}   limit {LIMITS[name]}")
    if any(took > LIMITS[name] for name, took in results.items()):
        raise SystemExit("Slower than the limit")


if __name__ == "__main__":
    main()
