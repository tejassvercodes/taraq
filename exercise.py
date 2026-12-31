"""Drive a synthetic incident through the local server. No provider connections."""
import argparse
import asyncio
from datetime import datetime, timezone
import json
from uuid import uuid4

import httpx
from websockets.asyncio.client import connect

from backend.config import ROOT


async def exercise(mode):
    tokens = json.loads((ROOT / "tokens.json").read_text(encoding="utf8"))
    iid = "DRILL-" + uuid4().hex[:10]
    path = "/incidents/" + iid
    payload = dict(mode="training", incident_id=iid, event_id="trigger", source_id="AAOS-SIM-01",
                   trigger_id=iid, trigger="simulated_impact",
                   occurred_at=datetime.now(timezone.utc).isoformat(),
                   location=dict(status="landmark_only", landmark="Manguli", road="NH-16",
                                 source="scenario"))
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8040", trust_env=False) as client:
        def headers(role):
            return {"Authorization": "Bearer " + tokens[role]}

        async def post(route, data, role="vehicle"):
            response = await client.post(route, headers=headers(role), json=data)
            return response.raise_for_status().json()

        receipt = await post("/incidents", payload)
        print("TRAINING ONLY", iid, "deadline", receipt["deadline_at"], flush=True)
        async with connect("ws://127.0.0.1:8040" + path + "/updates", proxy=None) as ws:
            await ws.send(tokens["vehicle"])
            first = json.loads(await asyncio.wait_for(ws.recv(), 5))
            print("Initial state:", first["activation_state"], flush=True)
            if mode != "timeout":
                decision = "help_now" if mode == "help" else "cancel_confirmed"
                await post(path + "/decision", dict(event_id="driver", decision=decision,
                                                   activation_revision=1, channel="touch"))
            final = json.loads(await asyncio.wait_for(ws.recv(), 45))
            expected = "cancelled" if mode == "cancel" else "active"
            assert final["activation_state"] == expected, final
            print("WebSocket:", expected, final["call"], flush=True)
            if expected == "active":
                assert final["call"]["adapter"] == "simulated"
                await post(path + "/follow-up", dict(event_id="owner", action="accept"), "coordinator")
                await post(path + "/follow-up", dict(event_id="done", action="close",
                                                      reason="Local exercise complete"), "coordinator")
        history = await client.get(path + "/events", headers=headers("supervisor"))
        print("History:", " -> ".join(e["kind"] for e in history.raise_for_status().json()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("help", "cancel", "timeout"))
    asyncio.run(exercise(parser.parse_args().mode))
