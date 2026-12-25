"""Lightweight Redis fixed-window rate limiting ASGI middleware."""

import logging
import re
import time
from typing import Any

from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import get_settings
from app.core.database import get_redis_client

logger = logging.getLogger(__name__)

EXCLUDED_PATHS = {"/docs", "/redoc", "/openapi.json", "/health", "/api/eval/actors"}

EXEMPT_ROUTE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("POST", re.compile(r"^/api/riders/[^/]+/location$")),
    ("GET", re.compile(r"^/api/riders/[^/]+/offers$")),
    ("POST", re.compile(r"^/api/riders/[^/]+/offers/[^/]+/accept$")),
)


def _is_exempt_request(method: str, path: str) -> bool:
    if path in EXCLUDED_PATHS:
        return True
    for allowed_method, pattern in EXEMPT_ROUTE_PATTERNS:
        if method == allowed_method and pattern.match(path):
            return True
    return False


def _extract_client_ip(scope: Scope) -> str:
    headers = dict(scope.get("headers") or [])
    forwarded = headers.get(b"x-forwarded-for")
    if forwarded:
        first_hop = forwarded.decode("latin-1").split(",", 1)[0].strip()
        if first_hop:
            return first_hop
    client = scope.get("client")
    if client and client[0]:
        return str(client[0])
    return "unknown"


class RateLimitMiddleware:
    """Pure ASGI fixed-window Redis rate limiter (`INCR` + `EXPIRE 60`).

    Uses pure ASGI instead of BaseHTTPMiddleware so SSE StreamingResponse
    endpoints are never buffered.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    def _resolve_limit(self, scope: Scope) -> int:
        fastapi_app = scope.get("app")
        overrides = getattr(fastapi_app, "dependency_overrides", None)
        if isinstance(overrides, dict) and get_settings in overrides:
            return overrides[get_settings]().RATE_LIMIT_PER_MIN
        return get_settings().RATE_LIMIT_PER_MIN

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "").upper()
        path = scope.get("path", "")
        if _is_exempt_request(method, path):
            await self.app(scope, receive, send)
            return

        limit = self._resolve_limit(scope)
        if limit <= 0:
            await self.app(scope, receive, send)
            return

        client_ip = _extract_client_ip(scope)
        window = int(time.time() // 60)
        key = f"rate_limit:{client_ip}:{window}"

        try:
            redis = get_redis_client()
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 60)
        except Exception as exc:
            logger.warning("Rate limiter skipped due to Redis error: %s", exc)
            await self.app(scope, receive, send)
            return

        if count > limit:
            response = JSONResponse(
                status_code=429,
                headers={"Retry-After": "60"},
                content={
                    "error": {
                        "code": "RATE_LIMITED",
                        "message": "Rate limit exceeded. Please try again shortly.",
                        "details": {
                            "limit_per_minute": limit,
                            "retry_after_seconds": 60,
                        },
                    }
                },
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)
