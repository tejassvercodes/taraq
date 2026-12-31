"""A small command-line console for the coordinator. It is never copied into the car app."""

import argparse
import json
import uuid
from pathlib import Path
from typing import Any

import httpx

TOKENS = Path(__file__).resolve().parents[1] / ".local/tokens.json"


def show(case: dict[str, Any]) -> None:
    call = case["call"] or {}
    print(
        case["incident_id"],
        case["activation_state"],
        case["owner"] or "unowned",
        case["assignment"],
        "call:",
        call.get("status", "none"),
        call.get("desk_id") or "no-desk",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["list", "accept", "check", "close", "select-desk"], default="list", nargs="?"
    )
    parser.add_argument("incident", nargs="?")
    parser.add_argument("--desk-id")
    parser.add_argument("--reason", default="Local vehicle exercise")
    parser.add_argument("--name", help="who is responsible, needed to accept")
    args = parser.parse_args()
    key = json.loads(TOKENS.read_text(encoding="utf8"))["coordinator"]
    headers = {"Authorization": "Bearer " + key}
    with httpx.Client(base_url="http://127.0.0.1:8040", trust_env=False, headers=headers) as client:
        cases = client.get("/incidents").raise_for_status().json()
        if args.action == "list":
            for case in cases:
                show(case)
            if not cases:
                print("No active training cases")
            return
        if args.incident not in [case["incident_id"] for case in cases]:
            parser.error("Provide an exact active training incident ID from list")
        body = {"event_id": uuid.uuid4().hex, "reason": args.reason}
        if args.action == "select-desk":
            if not args.desk_id:
                parser.error("Provide --desk-id for the eligible fictional desk")
            route, body["desk_id"] = "desk", args.desk_id
        else:
            route, body["action"] = "follow-up", args.action
            if args.action == "accept":
                if not args.name:
                    parser.error("Provide --name, the person responsible for this incident")
                body["name"] = args.name
        response = client.post(f"/incidents/{args.incident}/{route}", json=body)
        if not response.is_success:
            parser.error(response.text)
        show(response.json())


if __name__ == "__main__":
    main()
