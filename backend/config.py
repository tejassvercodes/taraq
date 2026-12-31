"""Where private local files live, and one access token per role."""

import json
import secrets
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / ".local"
ROLES = ("vehicle", "coordinator", "dispatcher", "hospital", "intake", "voice", "supervisor", "simulator")


def contact_key() -> bytes:
    """Mixed into every contact digest. Without it, a digest could be reversed by trying all numbers."""
    ROOT.mkdir(exist_ok=True)
    file = ROOT / "contact.key"
    with suppress(FileExistsError), file.open("x", encoding="ascii") as new:
        new.write(secrets.token_hex(32))
    key = bytes.fromhex(file.read_text(encoding="ascii"))
    if len(key) != 32:
        raise ValueError("Invalid contact key")
    return key


def credentials() -> dict[str, str]:
    """Load the tokens, or make them on the first run. Tokens of roles that no longer exist are ignored."""
    ROOT.mkdir(exist_ok=True)
    file = ROOT / "tokens.json"
    saved = json.loads(file.read_text(encoding="utf8")) if file.exists() else {}
    if "simulator" not in saved:
        for role in ROLES:
            saved.setdefault(role, secrets.token_urlsafe(32))
        file.write_text(json.dumps(saved, indent=2), encoding="utf8")
    keys = {role: saved.get(role) for role in ROLES}
    if not all(isinstance(key, str) and key for key in keys.values()) or len(set(keys.values())) != len(
        ROLES
    ):
        raise ValueError("Invalid local test identities")
    return {role: str(key) for role, key in keys.items()}
