"""Live updates of one incident over a WebSocket."""

import asyncio
import time

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from .auth import STAFF, Identity
from .models import ID
from .store import Store

MAY_WATCH = ("vehicle", "voice", *STAFF)
SIGN_IN_WITHIN = 5
CHECK_SESSION = 1.0
READ_ANYWAY = 5.0  # in case another process changed the database


async def _until_closed(ws: WebSocket) -> None:
    while True:
        await ws.receive_text()


async def _follow(ws: WebSocket, store: Store, identity: Identity, incident: str) -> None:
    token = await asyncio.wait_for(ws.receive_text(), SIGN_IN_WITHIN)
    closed = asyncio.create_task(_until_closed(ws))
    version, read_at = -1, 0.0
    try:
        with store.changes.watch(incident) as changed:
            while not closed.done():
                # Asked every time, so signing out or running out also ends the live page.
                role = identity.identify(token)
                if role not in MAY_WATCH:
                    raise HTTPException(403)
                if changed.is_set() or version < 0 or time.monotonic() - read_at > READ_ANYWAY:
                    changed.clear()
                    read_at = time.monotonic()
                    state = await asyncio.to_thread(store.snapshot, role, incident)
                    if state["version"] != version:
                        version = state["version"]
                        await ws.send_json(state)
                news = asyncio.create_task(changed.wait())
                await asyncio.wait((news, closed), timeout=CHECK_SESSION, return_when=asyncio.FIRST_COMPLETED)
                news.cancel()
        closed.result()
    finally:
        closed.cancel()


def router(store: Store, identity: Identity) -> APIRouter:
    routes = APIRouter()

    @routes.websocket("/incidents/{incident}/updates")
    async def updates(ws: WebSocket, incident: ID) -> None:
        await ws.accept()
        try:
            await _follow(ws, store, identity, incident)
        except (HTTPException, asyncio.TimeoutError, KeyError):
            # A KeyError means the message was not text.
            await ws.close(code=1008)
        except WebSocketDisconnect:
            pass

    return routes
