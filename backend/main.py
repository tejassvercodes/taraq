import asyncio
import os
import secrets
import time
import httpx
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPBearer
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from . import models as m
from .config import ROOT, credentials, voice_status
from .communications import call_contact, contact_digest, desk_call_outcome, desk_request, phone, sarvam_request, setting, submit_call
from .directory import load_desks
from .selection import eligible
from .store import Store

bearer = HTTPBearer(auto_error=False)
WEB = Path(__file__).with_name("web")
STAFF = ("coordinator", "supervisor", "dispatcher", "intake", "hospital")


def create_app(path=None, keys=None, clock=time.time, settings=None):
    keys = credentials() if keys is None else keys
    desks = load_desks()
    store = Store(path or ROOT / "incidents.sqlite", clock, desks)
    store.settings=settings
    contact_request = None
    approved_digest = None
    exercise_request = None
    exercise_desk = None
    if settings is None and os.getenv("TARAQ_ENABLE_CONTACT_CALLS") == "1" and path is None:
        recipient = phone(setting("TARAQ_CALL_TEST_TO"))
        contact_request = sarvam_request(recipient)
        approved_digest = contact_digest(recipient)
    if settings is None and os.getenv("TARAQ_ENABLE_DESK_EXERCISE") == "1" and path is None:
        exercise_desk = setting("TARAQ_DESK_TEST_ID")
        if not any(d.desk_id == exercise_desk and eligible(d) for d in desks):
            raise ValueError("TARAQ_DESK_TEST_ID must identify an eligible exercise desk")
        exercise_request = sarvam_request(phone(setting("TARAQ_CALL_TEST_TO")))

    async def scheduler():
        while True:
            await asyncio.sleep(0.2)
            await asyncio.to_thread(store.tick)

    async def contact_worker():
        if settings:
            from .delivery import work
            while True:
                await asyncio.to_thread(work,store)
                await asyncio.sleep(.4)
        while True:
            iid = await asyncio.to_thread(store.claim_contact_call, approved_digest, contact_request is not None)
            if iid is not None:
                status = await asyncio.to_thread(call_contact, contact_request)
                await asyncio.to_thread(store.finish_contact_call, iid, status)
            await asyncio.sleep(0.25)

    async def sms_loop():
        from .sms_worker import work
        while True:
            await asyncio.to_thread(work,store)
            await asyncio.sleep(.25)

    @asynccontextmanager
    async def lifespan(app):
        from .sms_worker import recover
        recover(store)
        sms=asyncio.create_task(sms_loop()) if settings and settings.provider=="fast2sms" else None
        app.state.sms=sms
        store.tick()
        task = asyncio.create_task(scheduler())
        notifications = asyncio.create_task(contact_worker())
        app.state.worker = task
        app.state.notifications = notifications
        try:
            yield
        finally:
            if sms:
                sms.cancel()
                with suppress(asyncio.CancelledError):
                    await sms
            task.cancel()
            notifications.cancel()
            with suppress(asyncio.CancelledError):
                await task
            with suppress(asyncio.CancelledError):
                await notifications

    app = FastAPI(title="TARAQ · Training only", version="4.0.0", lifespan=lifespan)
    app.state.store = store
    app.mount("/console/static", StaticFiles(directory=WEB), name="console-static")

    from .pairing import Pairing
    pairing=Pairing(clock)
    def identify(token):
        paired=pairing.identify(token)
        if paired:return paired
        for role, key in keys.items():
            if secrets.compare_digest(token.encode(), key.encode()):
                return role
        raise HTTPException(401, "Local role token required")

    def allow(*roles):
        def auth(token=Depends(bearer)):
            role = identify(token.credentials if token else "")
            if roles and role not in roles:
                raise HTTPException(403, "Role cannot perform this action")
            return role
        return Depends(auth)

    pairing.mount(app,allow)
    from .vehicle import mount
    mount(app, allow, WEB, clock)

    @app.post("/gateway/next")
    def next_sms(role=allow("gateway")):
        return {}
    @app.post("/gateway/{job}/{status}")
    def sms_status(job:m.ID,status:str,role=allow("gateway")):
        raise HTTPException(409,"Phone route disabled")

    @app.post("/incidents/{iid}/withdraw-sms")
    def withdraw_sms(iid:m.ID,role=allow("vehicle")):
        from .sms_worker import revoke
        return revoke(store,iid)

    @app.get("/health")
    def health():
        if app.state.worker.done() or app.state.notifications.done() or (app.state.sms and app.state.sms.done()):
            raise HTTPException(503, "Timer worker stopped")
        return {"mode": "training", "version": "4.0", "live_calls": bool(settings and settings.calls), "live_sms": bool(settings and settings.sms)}

    @app.get("/config/voice")
    def voice(role=allow("supervisor")):
        status=voice_status()
        if settings:
            status.update(adapter="sarvam" if settings.calls else "simulated",live_calls=settings.calls)
        return status

    @app.get("/desks")
    def directory(role=allow("coordinator", "supervisor")):
        return desks

    @app.get("/dispatcher", include_in_schema=False)
    @app.get("/console", include_in_schema=False)
    def console():
        return FileResponse(WEB / "console.html")

    @app.get("/console/session")
    def console_session(role=allow(*STAFF)):
        return {"role": role}

    @app.get("/console/queue")
    def console_queue(role=allow(*STAFF)):
        return store.queue(role)

    @app.get("/console/map")
    def console_map(role=allow("coordinator", "supervisor", "simulator")):
        roads = WEB.parents[1] / "android/app/src/main/res/raw/roads.txt"
        return FileResponse(roads, media_type="text/plain")

    @app.post("/incidents")
    def create(body: m.Incident, role=allow("vehicle")):
        return store.write(role, body.incident_id, "create", body)

    @app.get("/incidents")
    def active(role=allow("coordinator", "supervisor")):
        return store.queue(role)

    @app.get("/incidents/{iid}")
    def snapshot(iid: m.ID, role=allow("vehicle", *STAFF, "voice")):
        return store.snapshot(role, iid)

    @app.get("/incidents/{iid}/events")
    def history(iid: m.ID, after: int = 0, role=allow("coordinator", "supervisor")):
        return store.history(iid, after)

    @app.post("/incidents/{iid}/desk-exercise")
    def desk_exercise(iid: m.ID, body: m.DeskExercise, role=allow("coordinator")):
        if exercise_request is None:
            raise HTTPException(409, "Desk exercise calling is disabled")
        context = store.reserve_desk_call(iid, exercise_desk, body.location_revision)
        status, attempt_id = submit_call(desk_request(exercise_request, context))
        return store.finish_desk_call(iid, status, attempt_id)

    @app.post("/incidents/{iid}/desk-exercise/reconcile")
    def reconcile_desk_exercise(iid: m.ID, role=allow("coordinator")):
        if exercise_request is None:
            raise HTTPException(409, "Desk exercise calling is disabled")
        state = store.snapshot(role, iid)
        call = (state.get("call") or {}).get("exercise_call", {})
        if not call.get("attempt_id"):
            raise HTTPException(409, "No Sarvam attempt ID to reconcile")
        try:
            outcome = desk_call_outcome(exercise_request, call["attempt_id"], call["reserved_at"])
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            raise HTTPException(502, "Unable to check the Sarvam attempt")
        if outcome is None:
            return {"status": "pending", "case": state}
        return {"status": "recorded", "case": store.record_desk_outcome(iid, call["attempt_id"], outcome)}

    def register(op, model, allowed):
        def action(iid: m.ID, body: model, role=allow(allowed)):
            return store.write(role, iid, op, body)
        app.post("/incidents/{iid}/" + op, name=op)(action)

    register("decision", m.Decision, "vehicle")
    register("observations", m.Observation | m.JourneyContext, "vehicle")
    register("follow-up", m.FollowUp, "coordinator")
    register("desk", m.DeskChoice, "coordinator")
    register("location", m.Correction, "coordinator")
    register("claims", m.Claim, "voice")
    register("dispatch", m.Dispatch, "dispatcher")
    register("intake", m.Intake, "intake")
    register("hospital", m.Desk, "hospital")

    @app.websocket("/incidents/{iid}/updates")
    async def stream(ws: WebSocket, iid: m.ID):
        await ws.accept()
        try:
            role = identify(await asyncio.wait_for(ws.receive_text(), timeout=5))
            if role in ("simulator","gateway"): raise HTTPException(403)
            version = -1
            while True:
                state = await asyncio.to_thread(store.snapshot, role, iid)
                if state["version"] != version:
                    await ws.send_json(state)
                    version = state["version"]
                try:
                    await asyncio.wait_for(ws.receive_text(), timeout=0.25)
                except asyncio.TimeoutError:
                    pass
        except (HTTPException, asyncio.TimeoutError):
            await ws.close(code=1008)
        except WebSocketDisconnect:
            pass

    return app
