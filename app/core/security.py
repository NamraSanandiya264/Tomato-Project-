"""JWT encoding/decoding, RBAC dependencies, and HMAC webhook signature verification."""

import hashlib
import hmac
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import Enum

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.core.errors import ForbiddenError, UnauthorizedError


class UserRole(str, Enum):
    """Supported actor roles in Tomato Live."""

    CUSTOMER = "customer"
    RESTAURANT = "restaurant"
    RIDER = "rider"
    ADMIN = "admin"


class TokenPayload(BaseModel):
    """Validated JWT claims for an authenticated actor."""

    sub: str
    role: UserRole


_bearer_scheme = HTTPBearer(auto_error=False)


def create_access_token(
    sub: str,
    role: UserRole | str,
    expires_delta: timedelta | None = None,
    settings: Settings | None = None,
) -> str:
    """Create a signed JWT token for an actor with `sub` and `role` claims."""
    cfg = settings or get_settings()
    resolved_role = UserRole(role)
    now = datetime.now(UTC)
    exp = now + (expires_delta or timedelta(minutes=cfg.JWT_EXPIRY_MINUTES))

    payload = {
        "sub": sub,
        "role": resolved_role.value,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, cfg.JWT_SECRET, algorithm=cfg.JWT_ALGORITHM)


def decode_access_token(token: str, settings: Settings | None = None) -> TokenPayload:
    """Decode and validate a JWT access token, raising UnauthorizedError on failure."""
    cfg = settings or get_settings()
    try:
        raw_payload = jwt.decode(
            token,
            cfg.JWT_SECRET,
            algorithms=[cfg.JWT_ALGORITHM],
            options={"require": ["sub", "role", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Token has expired.", code="TOKEN_EXPIRED") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Invalid authentication token.", code="INVALID_TOKEN") from exc

    sub = raw_payload.get("sub")
    role_raw = raw_payload.get("role")
    if not isinstance(sub, str) or not sub.strip():
        raise UnauthorizedError("Token subject claim is invalid.", code="INVALID_TOKEN")

    try:
        role = UserRole(role_raw)
    except ValueError as exc:
        raise UnauthorizedError("Token role claim is invalid.", code="INVALID_TOKEN") from exc

    return TokenPayload(sub=sub, role=role)


async def get_current_actor(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> TokenPayload:
    """FastAPI dependency extracting and validating the bearer JWT actor."""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials
    ):
        raise UnauthorizedError(
            "Missing or invalid Authorization header.",
            code="MISSING_TOKEN",
        )
    return decode_access_token(credentials.credentials, settings=settings)


def require_roles(*allowed_roles: UserRole | str) -> Callable[..., TokenPayload]:
    """Build a FastAPI dependency restricting access to one of `allowed_roles`."""
    allowed = {UserRole(role) for role in allowed_roles}

    async def _enforce_role(
        actor: TokenPayload = Depends(get_current_actor),
    ) -> TokenPayload:
        if actor.role not in allowed:
            raise ForbiddenError(
                f"Role '{actor.role.value}' is not permitted for this action.",
                code="FORBIDDEN",
                details={
                    "role": actor.role.value,
                    "allowed_roles": sorted(r.value for r in allowed),
                },
            )
        return actor

    return _enforce_role


def _parse_signature_header(signature_header: str) -> tuple[str, int, str]:
    """Parse `X-Signature: t=<unix_seconds>,v1=<hex>` into `(t_str, timestamp, v1)`."""
    parts: dict[str, str] = {}
    for item in signature_header.split(","):
        segment = item.strip()
        if not segment or "=" not in segment:
            raise UnauthorizedError(
                "Malformed X-Signature header.",
                code="INVALID_WEBHOOK_SIGNATURE",
            )
        key, value = segment.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or not value or key in parts:
            raise UnauthorizedError(
                "Malformed X-Signature header.",
                code="INVALID_WEBHOOK_SIGNATURE",
            )
        parts[key] = value

    t_str = parts.get("t")
    v1 = parts.get("v1")
    if not t_str or not v1:
        raise UnauthorizedError(
            "Missing timestamp or signature in X-Signature header.",
            code="INVALID_WEBHOOK_SIGNATURE",
        )

    try:
        timestamp = int(t_str)
    except ValueError as exc:
        raise UnauthorizedError(
            "Invalid timestamp in X-Signature header.",
            code="INVALID_WEBHOOK_SIGNATURE",
        ) from exc

    return t_str, timestamp, v1


def verify_webhook_signature(
    raw_body: bytes,
    signature_header: str | None,
    secret: str | None = None,
    tolerance_seconds: int | None = None,
) -> int:
    """Verify HMAC-SHA256 webhook signature (`<t>.<raw_body>`) in constant time."""
    if not signature_header or not signature_header.strip():
        raise UnauthorizedError(
            "Missing X-Signature header.",
            code="INVALID_WEBHOOK_SIGNATURE",
        )

    cfg = get_settings()
    resolved_secret = secret if secret is not None else cfg.WEBHOOK_SECRET
    resolved_tolerance = (
        tolerance_seconds
        if tolerance_seconds is not None
        else cfg.WEBHOOK_TOLERANCE_SECONDS
    )

    t_str, timestamp, provided_sig = _parse_signature_header(signature_header)

    if resolved_tolerance is not None:
        now = int(time.time())
        if abs(now - timestamp) > resolved_tolerance:
            raise UnauthorizedError(
                "Webhook signature timestamp is outside the allowed tolerance.",
                code="INVALID_WEBHOOK_SIGNATURE",
            )

    signed_payload = f"{t_str}.".encode("utf-8") + raw_body
    expected_sig = hmac.new(
        resolved_secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(provided_sig.lower(), expected_sig):
        raise UnauthorizedError(
            "Invalid webhook signature.",
            code="INVALID_WEBHOOK_SIGNATURE",
        )

    return timestamp
