"""Background loops that survive errors and report their own health."""

import asyncio
import logging
import time
from collections.abc import Callable

logger = logging.getLogger("taraq.workers")
LONGEST_PAUSE = 5.0


class Worker:
    """Run one step again and again on a thread. An error is logged, never fatal."""

    def __init__(
        self, name: str, step: Callable[[], object], delay: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.name, self.step, self.delay, self.clock = name, step, delay, clock
        self.failures = 0
        self.last_success = clock()

    async def run(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.step)
            except Exception as error:
                self.failures += 1
                # The message can hold paths or personal data, so only the type is logged.
                logger.error(
                    "%s worker failed %s times in a row: %s", self.name, self.failures, type(error).__name__
                )
            else:
                self.failures = 0
                self.last_success = self.clock()
            await asyncio.sleep(min(self.delay * 2 ** min(self.failures, 10), LONGEST_PAUSE))

    def healthy(self, limit: float = 10.0) -> bool:
        return self.clock() - self.last_success <= limit
