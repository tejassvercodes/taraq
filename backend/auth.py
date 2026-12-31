"""Turns a token into a role, and a role into permission."""

import secrets
from typing import Annotated, Any

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .pairing import Pairing

STAFF = ("coordinator", "supervisor", "dispatcher", "intake", "hospital")
LEADS = ("coordinator", "supervisor")
Token = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


class Identity:
    def __init__(self, keys: dict[str, str], pairing: Pairing) -> None:
        self.keys, self.pairing = keys, pairing

    def identify(self, token: str) -> str:
        role = self.pairing.identify(token)
        if role:
            return role
        for name, key in self.keys.items():
            if secrets.compare_digest(token.encode(), key.encode()):
                return name
        raise HTTPException(401, "Local role token required")

    def allow(self, *roles: str, permanent: bool = False) -> Any:
        """A FastAPI dependency that returns the caller's role, or refuses the request."""

        def check(token: Token) -> str:
            given = token.credentials if token else ""
            role = self.identify(given)
            if role not in roles or (permanent and self.pairing.identify(given)):
                raise HTTPException(403, "Role cannot perform this action")
            return role

        return Depends(check)
