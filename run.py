"""Starts the local server. Without --live, every call and text is simulated."""

import argparse
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from backend.config import ROOT, credentials
from backend.main import create_app
from backend.settings import Settings
from preflight import check
from tools.car import Car

APPROVE = "START LIVE"


def live_settings(serial: str, port: int) -> Settings:
    """Checks everything first, then asks the person at the keyboard."""
    load_dotenv(Path(__file__).with_name(".env"), override=True, interpolate=False)
    if not check(serial, port, live=True):
        raise SystemExit("Live preflight failed")
    if input(f"Billable TRAINING DRILL. Type {APPROVE} to enable configured channels: ") != APPROVE:
        raise SystemExit("Cancelled")
    return Settings()


def open_when_ready(server: uvicorn.Server, page: str, car: Car | None) -> None:
    while not server.started:
        time.sleep(0.2)
    if car:
        car.open_app()
    webbrowser.open_new_tab(page)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8040)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--simulate", action="store_true", help="the default")
    mode.add_argument("--live", action="store_true", help="real calls and texts, after checks and approval")
    parser.add_argument("--serial", default="emulator-5576")
    parser.add_argument("--open-pages", action="store_true")
    args = parser.parse_args()

    settings = live_settings(args.serial, args.port) if args.live else Settings({})
    database = "exercise.sqlite" if settings.calls or settings.sms else "demo-simulation.sqlite"
    app = create_app(ROOT / database, credentials(), settings=settings)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port, access_log=False))
    page = f"http://127.0.0.1:{args.port}/simulator"
    print(page)
    if args.open_pages:
        car = Car(args.serial) if args.live else None
        threading.Thread(target=open_when_ready, args=(server, page, car), daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
