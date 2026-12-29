"""JWT encoding/decoding, RBAC dependencies, and HMAC webhook signature verification."""

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.core.errors import ForbiddenError, UnauthorizedError


class UserRole(str, Enum):
    """Supported actor roles in Tomato Live."""

    CUSTOMER = "customer"
    RESTAURANT = "restaurant"
    RIDER = "rider"
    ADMIN = "admin"


_bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    """Hash a plaintext password using stdlib scrypt with a random 16-byte salt."""
    salt = secrets.token_hex(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=16384,
        r=8,
        p=1,
    ).hex()
    return f"scrypt${salt}${derived}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Verify a plaintext password against a stored `scrypt$<salt>$<hex>` hash."""
    if not stored_hash or not password:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    _, salt, expected_hex = parts
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=16384,
        r=8,
        p=1,
    ).hex()
    return hmac.compare_digest(derived, expected_hex)


def create_access_token(
    user_id: str,
    role: UserRole | str,
    expires_delta: timedelta | None = None,
    settings: Settings | None = None,
) -> str:
    """Create a signed HS256 JWT token with `sub`, `role`, and `exp` claims."""
    cfg = settings or get_settings()
    resolved_role = UserRole(role)
    now = datetime.now(UTC)
    exp = now + (expires_delta or timedelta(minutes=cfg.JWT_EXPIRY_MINUTES))

    payload = {
        "sub": user_id,
        "role": resolved_role.value,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, cfg.JWT_SECRET, algorithm=cfg.JWT_ALGORITHM)


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    """Decode and validate a JWT access token, raising 401 UNAUTHORIZED on failure."""
    if not token or not isinstance(token, str):
        raise UnauthorizedError("Missing authentication token.", code="UNAUTHORIZED")

    cfg = settings or get_settings()
    try:
        raw_payload = jwt.decode(
            token,
            cfg.JWT_SECRET,
            algorithms=[cfg.JWT_ALGORITHM],
            options={"require": ["sub", "role", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Token has expired.", code="UNAUTHORIZED") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Invalid authentication token.", code="UNAUTHORIZED") from exc

    sub = raw_payload.get("sub")
    role_raw = raw_payload.get("role")
    if not isinstance(sub, str) or not sub.strip():
        raise UnauthorizedError("Token subject claim is invalid.", code="UNAUTHORIZED")

    try:
        role = UserRole(role_raw)
    except ValueError as exc:
        raise UnauthorizedError("Token role claim is invalid.", code="UNAUTHORIZED") from exc

    raw_payload["role"] = role.value
    return raw_payload


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """FastAPI dependency extracting Bearer JWT and returning `{'id': sub, 'role': role}`."""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials
    ):
        raise UnauthorizedError(
            "Missing or invalid Authorization header.",
            code="UNAUTHORIZED",
        )
    payload = decode_access_token(credentials.credentials, settings=settings)
    return {"id": payload["sub"], "role": payload["role"]}


def require_role(*allowed_roles: UserRole | str) -> Callable[..., dict[str, str]]:
    """Build a FastAPI dependency restricting access to one of `allowed_roles`."""
    allowed = {UserRole(role).value for role in allowed_roles}

    async def _enforce_role(
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, str]:
        if user["role"] not in allowed:
            raise ForbiddenError(
                f"Role '{user['role']}' is not permitted for this action.",
                code="FORBIDDEN",
                details={
                    "role": user["role"],
                    "allowed_roles": sorted(allowed),
                },
            )
        return user

    return _enforce_role


def _parse_signature_header(signature_header: str) -> tuple[str, int, str] | None:
    """Parse `X-Signature: t=<unix_seconds>,v1=<hex>` into `(t_str, timestamp, v1)`."""
    parts: dict[str, str] = {}
    for item in signature_header.split(","):
        segment = item.strip()
        if not segment or "=" not in segment:
            return None
        key, value = segment.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or not value or key in parts:
            return None
        parts[key] = value

    t_str = parts.get("t")
    v1 = parts.get("v1")
    if not t_str or not v1:
        return None

    try:
        timestamp = int(t_str)
    except ValueError:
        return None

    return t_str, timestamp, v1


def verify_webhook_signature(
    raw_body: bytes,
    sig_header: str | None,
    secret: str | None = None,
    tolerance_seconds: int | None = None,
) -> bool:
    """Verify `X-Signature` HMAC-SHA256 (`<t>.<raw_body>`) and 300s replay window."""
    if not sig_header or not sig_header.strip():
        return False

    parsed = _parse_signature_header(sig_header)
    if parsed is None:
        return False

    t_str, timestamp, provided_sig = parsed

    cfg = get_settings()
    resolved_secret = secret if secret is not None else cfg.WEBHOOK_SECRET
    resolved_tolerance = (
        tolerance_seconds
        if tolerance_seconds is not None
        else cfg.WEBHOOK_TOLERANCE_SECONDS
    )

    if resolved_tolerance is not None:
        now = int(time.time())
        if abs(now - timestamp) > resolved_tolerance:
            return False

    signed_payload = f"{t_str}.".encode("utf-8") + raw_body
    expected_sig = hmac.new(
        resolved_secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(provided_sig.lower(), expected_sig)
