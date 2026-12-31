"""The desk pages, what they need to load, and pairing."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from .auth import LEADS, STAFF, Identity, Token
from .directory import HospitalDesk
from .models import Record
from .pairing import PAGES
from .store import Store

WEB = Path(__file__).with_name("web")
ROADS = WEB.parents[1] / "android/app/src/main/res/raw/roads.txt"


class Exchange(Record):
    page: Literal["simulator", "dispatcher", "console"]
    code: str


def _private(data: dict[str, str]) -> JSONResponse:
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


def router(store: Store, identity: Identity, desks: Sequence[HospitalDesk]) -> APIRouter:
    routes, allow = APIRouter(), identity.allow

    @routes.get("/dispatcher")
    @routes.get("/console")
    def console() -> FileResponse:
        return FileResponse(WEB / "console.html")

    @routes.get("/console/session")
    def session(role: str = allow(*STAFF)) -> dict[str, str]:
        return {"role": role}

    @routes.get("/console/queue")
    def queue(role: str = allow(*STAFF)) -> list[dict[str, Any]]:
        return store.queue(role)

    @routes.get("/console/map")
    def road_map(role: str = allow(*LEADS, "simulator")) -> FileResponse:
        return FileResponse(ROADS, media_type="text/plain")

    @routes.get("/desks")
    def directory(role: str = allow(*LEADS)) -> list[HospitalDesk]:
        return list(desks)

    @routes.post("/pair/new")
    def new_code(role: str = allow(*PAGES.values(), permanent=True)) -> JSONResponse:
        return _private({"code": identity.pairing.issue(role)})

    @routes.post("/pair/exchange")
    def exchange(body: Exchange) -> JSONResponse:
        opened = identity.pairing.exchange(body.page, body.code)
        if not opened:
            raise HTTPException(401, "Pairing code invalid or expired")
        return _private({"session": opened})

    @routes.post("/session/end", status_code=204)
    def end(token: Token) -> None:
        identity.pairing.end(token.credentials if token else "")

    return routes
