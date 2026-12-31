"""Tells open pages that an incident changed, so they do not have to keep asking."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock

Listener = tuple[asyncio.AbstractEventLoop, asyncio.Event]


class Changes:
    def __init__(self) -> None:
        self.lock = Lock()
        self.listeners: dict[str, list[Listener]] = {}

    def publish(self, incident: str) -> None:
        """May be called from any thread, after the change is saved."""
        with self.lock:
            for loop, event in self.listeners.get(incident, ()):
                if not loop.is_closed():
                    loop.call_soon_threadsafe(event.set)

    @contextmanager
    def watch(self, incident: str) -> Iterator[asyncio.Event]:
        """The event is set at every change. Clear it before reading, and none is missed."""
        listener = (asyncio.get_running_loop(), asyncio.Event())
        with self.lock:
            self.listeners.setdefault(incident, []).append(listener)
        try:
            yield listener[1]
        finally:
            with self.lock:
                left = self.listeners[incident]
                left.remove(listener)
                if not left:
                    del self.listeners[incident]
