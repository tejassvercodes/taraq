"""Storage stays fast as closed incidents pile up, and older databases still open."""

import sqlite3

from helpers import BASE, KEYS, Drill

from backend.main import create_app


def test_the_queue_uses_an_index(tmp_path):
    drill = Drill(tmp_path, trigger="manual_sos")
    plan = drill.rows("EXPLAIN QUERY PLAN SELECT state FROM cases WHERE activation_state='active'")
    assert "active_cases" in str(plan)
    assert drill.rows("SELECT activation_state FROM cases") == [("active",)]


def test_a_database_from_the_submitted_version_is_upgraded(tmp_path):
    drill = Drill(tmp_path, trigger="manual_sos")
    drill.store.close()
    with sqlite3.connect(drill.path) as db:
        db.execute("DROP INDEX active_cases")
        db.execute("ALTER TABLE cases DROP COLUMN activation_state")
        db.execute("INSERT INTO cases(id,source,trigger_id,state) VALUES('bad','s','t','{')")
    db.close()
    assert [case["incident_id"] for case in drill.restart().queue("coordinator")] == ["D1"]


def test_one_unreadable_incident_does_not_hide_the_others(tmp_path):
    drill = Drill(tmp_path, trigger="manual_sos")
    with drill.store.transaction(True) as db:
        columns = "id,source,trigger_id,state,activation_state"
        db.execute(f"INSERT INTO cases({columns}) VALUES('bad','s','t','{{','active')")
    assert [case["incident_id"] for case in drill.store.queue("coordinator")] == ["D1"]


def test_closing_releases_the_file(tmp_path):
    path = tmp_path / "x.sqlite"
    store = create_app(path, KEYS, lambda: BASE, workers=False).state.store
    store.queue("coordinator")
    store.close()
    path.unlink()
    assert not path.with_name("x.sqlite-wal").exists()
