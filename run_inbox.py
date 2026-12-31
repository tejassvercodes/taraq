"""Start a short-lived phone viewer without exposing the operator API."""

import argparse
from pathlib import Path
from secrets import token_urlsafe

import uvicorn
from dotenv import load_dotenv

from backend.communications import contact_digest, phone, setting
from backend.contact_inbox import create_inbox


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="Use the laptop's private LAN IP to open on a phone")
    parser.add_argument("--port", type=int, default=8041)
    args = parser.parse_args()
    load_dotenv(Path(__file__).with_name(".env"), override=True, interpolate=False)
    recipient = phone(setting("TARAQ_CALL_TEST_TO"))
    key = token_urlsafe(24)
    print(f"Open http://{args.host}:{args.port}/ on the test phone.", flush=True)
    print(f"Inbox key (expires after 45 minutes): {key}", flush=True)
    uvicorn.run(create_inbox(key, contact_digest(recipient)), host=args.host, port=args.port, access_log=False)
