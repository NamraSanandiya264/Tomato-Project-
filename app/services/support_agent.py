"""Gemini read-only tool-calling support agent and deterministic delay classifier."""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from google import genai
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.database import get_session_factory
from app.core.errors import NotFoundError
from app.models.tables import (
    Order,
    OrderStatus,
    OrderStatusHistory,
    PaymentStatus,
    Restaurant,
)
from app.schemas.contracts import DelayClassification, SupportAskResponse
from app.services import location_service

logger = logging.getLogger(__name__)

RESTAURANT_PREP_DELAY_MINUTES = 15.0
TRANSIT_DELAY_MINUTES = 25.0
MAX_TOOL_TURNS = 4
GEMINI_TIMEOUT_SECONDS = 15.0

SYSTEM_INSTRUCTION = (
    "You are Tomato Live customer support. "
    "Always call `get_order_details` (and `get_live_eta` when a rider may be assigned "
    "or the customer asks about location/ETA) before answering. "
    "Never invent, guess, or extrapolate an order status, rider ID, or ETA that was "
    "not returned by a tool. Give a concise, helpful answer grounded strictly in the tool output."
)

TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "get_order_details",
        "description": (
            "Read live order status, payment status, assigned rider, timestamps, "
            "and ordered status transition history from PostgreSQL."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order ID to look up.",
                }
            },
            "required": ["order_id"],
        },
    },
    {
        "type": "function",
        "name": "get_live_eta",
        "description": (
            "Read the assigned rider's live coordinates from Redis GEO and compute "
            "the live ETA in minutes."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order ID to fetch live rider location and ETA for.",
                }
            },
            "required": ["order_id"],
        },
    },
]


def _format_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    resolved = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return resolved.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def get_order_details(db: AsyncSession, order_id: str) -> dict[str, Any]:
    """Query PostgreSQL `orders` and `order_status_history` for live order state."""
    order = await db.get(Order, order_id)
    if order is None:
        raise NotFoundError(
            f"Order '{order_id}' not found.",
            code="NOT_FOUND",
            details={"order_id": order_id},
        )

    history_stmt = (
        select(OrderStatusHistory)
        .where(OrderStatusHistory.order_id == order_id)
        .order_by(OrderStatusHistory.id.asc())
    )
    history_rows = (await db.execute(history_stmt)).scalars().all()

    return {
        "order_id": order.id,
        "status": order.status,
        "payment_status": order.payment_status,
        "assigned_rider_id": order.assigned_rider_id,
        "created_at": _format_iso(order.created_at),
        "updated_at": _format_iso(order.updated_at),
        "timeline": [
            {
                "from_status": row.from_status,
                "to_status": row.to_status,
                "changed_at": _format_iso(row.changed_at),
                "reason": row.reason,
            }
            for row in history_rows
        ],
    }


async def get_live_eta(
    db: AsyncSession,
    redis: aioredis.Redis,
    order_id: str,
) -> dict[str, Any]:
    """Compute live rider coordinates and ETA in minutes for an order."""
    order = await db.get(Order, order_id)
    if order is None:
        raise NotFoundError(
            f"Order '{order_id}' not found.",
            code="NOT_FOUND",
            details={"order_id": order_id},
        )

    if order.assigned_rider_id is None:
        return {"eta_minutes": None, "note": "No rider assigned yet"}

    coords = await location_service.get_rider_coordinates(
        redis, order.assigned_rider_id
    )
    if coords is None:
        return {
            "rider_id": order.assigned_rider_id,
            "lat": None,
            "lng": None,
            "eta_minutes": None,
            "note": "Rider location unavailable",
        }

    rider_lat, rider_lng = coords
    if order.status in {OrderStatus.DELIVERED.value, OrderStatus.CANCELLED.value}:
        return {
            "rider_id": order.assigned_rider_id,
            "lat": rider_lat,
            "lng": rider_lng,
            "eta_minutes": None,
            "note": f"Order is already {order.status}",
        }

    restaurant = await db.get(Restaurant, order.restaurant_id)
    if restaurant is None:
        return {
            "rider_id": order.assigned_rider_id,
            "lat": rider_lat,
            "lng": rider_lng,
            "eta_minutes": None,
            "note": "Restaurant coordinates unavailable",
        }

    eta_minutes = location_service.compute_order_eta_minutes(
        order,
        restaurant,
        rider_lat,
        rider_lng,
    )
    return {
        "rider_id": order.assigned_rider_id,
        "lat": rider_lat,
        "lng": rider_lng,
        "eta_minutes": eta_minutes,
    }


def _status_entered_at(order_details: dict[str, Any], target_status: str) -> datetime | None:
    timeline = order_details.get("timeline") or []
    for entry in reversed(timeline):
        if entry.get("to_status") == target_status:
            parsed = _parse_iso(entry.get("changed_at"))
            if parsed is not None:
                return parsed
    return _parse_iso(order_details.get("updated_at")) or _parse_iso(
        order_details.get("created_at")
    )


