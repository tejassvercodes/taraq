"""Read-only, short-lived viewer for one approved exercise contact."""

import hmac
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi import Depends

from .config import ROOT
from .main import WEB


def create_inbox(token, digest, db_path=None, clock=time.time):
    started = clock()
    lifetime = 45 * 60
    database = Path(db_path or ROOT / "incidents.sqlite").resolve().as_uri() + "?mode=ro"
    bearer = HTTPBearer(auto_error=False)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/")
    def page():
        return FileResponse(WEB / "inbox.html", headers={"Referrer-Policy": "no-referrer"})

    @app.get("/ui.css")
    def css():
        return FileResponse(WEB / "ui.css")

    @app.get("/inbox.js")
    def script():
        return FileResponse(WEB / "inbox.js")

    @app.get("/notification")
    def notification(auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
        supplied = auth.credentials if auth else ""
        if clock() >= started + lifetime or not hmac.compare_digest(supplied.encode(), token.encode()):
            raise HTTPException(401, "Inbox key invalid or session expired")
        try:
            with closing(sqlite3.connect(database, uri=True, timeout=2)) as db:
                rows = db.execute("""SELECT cases.state FROM contact_outbox
                                     JOIN cases ON cases.id=contact_outbox.incident
                                     WHERE queued_at >= ? ORDER BY queued_at DESC""", (started,))
                for row in rows:
                    state = json.loads(row[0])
                    if state.get("contact_digest") != digest:
                        continue
                    if state["activation_state"] != "active" or "late_cancellation_review" in state["flags"]:
                        break
                    delivery = state.get("contact_notifications") or {}
                    if delivery.get("sms") == "simulated":
                        return JSONResponse({"notification": {
                            "status": "simulated", "activated_at": state["activated_at"],
                        }}, headers={"Cache-Control": "no-store"})
        except sqlite3.OperationalError:
            raise HTTPException(503, "Local incident store is unavailable") from None
        return JSONResponse({"notification": None}, headers={"Cache-Control": "no-store"})

    return app
