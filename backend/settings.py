"""Reads and checks the live settings. With no settings, every call and text is simulated."""

import os
import re
from collections.abc import Callable, Mapping

from .communications import CallRequest, contact_digest, phone, sarvam_request
from .config import contact_key

PROVIDERS = ("simulated", "fast2sms")
FOR_CALLS = (
    "SARVAM_ORG_ID", "SARVAM_WORKSPACE_ID", "SARVAM_API_KEY", "SARVAM_AGENT_VERSION", "SARVAM_AGENT_ID",
    "SARVAM_CONNECTION_ID", "SARVAM_FROM_NUMBER", "DISPATCHER_NUMBER", "APPROVED_RECIPIENTS",
    "DRILL_AGENT_CONFIRMED",
)  # fmt: skip
FOR_FAST2SMS = ("FAST2SMS_API_KEY", "SMS_APPROVED_RECIPIENTS")
# Name in .env, name in the code, default, highest value allowed.
LIMITS = (
    ("CALL_PER_CASE", "CALL_PER_CASE", 1, 1),
    ("CALL_TOTAL", "CALL_TOTAL", 3, 8),
    ("SMS_MAX_PER_INCIDENT", "SMS_PER_CASE", 3, 3),
    ("SMS_MAX_TOTAL", "SMS_TOTAL", 10, 15),
)


def mobile(value: str) -> str:
    if not re.fullmatch(r"\+91[6-9][0-9]{9}", value):
        raise ValueError("Invalid SMS_APPROVED_RECIPIENTS")
    return value


def _is_on(env: Mapping[str, str], name: str) -> bool:
    value = env.get(name, "").lower()
    if value not in ("", "false", "true", "1", "0"):
        raise ValueError(name)
    return value in ("1", "true")


def _numbers(listed: str, check: Callable[[str], str]) -> list[str]:
    return [check(item.strip()) for item in listed.split(",")]


def _digests(numbers: list[str], key: bytes) -> dict[str, str]:
    return {contact_digest(number, key): number for number in numbers}


def _limit(env: Mapping[str, str], name: str, default: int, highest: int) -> int:
    value = env.get(name) or str(default)
    if not re.fullmatch(r"[0-9]{1,3}", value) or int(value) > highest:
        raise ValueError("Invalid " + name)
    return int(value)


class Settings:
    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        source = os.environ if env is None else env
        env = {name: value.strip().strip("\"'").strip() for name, value in source.items()}
        self.calls, self.sms = _is_on(env, "LIVE_CALLS"), _is_on(env, "LIVE_SMS")
        self.provider = (env.get("SMS_PROVIDER") or "simulated").lower()
        if self.provider not in PROVIDERS:
            raise ValueError("Invalid SMS_PROVIDER")
        if self.sms and self.provider != "fast2sms":
            raise ValueError("LIVE_SMS requires SMS_PROVIDER=fast2sms and SMS_APPROVED_RECIPIENTS")
        needed = [*(FOR_CALLS if self.calls else ()), *(FOR_FAST2SMS if self.provider == "fast2sms" else ())]
        missing = [name for name in needed if not env.get(name)]
        if missing:
            raise ValueError("Missing " + ", ".join(missing))
        self.limits = {name: _limit(env, key, default, top) for key, name, default, top in LIMITS}
        self.fast_key = env.get("FAST2SMS_API_KEY", "")
        self.sms_numbers: dict[str, str] = {}
        if self.provider == "fast2sms":
            if not re.fullmatch(r"[!-~]+", self.fast_key):
                raise ValueError("Invalid FAST2SMS_API_KEY")
            self.sms_numbers = _digests(_numbers(env["SMS_APPROVED_RECIPIENTS"], mobile), contact_key())
        self.request: CallRequest | None = self._line(env) if self.calls else None

    @staticmethod
    def _line(env: Mapping[str, str]) -> CallRequest:
        """The one approved dispatcher number that calls may go to."""
        target = env["DISPATCHER_NUMBER"]
        approved = _numbers(env["APPROVED_RECIPIENTS"].strip(" ,"), phone)
        if target not in approved or not _is_on(env, "DRILL_AGENT_CONFIRMED"):
            raise ValueError("Check DISPATCHER_NUMBER approval and DRILL_AGENT_CONFIRMED")
        try:
            return sarvam_request(env, target)
        except ValueError:
            raise ValueError("Check SARVAM_AGENT_VERSION and SARVAM_FROM_NUMBER") from None