def classify_delay(
    order_details: dict[str, Any],
    now: datetime | None = None,
) -> str:
    """Deterministically classify operational delay state from order details."""
    current_time = now or datetime.now(UTC)
    status = order_details.get("status")
    payment_status = order_details.get("payment_status")
    assigned_rider_id = order_details.get("assigned_rider_id")

    if status == OrderStatus.PLACED.value and payment_status != PaymentStatus.SUCCEEDED.value:
        return DelayClassification.PAYMENT_PENDING.value

    if status == OrderStatus.ACCEPTED.value:
        entered_at = _status_entered_at(order_details, OrderStatus.ACCEPTED.value)
        if (
            entered_at is not None
            and (current_time - entered_at).total_seconds() / 60.0
            > RESTAURANT_PREP_DELAY_MINUTES
        ):
            return DelayClassification.RESTAURANT_PREP_DELAY.value

    if status == OrderStatus.READY.value and assigned_rider_id is None:
        return DelayClassification.DISPATCH_WAITING_FOR_RIDER.value

    if status == OrderStatus.PICKED_UP.value:
        entered_at = _status_entered_at(order_details, OrderStatus.PICKED_UP.value)
        if (
            entered_at is not None
            and (current_time - entered_at).total_seconds() / 60.0
            > TRANSIT_DELAY_MINUTES
        ):
            return DelayClassification.TRANSIT_DELAY.value

    return DelayClassification.NONE.value


