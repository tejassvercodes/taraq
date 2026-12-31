import asyncio
import json
import sqlite3
import threading
import time

from fastapi.testclient import TestClient
from helpers import BASE, KEYS, PATH, START, auth

from backend.main import create_app
from backend.store import Store
from backend.workers import Worker


def run_for(worker, seconds):
    async def go():
        task = asyncio.create_task(worker.run())
        await asyncio.sleep(seconds)
        task.cancel()

    asyncio.run(go())


def test_worker_continues_after_an_error(caplog):
    calls = []

    def step():
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked at C:/private")

    run_for(Worker("timer", step, 0.01), 0.4)
    assert len(calls) > 2
    assert "timer" in caplog.text and "OperationalError" in caplog.text
    assert "private" not in caplog.text


def test_worker_waits_longer_after_repeated_errors():
    calls = []

    def step():
        calls.append(time.monotonic())
        raise ValueError

    run_for(Worker("timer", step, 0.02), 0.5)
    assert 3 <= len(calls) <= 6


def test_health_reports_a_stuck_worker_and_recovers():
    now = [100.0]
    worker = Worker("timer", lambda: None, 0.2, lambda: now[0])
    now[0] += 10
    assert worker.healthy()
    now[0] += 1
    assert not worker.healthy()
    run_for(worker, 0.05)
    assert worker.healthy()


def test_overdue_countdown_activates_after_a_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(Store, "timeout", 0.2)
    now = [BASE]
    path = tmp_path / "locked.sqlite"
    with TestClient(create_app(path, KEYS, lambda: now[0]), headers=auth()) as client:
        assert client.post("/incidents", json=START, headers=auth()).status_code == 200
        other = sqlite3.connect(path)
        other.execute("BEGIN IMMEDIATE")
        now[0] += 35
        time.sleep(0.8)
        other.rollback()
        other.close()
        deadline = time.monotonic() + 5
        state = "countdown"
        while state != "active" and time.monotonic() < deadline:
            time.sleep(0.1)
            state = client.get(PATH, headers=auth()).json()["activation_state"]
        assert state == "active"
        assert client.get("/health").status_code == 200


def test_one_unreadable_incident_does_not_stop_the_others(tmp_path):
    now = [BASE]
    store = create_app(tmp_path / "bad.sqlite", KEYS, lambda: now[0], workers=False).state.store
    from backend.models import Incident

    for iid in ("D1", "D2"):
        store.write("vehicle", iid, "create", Incident(**dict(START, incident_id=iid, trigger_id=iid)))
    with store.transaction(True) as db:
        db.execute("UPDATE cases SET state='{broken' WHERE id='D1'")
    now[0] += 35
    store.tick()
    store.tick()
    assert store.snapshot("vehicle", "D2")["activation_state"] == "active"
    with store.transaction() as db:
        assert db.execute("SELECT next_due FROM cases WHERE id='D1'").fetchone()[0] > now[0]
        assert json.loads(db.execute("SELECT state FROM cases WHERE id='D2'").fetchone()[0])["version"] >= 2


def test_workers_run_on_separate_threads_without_blocking_requests(tmp_path):
    release = threading.Event()
    worker = Worker("slow", lambda: release.wait(1), 0.01)

    async def go():
        task = asyncio.create_task(worker.run())
        started = time.monotonic()
        await asyncio.sleep(0.05)
        elapsed = time.monotonic() - started
        release.set()
        task.cancel()
        return elapsed

    assert asyncio.run(go()) < 0.5
