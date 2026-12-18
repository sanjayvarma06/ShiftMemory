"""Small, explicit authentication boundary for the demo and production service."""
from __future__ import annotations

import hmac
import os
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    name: str
    role: str


def environment() -> str:
    return os.getenv("SHIFTMEMORY_ENV", "development").lower()


def production() -> bool:
    return environment() == "production"


def demo_mode() -> bool:
    # Local development is a contained demo by default; production must opt in.
    return os.getenv("SHIFTMEMORY_DEMO_MODE", "true" if not production() else "false").lower() == "true"


def _token(role: str) -> str | None:
    return os.getenv(f"SHIFTMEMORY_{role.upper()}_TOKEN")


def security_ready() -> bool:
    """Production must never silently expose operational data."""
    return bool(_token("staff") and _token("admin"))


def require_security_configuration() -> None:
    if production() and not security_ready():
        raise RuntimeError("Production requires SHIFTMEMORY_STAFF_TOKEN and SHIFTMEMORY_ADMIN_TOKEN.")


def current_principal(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    # Local development is deliberately explicit in docs; production always requires credentials.
    if not production() and not _token("staff") and not _token("admin"):
        return Principal("Local development", "admin")
    supplied = credentials.credentials if credentials else ""
    if (staff := _token("staff")) and hmac.compare_digest(supplied, staff):
        return Principal("Staff", "staff")
    if (admin := _token("admin")) and hmac.compare_digest(supplied, admin):
        return Principal("Administrator", "admin")
    raise HTTPException(401, "Authentication is required.", headers={"WWW-Authenticate": "Bearer"})


def require_admin(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.role != "admin":
        raise HTTPException(403, "Administrator permission is required.")
    return principal
