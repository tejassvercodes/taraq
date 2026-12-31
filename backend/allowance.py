"""How many live calls and texts are left. Reaching a limit never deletes history."""

from sqlite3 import Connection

from .settings import Settings


def used(db: Connection, channel: str) -> int:
    row = db.execute(
        """SELECT count(*) FROM jobs WHERE channel=? AND live=1
        AND (channel!='SMS' OR NOT EXISTS (SELECT 1 FROM prior_sms_allowance WHERE job_id=jobs.id))
        AND (channel!='CALL' OR NOT EXISTS (SELECT 1 FROM prior_call_allowance WHERE job_id=jobs.id))""",
        (channel,),
    ).fetchone()
    return int(row[0])


def available(db: Connection, settings: Settings, channel: str, incident: str) -> bool:
    here = db.execute(
        "SELECT count(*) FROM jobs WHERE incident=? AND channel=? AND live=1", (incident, channel)
    ).fetchone()[0]
    return used(db, channel) < settings.limits[channel + "_TOTAL"] and bool(
        here < settings.limits[channel + "_PER_CASE"]
    )
