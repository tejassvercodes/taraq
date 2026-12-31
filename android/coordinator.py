"""Local training console helper. Never copied into the APK."""
import argparse
import json
import uuid
from pathlib import Path

import httpx

parser = argparse.ArgumentParser(description="Manage local AAOS training cases")
parser.add_argument("action", choices=["list","accept","close","select-desk","desk-call","desk-status"], default="list", nargs="?")
parser.add_argument("incident", nargs="?")
parser.add_argument("--desk-id")
args = parser.parse_args()
token = json.loads((Path(__file__).resolve().parents[1] / ".local/tokens.json").read_text())["coordinator"]
with httpx.Client(base_url="http://127.0.0.1:8040", trust_env=False,
                  headers={"Authorization":"Bearer " + token}) as client:
    cases = client.get("/incidents").raise_for_status().json()
    if args.action == "list":
        for case in cases:
            call = case["call"]
            print(case["incident_id"], case["owner"] or "unowned", case["assignment"], call["status"],
                  call.get("desk_id") or "no-desk", call.get("exercise_call", {}).get("status", ""))
        if not cases:
            print("No active training cases")
    else:
        if args.action == "desk-status":
            if not args.incident:
                parser.error("Provide the exact incident ID")
            response = client.post("/incidents/" + args.incident + "/desk-exercise/reconcile", timeout=20)
            if not response.is_success:
                parser.error(response.text)
            result = response.json()
            print(args.incident, result["status"],
                  result["case"]["call"]["exercise_call"].get("provider_outcome", {}))
            raise SystemExit(0)
        selected = next((c for c in cases if c["incident_id"] == args.incident), None)
        if selected is None:
            parser.error("Provide an exact active training incident ID from list")
        if args.action == "select-desk":
            if not args.desk_id:
                parser.error("Provide --desk-id for the eligible fictional desk")
            response = client.post("/incidents/" + args.incident + "/desk",
                                   json={"event_id": uuid.uuid4().hex, "desk_id": args.desk_id,
                                         "reason": "Local dispatch exercise"})
        elif args.action == "desk-call":
            response = client.post("/incidents/" + args.incident + "/desk-exercise",
                                   json={"location_revision": selected["location"]["revision"]}, timeout=20)
        else:
            response = client.post("/incidents/" + args.incident + "/follow-up",
                json={"event_id":uuid.uuid4().hex,"action":args.action,"reason":"Local vehicle exercise"})
        if not response.is_success:
            parser.error(response.text)
        case = response.json()
        if args.action == "desk-call":
            print(args.incident, case["call"]["exercise_call"]["status"])
        elif args.action == "select-desk":
            print(args.incident, case["call"]["desk_id"], case["call"]["status"])
        else:
            print(args.incident, case["activation_state"], case["owner"])
