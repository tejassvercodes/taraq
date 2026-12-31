"""A throwaway server for the browser tests: nothing live, a new database, and a clock tests can move."""

import os
import sys
import tempfile
import time
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config import ROLES  # noqa: E402
from backend.main import create_app  # noqa: E402
from backend.settings import Settings  # noqa: E402

ahead = 0.0


def clock() -> float:
    return time.time() + ahead


def main() -> None:
    keys = {role: role + "-browser-test-token" for role in ROLES}
    folder = Path(tempfile.mkdtemp(prefix="taraq-browser-"))
    app = create_app(folder / "test.sqlite", keys, clock, Settings({}))

    @app.post("/test/later/{seconds}")
    def later(seconds: float) -> dict[str, float]:
        global ahead
        ahead += seconds
        return {"ahead": ahead}

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["TARAQ_TEST_PORT"]), access_log=False)


if __name__ == "__main__":
    main()
