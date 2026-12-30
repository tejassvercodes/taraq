import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / ".local"
ROLES = ("vehicle", "coordinator", "dispatcher", "hospital", "intake", "voice", "supervisor", "simulator", "gateway")


def credentials():
    ROOT.mkdir(exist_ok=True)
    file = ROOT / "tokens.json"
    if not file.exists():
        with file.open("x", encoding="utf8") as out:
            json.dump({role: secrets.token_urlsafe(32) for role in ROLES}, out, indent=2)
    keys = json.loads(file.read_text(encoding="utf8"))
    if set(keys) == set(ROLES[:-2]):
        keys.update({r: secrets.token_urlsafe(32) for r in ROLES[-2:]})
        file.write_text(json.dumps(keys, indent=2))
    if set(keys) != set(ROLES) or len(set(keys.values())) != len(ROLES) or not all(keys.values()):
        raise ValueError("Invalid local test identities")
    return keys


def voice_status():
    names = ("SARVAM_API_KEY", "SARVAM_ORG_ID", "SARVAM_WORKSPACE_ID",
             "SARVAM_AGENT_ID", "SARVAM_CONNECTION_ID")
    return {"adapter": "simulated", "live_calls": False,
            "credentials_verified": False,
            "missing_environment": [key for key in names if not os.getenv(key)]}
