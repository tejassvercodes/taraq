"""Puts the parts together."""

import asyncio
import mimetypes
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from . import dialler, protect, routes_console, routes_incidents, stream, texts, vehicle
from .auth import Identity
from .config import ROOT, credentials
from .directory import load_desks
from .pairing import Pairing
from .settings import Settings
from .store import Store
from .workers import Worker

VERSION = "4.1"
# Some Windows registries call this plain text, and browsers refuse to run it.
mimetypes.add_type("text/javascript", ".js")


def background(store: Store) -> list[Worker]:
    return [
        Worker("timer", store.tick, 0.2),
        Worker("call", lambda: dialler.dial_all(store), 0.4),
        # Separate, so a slow answer about one call never delays the next.
        Worker("results", lambda: dialler.poll_due(store), 0.4),
        Worker("text", lambda: texts.send_all(store), 0.25),
    ]


def create_app(
    path: Path | None = None,
    keys: dict[str, str] | None = None,
    clock: Callable[[], float] = time.time,
    settings: Settings | None = None,
    *,
    workers: bool = True,
) -> FastAPI:
    settings = settings or Settings({})
    desks = load_desks()
    store = Store(path or ROOT / "incidents.sqlite", clock, desks, settings)
    identity = Identity(keys or credentials(), Pairing(clock))
    running = background(store) if workers else []

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        texts.recover(store)
        store.tick()
        tasks = [asyncio.create_task(worker.run()) for worker in running]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            store.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    protect.install(app)
    app.state.store = store
    app.mount("/console/static", StaticFiles(directory=routes_console.WEB), name="console-static")
    app.include_router(routes_console.router(store, identity, desks))
    app.include_router(routes_incidents.router(store, identity))
    app.include_router(stream.router(store, identity))
    app.include_router(vehicle.router(store, identity, clock))

    @app.get("/health")
    def health() -> dict[str, Any]:
        stuck = [worker.name for worker in running if not worker.healthy()]
        if stuck:
            raise HTTPException(503, "Not running: " + ", ".join(stuck))
        return {
            "mode": "training",
            "version": VERSION,
            "live_calls": settings.calls,
            "live_sms": settings.sms,
        }

    return app
