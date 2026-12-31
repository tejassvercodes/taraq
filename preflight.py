"""Checks that this computer is ready for a drill. It never contacts a provider and sends nothing."""

import argparse
import hashlib
import os
import socket
import sqlite3
import subprocess
from collections.abc import Callable, Mapping
from xml.etree import ElementTree

from dotenv import load_dotenv

from backend import allowance
from backend.config import ROOT, contact_key, credentials
from backend.settings import Settings
from backend.store import Store
from tools.car import Car, is_on, text

BASE = ROOT.parent
APK = BASE / "android/app/build/outputs/apk/drill/app-drill.apk"
BUILD = "Build :app:assembleDrill and run simulate to install and pair"
PROBLEMS = (OSError, ValueError, IndexError, subprocess.SubprocessError, ElementTree.ParseError)


class Report:
    def __init__(self) -> None:
        self.failed: list[str] = []

    def add(self, name: str, ok: bool | None, fix: str = "", required: bool = True) -> bool:
        """None means the check could not be made. That is never shown as a pass."""
        label = "NOT CHECKED" if ok is None else "PASS" if ok else "FAIL"
        print(label, name, "" if ok else "- " + fix)
        if required and not ok:
            self.failed.append(name)
        return bool(ok)


def port_is_free(port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def read_settings(report: Report, env: Mapping[str, str]) -> Settings | None:
    try:
        return Settings(env)
    except ValueError as error:
        # A message with a digit in it could contain part of a number, so it is not shown.
        safe = not any(character.isdigit() for character in str(error))
        report.add("Settings", False, f"Check {error}" if safe else "Check provider settings")
        return None


def check_services(report: Report, settings: Settings, env: Mapping[str, str], live: bool) -> None:
    print("Configured live services:", f"calls {settings.calls}, texts {settings.sms}")
    either = settings.calls or settings.sms
    report.add("Live services requested", either, "Set the LIVE switches only after approval", live)
    line = settings.calls or not live
    for name in ("DISPATCHER_NUMBER", "APPROVED_RECIPIENTS"):
        report.add(name, bool(env.get(name, "").strip()), "Name the approved dispatcher", line)
    for name in ("DRILL_AGENT_CONFIRMED", "LIVE_CALLS"):
        ok = env.get(name, "").lower() in ("1", "true")
        report.add(name, ok, "Confirm the published drill version before enabling", line)
    fix = "Configure the SMS provider and approval list"
    report.add("Fast2SMS", settings.sms, fix, settings.sms or not live)


def check_database(report: Report, settings: Settings) -> dict[str, str] | None:
    try:
        keys = credentials()
        with Store(ROOT / "exercise.sqlite").transaction(True) as db:
            sound = db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            report.add("Live DB integrity", sound, "Check database")
            waiting = "SELECT (SELECT count(*) FROM outbox WHERE status='queued')"
            waiting += " + (SELECT count(*) FROM jobs WHERE status='queued')"
            idle = db.execute(waiting).fetchone()[0] == 0
            report.add("No pending live jobs", idle, "Review old jobs before starting")
            for channel, enabled in (("CALL", settings.calls), ("SMS", settings.sms)):
                left = max(0, settings.limits[channel + "_TOTAL"] - allowance.used(db, channel))
                usable = left > 0 and settings.limits[channel + "_PER_CASE"] > 0
                report.add(f"{channel} remaining {left}", usable, "No allowance", enabled)
        return keys
    except (OSError, ValueError, sqlite3.Error):
        report.add("Database or identities", False, "Check .local permissions and database")
        return None


def is_latest_build(car: Car) -> bool:
    sources = (file for file in (BASE / "android/app/src/main").rglob("*") if file.is_file())
    if not APK.is_file() or APK.stat().st_mtime < max(file.stat().st_mtime for file in sources):
        return False
    return car.installed_digest() == hashlib.sha256(APK.read_bytes()).hexdigest()


def check_car(report: Report, settings: Settings, serial: str, vehicle_key: str) -> None:
    try:
        car = Car(serial)
        connected = car.is_emulator()
    except ValueError:
        connected = False
    report.add("AAOS emulator", connected, "Boot the AAOS emulator or select the correct serial")

    def probe(name: str, look: Callable[[], bool], fix: str, required: bool = True) -> None:
        try:
            found = look() if connected else None
        except PROBLEMS:
            found = None
        report.add(name, found, fix, required)

    def approved() -> bool:
        saved = car.settings()
        return bool(text(saved, "contact")) and text(saved, "number") in settings.sms_numbers.values()

    probe("APK matches local build", lambda: is_latest_build(car), BUILD)
    probe("Vehicle pairing", lambda: car.private("files/vehicle.token") == vehicle_key, BUILD)
    probe("Contact key", lambda: car.private("files/contact.key") == contact_key().hex(), BUILD)
    ask = "Check car settings with the contact's permission"
    probe("Approved saved contact", approved, "Match an approved private contact in the car", settings.sms)
    probe("SMS consent", lambda: is_on(car.settings(), "sms"), ask, settings.sms)
    probe("Direction sharing", lambda: is_on(car.settings(), "journey"), ask)
    probe("Sound prompts", lambda: is_on(car.settings(), "audio", default=True), ask)


def check(serial: str, port: int = 8040, live: bool = False) -> bool:
    report = Report()
    if not report.add(f"Port {port}", port_is_free(port), "Already in use. Release it yourself."):
        return False
    load_dotenv(BASE / ".env", override=True, interpolate=False)
    settings = read_settings(report, os.environ)
    if not settings:
        return False
    check_services(report, settings, os.environ, live)
    keys = check_database(report, settings)
    if not keys:
        return False
    check_car(report, settings, serial, keys["vehicle"])
    print("NOT CHECKED Agent variables, the phone connection, balances and SMS approval.")
    print("Those need the provider's own site or a separately authorised live test.")
    return not report.failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", default="emulator-5576")
    parser.add_argument("--port", type=int, default=8040)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    raise SystemExit(0 if check(args.serial, args.port, args.live) else 1)
