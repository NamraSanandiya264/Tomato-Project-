"""Realtime SSE tracking route: GET /api/orders/{order_id}/track."""

import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, get_redis, order_track_channel
from app.core.security import get_current_user
from app.models.tables import OrderStatus, Restaurant
from app.services import location_service, order_service

router = APIRouter()

KEEPALIVE_INTERVAL_SECONDS = 15.0
TERMINAL_STATUSES = {OrderStatus.DELIVERED.value, OrderStatus.CANCELLED.value}


def _format_ts(dt: datetime | None) -> str:
    resolved = dt or datetime.now(UTC)
    if resolved.tzinfo is None:
        resolved = resolved.replace(tzinfo=UTC)
    return resolved.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _format_sse(event_type: str, data: dict[str, Any]) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"


def _parse_pubsub_payload(
    raw_data: Any,
) -> tuple[str, dict[str, Any]] | None:
    if isinstance(raw_data, bytes):
        raw_data = raw_data.decode("utf-8", errors="replace")
    if isinstance(raw_data, str):
        try:
            decoded = json.loads(raw_data)
        except json.JSONDecodeError:
            return None
    elif isinstance(raw_data, dict):
        decoded = raw_data
    else:
        return None

    if not isinstance(decoded, dict):
        return None

    event_type = decoded.get("event")
    payload = decoded.get("data")
    if isinstance(event_type, str) and isinstance(payload, dict):
        return event_type, payload
    if "lat" in decoded and "lng" in decoded:
        return "location", decoded
    if "status" in decoded:
        return "status", decoded
    return None


@router.get(
    "/orders/{order_id}/track",
    summary="Stream live order status, rider coordinates, and ETA via SSE",
)
async def track_order_sse(
    order_id: str,
    request: Request,
    current_user: dict[str, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> StreamingResponse:
    """Subscribe to live SSE status and location updates for an order."""
    order = await order_service.get_order(
        db=db,
        order_id=order_id,
        current_user=current_user,
    )

    initial_data: dict[str, Any] = {
        "order_id": order.id,
        "status": order.status,
        "timestamp": _format_ts(order.updated_at or order.created_at),
    }

    if order.assigned_rider_id is not None and order.status not in TERMINAL_STATUSES:
        coords = await location_service.get_rider_coordinates(
            redis, order.assigned_rider_id
        )
        if coords is not None:
            restaurant = await db.get(Restaurant, order.restaurant_id)
            if restaurant is not None:
                initial_data["eta_minutes"] = (
                    location_service.compute_order_eta_minutes(
                        order,
                        restaurant,
                        coords[0],
                        coords[1],
                    )
                )

    is_terminal = order.status in TERMINAL_STATUSES
    channel = order_track_channel(order.id)

    async def event_stream() -> AsyncIterator[str]:
        yield _format_sse("status", initial_data)
        if is_terminal:
            return

        pubsub = redis.pubsub()
        await pubsub.subscribe(channel)
        last_keepalive = time.monotonic()

        try:
            while True:
                if await request.is_disconnected():
                    break

                message = await pubsub.get_message(
                    ignore_subscribe_messages=True,
                    timeout=1.0,
                )
                if message is not None and message.get("type") == "message":
                    parsed = _parse_pubsub_payload(message.get("data"))
                    if parsed is not None:
                        event_type, payload = parsed
                        yield _format_sse(event_type, payload)
                        last_keepalive = time.monotonic()
                        if (
                            event_type == "status"
                            and payload.get("status") in TERMINAL_STATUSES
                        ):
                            break
                elif time.monotonic() - last_keepalive >= KEEPALIVE_INTERVAL_SECONDS:
                    yield ": keep-alive\n\n"
                    last_keepalive = time.monotonic()
        finally:
            try:
                await pubsub.unsubscribe(channel)
            finally:
                await pubsub.aclose()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
