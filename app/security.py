"""Small, explicit authentication boundary for the demo and production service."""
from __future__ import annotations

import hmac
import os
import re
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)
ENVIRONMENTS = {"development", "protected_demo", "production"}
MIN_TOKEN_LENGTH = 32
# Render's generated secret values are standard base64.  Permit that safe
# encoding as well as URL-safe tokens, while keeping any padding at the end.
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_+/-]{32,256}={0,2}$")
REPEATED_BLOCK = re.compile(r"^(.{1,16})\1+$")
COMMON_WEAK_FRAGMENTS = (
    "password", "changeme", "letmein", "secret", "qwerty", "admin",
    "staff", "token", "test", "demo", "example", "123456",
)
PREDICTABLE_SEQUENCES = (
    "abcdefghijklmnopqrstuvwxyz", "0123456789", "qwertyuiopasdfghjklzxcvbnm",
)


@dataclass(frozen=True)
class Principal:
    name: str
    role: str


def environment() -> str:
    value = os.getenv("SHIFTMEMORY_ENV", "development").lower()
    if value not in ENVIRONMENTS:
        raise RuntimeError("SHIFTMEMORY_ENV must be development, protected_demo, or production.")
    return value


def production() -> bool:
    return environment() == "production"


def demo_mode() -> bool:
    return environment() == "protected_demo" and os.getenv("SHIFTMEMORY_DEMO_MODE", "false").lower() == "true"


def _token(role: str) -> str | None:
    return os.getenv(f"SHIFTMEMORY_{role.upper()}_TOKEN")


def strong_token(value: str | None) -> bool:
    """Reject known weak token shapes; deployments must still use a CSPRNG.

    Validation cannot prove secret entropy, but it prevents the predictable values
    that previously passed a length-only production check.
    """
    if not value or len(value) < MIN_TOKEN_LENGTH or not TOKEN_PATTERN.fullmatch(value):
        return False
    folded = value.casefold()
    if len(set(value)) < 12 or REPEATED_BLOCK.fullmatch(value):
        return False
    if any(fragment in folded for fragment in COMMON_WEAK_FRAGMENTS):
        return False
    return not any(sequence[index:index + 8] in folded
                   for sequence in PREDICTABLE_SEQUENCES
                   for index in range(len(sequence) - 7))


def security_ready() -> bool:
    """Production must never silently expose operational data."""
    staff, admin = _token("staff"), _token("admin")
    return bool(strong_token(staff) and strong_token(admin)
                and not hmac.compare_digest(staff, admin))


def require_security_configuration() -> None:
    mode = environment()
    configured = bool(_token("staff") or _token("admin"))
    if (mode in {"protected_demo", "production"} or configured) and not security_ready():
        raise RuntimeError(
            "Protected demo and production require distinct SHIFTMEMORY_STAFF_TOKEN and "
            "SHIFTMEMORY_ADMIN_TOKEN values generated with a CSPRNG, at least 32 characters long, "
            "and not matching known weak patterns."
        )


def current_principal(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    # An unconfigured local server may be used for read/write development, but never as admin.
    if environment() == "development" and not _token("staff") and not _token("admin"):
        return Principal("Local development", "staff")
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
