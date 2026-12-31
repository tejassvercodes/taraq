"""Operator-only checks for the Stage 4 providers."""

import argparse
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree
from urllib.parse import quote

import httpx


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.communications import phone, sarvam_request, setting


def saved_contact(serial,require_sms=False):
    if not re.fullmatch(r"emulator-[0-9]+", serial):
        raise ValueError("Select a local Android emulator.")
    sdk = os.environ.get("ANDROID_HOME") or Path.home() / "AppData/Local/Android/Sdk"
    adb = Path(sdk) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")

    def shell(*args):
        result = subprocess.run(
            [str(adb), "-s", serial, "shell", *args], capture_output=True,
            text=True, encoding="utf-8", timeout=10, check=True,
        )
        return result.stdout.strip()

    try:
        user = shell("am", "get-current-user")
        if not user.isdecimal():
            raise ValueError("Could not identify the active Android user.")
        prefs = ElementTree.fromstring(shell(
            "run-as", "dev.taraq.guardian", "--user", user,
            "cat", "shared_prefs/settings.xml",
        ))
    except (OSError, subprocess.SubprocessError, ElementTree.ParseError):
        raise ValueError("Could not read the saved contact from the debug emulator.") from None
    if not prefs.findtext("./string[@name='contact']", "").strip():
        raise ValueError("Save a contact in TARAQ Settings first.")
    if require_sms and prefs.find("./boolean[@name='sms'][@value='true']") is None:
        raise ValueError("Contact has not consented to drill SMS.")
    return phone(prefs.findtext("./string[@name='number']", "").strip())


def request_for(channel, recipient):
    if channel == "call":
        return sarvam_request(recipient)

    sid = setting("TWILIO_ACCOUNT_SID")
    if not re.fullmatch(r"AC[0-9a-fA-F]{32}", sid):
        raise ValueError("Invalid TWILIO_ACCOUNT_SID.")
    return (
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        {
            "auth": (setting("TWILIO_API_KEY"), setting("TWILIO_API_SECRET")),
            "data": {
                "From": phone(setting("TWILIO_FROM_NUMBER")),
                "To": recipient,
                "Body": "TARAQ connectivity test. No emergency. No action needed.",
            },
        },
        "sid",
    )


def check_fast(args):
    from dotenv import load_dotenv
    from backend.config import ROOT
    from backend.settings import Settings
    from backend.fast2sms import submit
    from backend.store import Store
    from backend.delivery import available
    from uuid import uuid4
    load_dotenv(ROOT.parent/".env",override=True,interpolate=False)
    env=dict(os.environ,LIVE_CALLS="false")
    if env.get("SMS_PROVIDER","").strip().strip(chr(34)+chr(39)).strip().lower()!="fast2sms":
        raise ValueError("Set SMS_PROVIDER to fast2sms. No request made.")
    cfg=Settings(env)
    if not args.send:
        print("Fast2SMS settings checked locally. LIVE_SMS is "+("on" if cfg.sms else "off")+". No request made.")
        return
    if not cfg.sms:raise ValueError("LIVE_SMS is off")
    if not args.emulator:raise ValueError("Select the car with --emulator")
    target=saved_contact(args.emulator,True)
    if target not in cfg.sms_numbers.values():raise ValueError("Contact not on SMS_APPROVED_RECIPIENTS")
    if input("One billable TRAINING DRILL SMS to **"+target[-2:]+". Type SEND ONE to approve: ")!="SEND ONE":
        print("Cancelled.")
        return
    if saved_contact(args.emulator,True)!=target:raise ValueError("Contact changed")
    ROOT.mkdir(exist_ok=True)
    store=Store(ROOT/"exercise.sqlite")
    job=uuid4().hex
    with store.transaction(True) as db:
        if not available(db,cfg,"SMS","tool-"+job):raise ValueError("SMS limit reached")
        db.execute("INSERT INTO jobs VALUES(?,?,'SMS',0,?,'sending',1)",(job,"tool-"+job,store.clock()))
    status,reason=submit(cfg,target,"TARAQ TRAINING DRILL, not a real emergency. SMS connection check. No action needed. Ref "+job[:8])
    with store.transaction(True) as db:
        db.execute("UPDATE jobs SET status=? WHERE id=?",(status,job))
    print(status,reason)
    if status not in ("submitted","awaiting_approval"):raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel", choices=["call", "sms", "fast2sms"])
    parser.add_argument("--emulator", help="Use the saved TARAQ contact from this debug emulator")
    parser.add_argument("--send", action="store_true", help="Make one real provider request")
    parser.add_argument("--check-auth", action="store_true", help="Check Sarvam access without dialing")
    args = parser.parse_args()
    if args.channel=="sms" and args.send: parser.error("Use fast2sms with approval for live SMS")
    if args.channel=="fast2sms":
        if args.check_auth: parser.error("No online authentication check for Fast2SMS")
        try:
            return check_fast(args)
        except ValueError as exc:
            parser.exit(2, f"Configuration error: {exc}\n")
    if args.check_auth and (args.channel != "call" or args.send):
        parser.error("--check-auth requires call and cannot be combined with --send")

    if args.check_auth:
        try:
            org, workspace, agent = (
                quote(setting(name), safe="")
                for name in ("SARVAM_ORG_ID", "SARVAM_WORKSPACE_ID", "SARVAM_AGENT_ID")
            )
            key = setting("SARVAM_API_KEY")
            now = datetime.now(timezone.utc).replace(microsecond=0)
            with httpx.Client(timeout=15, trust_env=False) as client:
                response = client.get(
                    f"https://apps.sarvam.ai/api/analytics/v1/{org}/{workspace}/{agent}/interactions",
                    headers={"X-API-Key": key},
                    params={"limit": 1, "start_datetime": (now-timedelta(hours=1)).isoformat(),
                            "end_datetime": now.isoformat()},
                )
        except ValueError as exc:
            parser.exit(2, f"Configuration error: {exc}\n")
        except httpx.RequestError:
            parser.exit(1, "Could not reach Sarvam for the access check.\n")
        if not response.is_success:
            parser.exit(1, f"Sarvam access check returned HTTP {response.status_code}. No call requested.\n")
        print("Sarvam accepted the key for this agent's analytics. No call requested.")
        return
    try:
        recipient = phone(setting("TARAQ_CALL_TEST_TO" if args.channel == "call" else "TARAQ_SMS_TEST_TO"))
        if args.emulator and saved_contact(args.emulator) != recipient:
            raise ValueError("The saved contact must match the configured test recipient.")
        url, options, id_key = request_for(args.channel, recipient)
    except ValueError as exc:
        parser.exit(2, f"Configuration error: {exc}\n")

    if not args.send:
        print("Configuration checked locally. Use --send for one live test to the configured recipient.")
        return

    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            response = client.post(url, **options)
    except httpx.RequestError:
        parser.exit(1, "Provider result unknown. Check its console before running another test.\n")
    if not response.is_success:
        parser.exit(1, f"Provider returned HTTP {response.status_code}. Check its console for details.\n")
    try:
        accepted = isinstance(response.json().get(id_key), str) and bool(response.json()[id_key])
    except (ValueError, AttributeError):
        accepted = False
    if not accepted:
        parser.exit(1, "Provider returned no request ID. Check its console before retrying.\n")
    print("Provider accepted the request. Check the console or recipient device for the outcome.")


if __name__ == "__main__":
    main()
