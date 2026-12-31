"""Checks every request before anything else sees it, and every reply before it leaves."""

import asyncio
from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY = 65_536
BODY_WITHIN = 10  # seconds
HOSTS = ("127.0.0.1", "localhost")
POLICY = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'self'",
    )
)
ALWAYS = {
    "Content-Security-Policy": POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def _refusal(headers: Mapping[str, str]) -> Response | None:
    host = headers.get("host", "")
    if host.rsplit(":", 1)[0] not in HOSTS:
        return PlainTextResponse("Unknown host", 400)
    # The car app sends no origin. A browser always names the page that is asking.
    if headers.get("origin", f"http://{host}") != f"http://{host}":
        return PlainTextResponse("Other websites cannot use this server", 403)
    length = headers.get("content-length", "0")
    if not length.isdecimal() or len(length) > 9 or int(length) > MAX_BODY:
        return PlainTextResponse("Too large", 413)
    return None


def _keep(path: str) -> str:
    """The 3D library never changes. Other files are checked each time, and incident data is never kept."""
    if path.startswith("/console/static/vendor/"):
        return "public, max-age=86400"
    return "no-cache" if path.startswith("/console/static/") else "no-store"


async def _read(receive: Receive) -> bytes | None:
    """The whole body, or None as soon as it is too large. The stated length is not trusted."""
    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if len(body) > MAX_BODY:
            return None
        if not message.get("more_body"):
            return body


class Protect:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            if _refusal(Headers(scope=scope)):
                await receive()
                await send({"type": "websocket.close", "code": 1008})
                return
            await self.app(scope, receive, send)
        elif scope["type"] == "http":
            await self._http(scope, receive, send)
        else:
            await self.app(scope, receive, send)

    async def _http(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def guarded(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(ALWAYS)
                headers["Cache-Control"] = _keep(scope["path"])
            await send(message)

        refused = _refusal(Headers(scope=scope))
        body = None
        if not refused:
            try:
                body = await asyncio.wait_for(_read(receive), BODY_WITHIN)
                refused = PlainTextResponse("Too large", 413) if body is None else None
            except asyncio.TimeoutError:
                refused = PlainTextResponse("Too slow", 408)
        if refused:
            await refused(scope, receive, guarded)
            return
        waiting = [{"type": "http.request", "body": body, "more_body": False}]

        async def replay() -> Message:
            return waiting.pop() if waiting else await receive()

        await self.app(scope, replay, guarded)


async def _explain(request: Request, error: Exception) -> JSONResponse:
    """Say which field was wrong without repeating its value. It could be a phone number."""
    found = error.errors() if isinstance(error, RequestValidationError) else []
    problems = []
    for item in found:
        where = [ascii(part).strip("'") for part in item["loc"]]
        problems.append({"type": item["type"], "loc": where, "msg": ascii(item["msg"])[1:-1]})
    return JSONResponse({"detail": problems}, 422)


def install(app: FastAPI) -> None:
    app.add_middleware(Protect)
    app.add_exception_handler(RequestValidationError, _explain)
