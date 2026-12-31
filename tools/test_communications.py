"""Checks one provider by hand. Nothing is sent without --send."""

import argparse
import os
import subprocess
import sys
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4
from xml.etree import ElementTree

import httpx
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.allowance import available
from backend.communications import SARVAM, phone, sarvam_request, submit_call
from backend.config import ROOT
from backend.fast2sms import submit
from backend.settings import Settings
from backend.store import Store
from tools.car import Car, is_on, text

APPROVE = "SEND ONE"
APPROVE_CALL = "CALL ONE"
DRILL = "TARAQ TRAINING DRILL, not a real emergency. SMS connection check. No action needed. Ref "


def saved_contact(serial: str, needs_consent: bool = False) -> str:
    """The number saved in the car, so a test can only reach the person who agreed."""
    try:
        saved = Car(serial).settings()
    except (OSError, subprocess.SubprocessError, ElementTree.ParseError):
        raise ValueError("Could not read the saved contact from the debug emulator.") from None
    if not text(saved, "contact"):
        raise ValueError("Save a contact in TARAQ Settings first.")
    if needs_consent and not is_on(saved, "sms"):
        raise ValueError("Contact has not consented to drill SMS.")
    return phone(text(saved, "number"))


def reserve(settings: Settings, channel: str) -> tuple[Store, str]:
    """Counted in the same allowance as the server, before anything is sent."""
    ROOT.mkdir(exist_ok=True)
    store, job = Store(ROOT / "exercise.sqlite"), uuid4().hex
    status = "sending" if channel == "SMS" else "result_unknown"
    with store.transaction(True) as db:
        if not available(db, settings, channel, "tool-" + job):
            raise ValueError(channel + " limit reached")
        row = (job, "tool-" + job, channel, store.clock(), status)
        db.execute("INSERT INTO jobs VALUES(?,?,?,0,?,?,1)", row)
    return store, job


def finish(store: Store, job: str, status: str) -> None:
    with store.transaction(True) as db:
        db.execute("UPDATE jobs SET status=? WHERE id=?", (status, job))


def send_text(settings: Settings, emulator: str) -> bool:
    """One billable text to the approved contact, counted in the allowance before it is sent."""
    target = saved_contact(emulator, needs_consent=True)
    if target not in settings.sms_numbers.values():
        raise ValueError("Contact not on SMS_APPROVED_RECIPIENTS")
    if input(f"One billable TRAINING DRILL SMS to **{target[-2:]}. Type {APPROVE} to approve: ") != APPROVE:
        print("Cancelled.")
        return True
    if saved_contact(emulator, needs_consent=True) != target:
        raise ValueError("Contact changed")
    store, job = reserve(settings, "SMS")
    status, reason = submit(settings, target, DRILL + job[:8])
    finish(store, job, status)
    print(status, reason)
    return status in ("submitted", "awaiting_approval")


def fast2sms(args: argparse.Namespace) -> bool:
    load_dotenv(ROOT.parent / ".env", override=True, interpolate=False)
    settings = Settings({**os.environ, "LIVE_CALLS": "false"})
    if settings.provider != "fast2sms":
        raise ValueError("Set SMS_PROVIDER to fast2sms. No request made.")
    if not args.send:
        print("Fast2SMS settings checked locally. LIVE_SMS is", "on." if settings.sms else "off.")
        print("No request made.")
        return True
    if not settings.sms:
        raise ValueError("LIVE_SMS is off")
    if not args.emulator:
        raise ValueError("Select the car with --emulator")
    return send_text(settings, args.emulator)


def check_access(env: Mapping[str, str]) -> bool:
    """Ask Sarvam for an empty hour of call records. This cannot place a call."""
    scope = "/".join(
        quote(env[name], safe="") for name in ("SARVAM_ORG_ID", "SARVAM_WORKSPACE_ID", "SARVAM_AGENT_ID")
    )
    now = datetime.now(timezone.utc).replace(microsecond=0)
    params = {"start_datetime": (now - timedelta(hours=1)).isoformat(), "end_datetime": now.isoformat()}
    with httpx.Client(timeout=15, trust_env=False) as client:
        response = client.get(
            f"{SARVAM}/analytics/v1/{scope}/interactions",
            headers={"X-API-Key": env["SARVAM_API_KEY"]},
            params={**params, "limit": "1"},
        )
    print(f"Sarvam answered HTTP {response.status_code}. No call requested.")
    return response.is_success


def call(args: argparse.Namespace) -> bool:
    env = {name: value.strip() for name, value in os.environ.items() if value.strip()}
    if args.check_auth:
        return check_access(env)
    recipient = phone(env["TARAQ_CALL_TEST_TO"])
    if args.emulator and saved_contact(args.emulator) != recipient:
        raise ValueError("The saved contact must match the configured test recipient.")
    request = sarvam_request(env, recipient)
    if not args.send:
        print("Configuration checked locally. No request made.")
        return True
    if (
        input(f"One billable TRAINING DRILL call to **{recipient[-2:]}. Type {APPROVE_CALL}: ")
        != APPROVE_CALL
    ):
        print("Cancelled.")
        return True
    limits = {name: env[name] for name in ("CALL_TOTAL", "CALL_PER_CASE") if name in env}
    store, job = reserve(Settings(limits), "CALL")
    result, _ = submit_call(request, print)
    finish(store, job, {"submitted": "accepted", "rejected": "failed"}.get(result, "result_unknown"))
    print("Sarvam:", result, "- check its console before running another test.")
    return result == "submitted"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel", choices=["call", "fast2sms"])
    parser.add_argument("--emulator", help="use the contact saved in this debug emulator")
    parser.add_argument("--send", action="store_true", help="make one real provider request")
    parser.add_argument("--check-auth", action="store_true", help="check Sarvam access without a call")
    args = parser.parse_args()
    if args.check_auth and (args.channel != "call" or args.send):
        parser.error("--check-auth works only with call, and not together with --send")
    try:
        ok = call(args) if args.channel == "call" else fast2sms(args)
    except KeyError as error:
        parser.exit(2, f"Configuration error: missing {error.args[0]}\n")
    except ValueError as error:
        parser.exit(2, f"Configuration error: {error}\n")
    except httpx.RequestError:
        parser.exit(1, "Could not reach the provider.\n")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