def _build_grounded_fallback_answer(
    order_details: dict[str, Any],
    live_eta: dict[str, Any] | None,
    delay_classification: str,
) -> str:
    """Build a deterministic, DB-grounded response when LLM is unavailable."""
    status = order_details["status"]
    payment_status = order_details["payment_status"]
    rider_id = order_details.get("assigned_rider_id")
    eta_minutes = live_eta.get("eta_minutes") if live_eta else None

    if delay_classification == DelayClassification.PAYMENT_PENDING.value:
        return (
            f"Your order is currently {status} and waiting for payment confirmation "
            f"(payment status: {payment_status})."
        )
    if delay_classification == DelayClassification.RESTAURANT_PREP_DELAY.value:
        return (
            "Your order is currently ACCEPTED and still being prepared by the restaurant, "
            "which is taking longer than usual."
        )
    if delay_classification == DelayClassification.DISPATCH_WAITING_FOR_RIDER.value:
        ready_since = _status_entered_at(order_details, OrderStatus.READY.value)
        if ready_since is not None:
            wait_mins = max(0, int((datetime.now(UTC) - ready_since).total_seconds() // 60))
            return (
                "Your order is currently READY and waiting for a rider to accept pickup. "
                f"It has been ready for {wait_mins} minute(s)."
            )
        return "Your order is currently READY and waiting for a rider to accept pickup."
    if delay_classification == DelayClassification.TRANSIT_DELAY.value:
        eta_part = f" Current estimated ETA is {eta_minutes} minute(s)." if eta_minutes is not None else ""
        return (
            f"Your order is PICKED_UP by rider {rider_id} and experiencing a transit delay."
            + eta_part
        )

    if status == OrderStatus.READY.value and rider_id is not None:
        eta_part = f" Estimated ETA is {eta_minutes} minute(s)." if eta_minutes is not None else ""
        return f"Your order is READY and rider {rider_id} is assigned for pickup.{eta_part}"
    if status == OrderStatus.PICKED_UP.value:
        eta_part = f" Estimated ETA is {eta_minutes} minute(s)." if eta_minutes is not None else ""
        return f"Your order has been PICKED_UP by rider {rider_id} and is on the way.{eta_part}"
    if status == OrderStatus.DELIVERED.value:
        return "Your order has been DELIVERED."
    if status == OrderStatus.CANCELLED.value:
        return "Your order has been CANCELLED."
    if status == OrderStatus.ACCEPTED.value:
        return "Your order has been ACCEPTED and is currently being prepared by the restaurant."

    return f"Your order is currently {status} (payment status: {payment_status})."


async def _execute_tool(
    name: str,
    arguments: dict[str, Any],
    expected_order_id: str,
    redis: aioredis.Redis,
    db: AsyncSession | None = None,
) -> dict[str, Any]:
    requested_id = arguments.get("order_id")
    if requested_id is not None and requested_id != expected_order_id:
        return {"error": "Access denied for order_id outside the current request."}

    if name not in {"get_order_details", "get_live_eta"}:
        return {"error": f"Unknown read-only tool '{name}'."}

    if db is not None:
        if name == "get_order_details":
            return await get_order_details(db, expected_order_id)
        return await get_live_eta(db, redis, expected_order_id)

    session_factory = get_session_factory()
    async with session_factory() as session:
        if name == "get_order_details":
            return await get_order_details(session, expected_order_id)
        return await get_live_eta(session, redis, expected_order_id)


async def _run_gemini_tool_loop(
    settings: Settings,
    redis: aioredis.Redis,
    order_id: str,
    question: str,
    sources: dict[str, Any],
    db: AsyncSession | None = None,
) -> str | None:
    """Execute the Google GenAI Interactions tool-calling loop, returning answer text or None."""
    api_key = (settings.GEMINI_API_KEY or "").strip()
    if not api_key or api_key == "your-gemini-api-key":
        return None

    client = genai.Client(api_key=api_key)
    try:
        async def _loop() -> str | None:
            interaction = await client.aio.interactions.create(
                model=settings.GEMINI_MODEL,
                input=f"Order ID: {order_id}\nCustomer question: {question}",
                system_instruction=SYSTEM_INSTRUCTION,
                tools=TOOL_DECLARATIONS,
                generation_config={
                    "tool_choice": {
                        "allowed_tools": {
                            "mode": "any",
                            "tools": ["get_order_details", "get_live_eta"],
                        }
                    }
                },
            )

            for _ in range(MAX_TOOL_TURNS):
                steps = getattr(interaction, "steps", None) or []
                executed_calls = {
                    step.call_id
                    for step in steps
                    if getattr(step, "type", None) == "function_result"
                }
                pending_calls = [
                    step
                    for step in steps
                    if getattr(step, "type", None) == "function_call"
                    and step.id not in executed_calls
                ]

                if not pending_calls:
                    break

                function_results: list[dict[str, Any]] = []
                for fc in pending_calls:
                    args = fc.arguments if isinstance(fc.arguments, dict) else {}
                    tool_output = await _execute_tool(
                        fc.name,
                        args,
                        order_id,
                        redis,
                        db=db,
                    )
                    sources[fc.name] = tool_output
                    function_results.append(
                        {
                            "type": "function_result",
                            "name": fc.name,
                            "call_id": fc.id,
                            "result": tool_output,
                        }
                    )

                interaction = await client.aio.interactions.create(
                    model=settings.GEMINI_MODEL,
                    previous_interaction_id=interaction.id,
                    system_instruction=SYSTEM_INSTRUCTION,
                    tools=TOOL_DECLARATIONS,
                    input=function_results,
                )

            output_text = getattr(interaction, "output_text", None)
            if isinstance(output_text, str) and output_text.strip():
                return output_text.strip()
            return None

        return await asyncio.wait_for(_loop(), timeout=GEMINI_TIMEOUT_SECONDS)
    except TimeoutError:
        logger.warning(
            "Gemini support call timed out after %.1fs; using deterministic fallback",
            GEMINI_TIMEOUT_SECONDS,
        )
        return None
    except Exception as exc:
        logger.warning("Gemini support call failed; using deterministic fallback: %s", exc)
        return None
    finally:
        try:
            await client.aio.aclose()
        finally:
            client.close()


async def answer_support_question(
    db: AsyncSession | None,
    redis: aioredis.Redis,
    order_id: str,
    question: str,
    settings: Settings | None = None,
) -> SupportAskResponse:
    """Answer an order support question strictly grounded in live DB/Redis tools."""
    cfg = settings or get_settings()
    sources: dict[str, Any] = {}

    answer_text = await _run_gemini_tool_loop(
        settings=cfg,
        redis=redis,
        order_id=order_id,
        question=question,
        sources=sources,
        db=db,
    )

    # Always ensure authoritative DB/Redis state is present for delay classification & grounding.
    order_details = sources.get("get_order_details")
    live_eta = sources.get("get_live_eta")

    needs_order = not isinstance(order_details, dict) or "status" not in order_details
    needs_eta = live_eta is None and (
        (isinstance(order_details, dict) and order_details.get("assigned_rider_id") is not None)
        or answer_text is None
    )

    if needs_order or needs_eta:
        if db is not None:
            if needs_order:
                order_details = await get_order_details(db, order_id)
                sources["get_order_details"] = order_details
            if live_eta is None and (
                order_details.get("assigned_rider_id") is not None or answer_text is None
            ):
                live_eta = await get_live_eta(db, redis, order_id)
                sources["get_live_eta"] = live_eta
        else:
            session_factory = get_session_factory()
            async with session_factory() as session:
                if needs_order:
                    order_details = await get_order_details(session, order_id)
                    sources["get_order_details"] = order_details
                if live_eta is None and (
                    order_details.get("assigned_rider_id") is not None or answer_text is None
                ):
                    live_eta = await get_live_eta(session, redis, order_id)
                    sources["get_live_eta"] = live_eta

    delay_classification = classify_delay(order_details)
    if not answer_text:
        answer_text = _build_grounded_fallback_answer(
            order_details,
            live_eta if isinstance(live_eta, dict) else None,
            delay_classification,
        )

    sources_out: dict[str, Any] = {
        "status": order_details["status"],
        "assigned_rider_id": order_details.get("assigned_rider_id"),
        "get_order_details": order_details,
    }
    if "get_live_eta" in sources:
        sources_out["get_live_eta"] = sources["get_live_eta"]

    return SupportAskResponse(
        order_id=order_id,
        answer=answer_text,
        delay_classification=DelayClassification(delay_classification),
        sources=sources_out,
    )
