"""Single-use pairing codes that open a one-hour session. Permanent keys are never sent to a page."""

import secrets
from collections.abc import Callable
from threading import Lock
from typing import NamedTuple

PAGES = {"simulator": "simulator", "dispatcher": "dispatcher", "console": "coordinator"}
CODE_LASTS = 120
SESSION_LASTS = 3600
GUESSES = 5


class Code(NamedTuple):
    value: str
    expires: float
    guesses: int


class Pairing:
    def __init__(self, clock: Callable[[], float]) -> None:
        self.clock = clock
        self.lock = Lock()
        self.codes: dict[str, Code] = {}
        self.sessions: dict[str, tuple[str, float]] = {}

    def identify(self, token: str) -> str | None:
        with self.lock:
            role, expires = self.sessions.get(token, (None, 0.0))
            return role if self.clock() < expires else None

    def end(self, token: str) -> None:
        with self.lock:
            self.sessions.pop(token, None)

    def issue(self, role: str) -> str:
        with self.lock:
            code = str(secrets.randbelow(90_000_000) + 10_000_000)
            self.codes[role] = Code(code, self.clock() + CODE_LASTS, GUESSES)
            return code

    def exchange(self, page: str, guess: str) -> str | None:
        """Trade a code for a session. A wrong guess uses up one of five tries."""
        role = PAGES[page]
        with self.lock:
            code, now = self.codes.pop(role, None), self.clock()
            if not code or code.expires <= now or code.guesses <= 0:
                return None
            if not secrets.compare_digest(code.value.encode(), guess.encode()):
                self.codes[role] = code._replace(guesses=code.guesses - 1)
                return None
            session = secrets.token_urlsafe(32)
            self.sessions = {token: entry for token, entry in self.sessions.items() if entry[1] > now}
            self.sessions[session] = (role, now + SESSION_LASTS)
            return session
