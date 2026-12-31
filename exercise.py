"""Runs one made-up incident through the local server, without any provider."""

import argparse
import asyncio
import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import httpx
from websockets.asyncio.client import connect

from backend.config import credentials

SERVER = "127.0.0.1:8040"


def expect(ok: bool, message: str) -> None:
    if not ok:
        raise SystemExit("FAILED " + message)


class Exercise:
    def __init__(self, client: httpx.AsyncClient, keys: dict[str, str]) -> None:
        self.client, self.keys = client, keys
        self.incident = "DRILL-" + uuid4().hex[:10]
        self.path = "/incidents/" + self.incident

    def headers(self, role: str) -> dict[str, str]:
        return {"Authorization": "Bearer " + self.keys[role]}

    async def post(self, role: str, route: str = "", **body: Any) -> dict[str, Any]:
        url = self.path + "/" + route if route else "/incidents"
        response = await self.client.post(url, headers=self.headers(role), json=body)
        result: dict[str, Any] = response.raise_for_status().json()
        return result

    async def start(self) -> None:
        receipt = await self.post(
            "vehicle",
            mode="training",
            incident_id=self.incident,
            event_id="trigger",
            source_id="AAOS-SIM-01",
            trigger_id=self.incident,
            trigger="simulated_impact",
            occurred_at=datetime.now(timezone.utc).isoformat(),
            location=dict(status="landmark_only", landmark="Manguli", road="NH-16", source="scenario"),
        )
        print("TRAINING ONLY", self.incident, "deadline", receipt["deadline_at"], flush=True)

    async def decide(self, choice: str) -> dict[str, Any]:
        """Follow the live updates while the driver answers, or does not."""
        async with connect(f"ws://{SERVER}{self.path}/updates", proxy=None) as updates:
            await updates.send(self.keys["vehicle"])
            first = json.loads(await asyncio.wait_for(updates.recv(), 5))
            print("Initial state:", first["activation_state"], flush=True)
            if choice != "timeout":
                decision = "help_now" if choice == "help" else "cancel_confirmed"
                body = dict(event_id="driver", decision=decision, activation_revision=1, channel="touch")
                await self.post("vehicle", "decision", **body)
            final: dict[str, Any] = json.loads(await asyncio.wait_for(updates.recv(), 45))
            return final

    async def close(self) -> None:
        await self.post("coordinator", "follow-up", event_id="owner", action="accept", name="Asha")
        done = dict(event_id="done", action="close", reason="Local exercise complete")
        await self.post("coordinator", "follow-up", **done)

    async def history(self) -> str:
        response = await self.client.get(self.path + "/events", headers=self.headers("supervisor"))
        return " -> ".join(event["kind"] for event in response.raise_for_status().json())


async def refuse_live(client: httpx.AsyncClient) -> None:
    """A made-up incident must never reach a real phone."""
    health = (await client.get("/health")).raise_for_status().json()
    safe = health["live_calls"] is False and health["live_sms"] is False
    expect(safe, "This server can place real calls or texts. Nothing was sent.")


async def exercise(choice: str) -> None:
    async with httpx.AsyncClient(base_url="http://" + SERVER, trust_env=False) as client:
        await refuse_live(client)
        drill = Exercise(client, credentials())
        await drill.start()
        final = await drill.decide(choice)
        expected = "cancelled" if choice == "cancel" else "active"
        expect(final["activation_state"] == expected, f"expected {expected}, got {final['activation_state']}")
        print("Final state:", expected, flush=True)
        if expected == "active":
            expect(final["call"]["adapter"] == "simulated", "the call was not simulated")
            await drill.close()
        print("History:", await drill.history())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("choice", choices=("help", "cancel", "timeout"))
    asyncio.run(exercise(parser.parse_args().choice))
