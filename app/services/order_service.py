"""Order state machine rules, idempotency, payment gating, and Redis notifications."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import redis.asyncio as aioredis
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import DISPATCH_QUEUE_KEY, order_track_channel
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from app.core.security import UserRole
from app.models.tables import (
    DispatchOffer,
    OfferStatus,
    Order,
    OrderStatus,
    OrderStatusHistory,
    PaymentStatus,
    Restaurant,
    Rider,
)
from app.schemas.contracts import CreateOrderRequest

ALLOWED_TRANSITIONS: dict[str, dict[str, set[str]]] = {
    OrderStatus.PLACED.value: {
        OrderStatus.ACCEPTED.value: {UserRole.RESTAURANT.value, UserRole.ADMIN.value},
        OrderStatus.CANCELLED.value: {
            UserRole.CUSTOMER.value,
            UserRole.RESTAURANT.value,
            UserRole.ADMIN.value,
        },
    },
    OrderStatus.ACCEPTED.value: {
        OrderStatus.READY.value: {UserRole.RESTAURANT.value, UserRole.ADMIN.value},
        OrderStatus.CANCELLED.value: {UserRole.RESTAURANT.value, UserRole.ADMIN.value},
    },
    OrderStatus.READY.value: {
        OrderStatus.PICKED_UP.value: {UserRole.RIDER.value, UserRole.ADMIN.value},
    },
    OrderStatus.PICKED_UP.value: {
        OrderStatus.DELIVERED.value: {UserRole.RIDER.value, UserRole.ADMIN.value},
    },
    OrderStatus.DELIVERED.value: {},
    OrderStatus.CANCELLED.value: {},
}


async def _get_order_by_idempotency_key(
    db: AsyncSession,
    customer_id: str,
    idempotency_key: str,
) -> Order | None:
    stmt = select(Order).where(
        Order.customer_id == customer_id,
        Order.idempotency_key == idempotency_key,
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def create_order(
    db: AsyncSession,
    customer_id: str,
    idempotency_key: str,
    payload: CreateOrderRequest,
    changed_by_role: str = UserRole.CUSTOMER.value,
) -> tuple[Order, bool]:
    """Create an order idempotently on `(customer_id, idempotency_key)`.

    Returns `(order, created)` where `created` is `True` for a new order (201)
    and `False` when an existing order is returned for a duplicate key (200).
    """
    existing = await _get_order_by_idempotency_key(db, customer_id, idempotency_key)
    if existing is not None:
        return existing, False

    expected_total = sum(
        (Decimal(str(item.price)) * item.qty for item in payload.items),
        Decimal("0"),
    )
    if expected_total != Decimal(str(payload.total)):
        raise ValidationError(
            "Order total does not match the sum of item prices.",
            code="VALIDATION_ERROR",
            details={
                "submitted_total": float(payload.total),
                "expected_total": float(expected_total),
            },
        )

    restaurant = await db.get(Restaurant, payload.restaurant_id)
    if restaurant is None:
        raise NotFoundError(
            f"Restaurant '{payload.restaurant_id}' not found.",
            code="NOT_FOUND",
            details={"restaurant_id": payload.restaurant_id},
        )

    order = Order(
        id=f"ord_{uuid4().hex[:12]}",
        customer_id=customer_id,
        restaurant_id=payload.restaurant_id,
        status=OrderStatus.PLACED.value,
        payment_status=PaymentStatus.PENDING.value,
        total=Decimal(str(payload.total)),
        delivery_lat=payload.delivery_location.lat,
        delivery_lng=payload.delivery_location.lng,
        idempotency_key=idempotency_key,
    )
    history = OrderStatusHistory(
        order_id=order.id,
        from_status=None,
        to_status=OrderStatus.PLACED.value,
        changed_by_role=changed_by_role,
        reason="Order placed",
    )

    try:
        db.add(order)
        await db.flush()
        db.add(history)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await _get_order_by_idempotency_key(db, customer_id, idempotency_key)
        if existing is not None:
            return existing, False
        raise
    except Exception:
        await db.rollback()
        raise

    await db.refresh(order)
    return order, True


def _ensure_order_access(order: Order, current_user: dict[str, str]) -> None:
    role = current_user["role"]
    user_id = current_user["id"]
    if role == UserRole.ADMIN.value:
        return
    if role == UserRole.CUSTOMER.value and order.customer_id == user_id:
        return
    if role == UserRole.RESTAURANT.value and order.restaurant_id == user_id:
        return
    if role == UserRole.RIDER.value and order.assigned_rider_id == user_id:
        return
    raise ForbiddenError(
        "You do not have permission to access this order.",
        code="FORBIDDEN",
        details={"order_id": order.id},
    )


async def get_order(
    db: AsyncSession,
    order_id: str,
    current_user: dict[str, str],
) -> Order:
    """Fetch an order by ID after verifying actor ownership or admin role."""
    order = await db.get(Order, order_id)
    if order is None:
        raise NotFoundError(
            f"Order '{order_id}' not found.",
            code="NOT_FOUND",
            details={"order_id": order_id},
        )
    _ensure_order_access(order, current_user)
    return order


def _ensure_transition_ownership(
    order: Order,
    target_status: str,
    current_user: dict[str, str],
) -> None:
    role = current_user["role"]
    user_id = current_user["id"]
    if role == UserRole.ADMIN.value:
        return
    if role == UserRole.CUSTOMER.value and order.customer_id != user_id:
        raise ForbiddenError(
            "You can only update your own order.",
            code="FORBIDDEN",
            details={"order_id": order.id},
        )
    if role == UserRole.RESTAURANT.value and order.restaurant_id != user_id:
        raise ForbiddenError(
            "You can only update orders belonging to your restaurant.",
            code="FORBIDDEN",
            details={"order_id": order.id},
        )
    if (
        target_status in {OrderStatus.PICKED_UP.value, OrderStatus.DELIVERED.value}
        and order.assigned_rider_id != user_id
    ):
        raise ForbiddenError(
            "Only the assigned rider can perform this transition.",
            code="FORBIDDEN",
            details={"order_id": order.id},
        )


async def _decrement_rider_capacity_locked(
    db: AsyncSession,
    rider_id: str,
) -> None:
    """Lock the rider row and decrement active_order_count safely (>= 0)."""
    rider = (
        await db.execute(
            select(Rider).where(Rider.id == rider_id).with_for_update()
        )
    ).scalar_one_or_none()
    if rider is not None:
        rider.active_order_count = max(rider.active_order_count - 1, 0)


async def transition_order_status(
    db: AsyncSession,
    redis: aioredis.Redis,
    order_id: str,
    new_status: OrderStatus | str,
    reason: str | None,
    current_user: dict[str, str],
) -> Order:
    """Transition an order atomically under row-level locking and publish events."""
    target_status = (
        new_status.value if isinstance(new_status, OrderStatus) else str(new_status)
    )

    stmt = select(Order).where(Order.id == order_id).with_for_update()
    result = await db.execute(stmt)
    order = result.scalar_one_or_none()
    if order is None:
        raise NotFoundError(
            f"Order '{order_id}' not found.",
            code="NOT_FOUND",
            details={"order_id": order_id},
        )

    allowed_next = ALLOWED_TRANSITIONS.get(order.status, {})
    if target_status not in allowed_next:
        raise ConflictError(
            f"Cannot transition order from {order.status} to {target_status}.",
            code="INVALID_STATE_TRANSITION",
            details={
                "current_status": order.status,
                "requested_status": target_status,
            },
        )

    actor_role = current_user["role"]
    permitted_roles = allowed_next[target_status]
    if actor_role not in permitted_roles:
        raise ForbiddenError(
            f"Role '{actor_role}' cannot transition order from {order.status} to {target_status}.",
            code="FORBIDDEN",
            details={
                "current_status": order.status,
                "requested_status": target_status,
                "role": actor_role,
            },
        )

    _ensure_transition_ownership(order, target_status, current_user)

    if (
        order.status == OrderStatus.PLACED.value
        and target_status == OrderStatus.ACCEPTED.value
        and order.payment_status != PaymentStatus.SUCCEEDED.value
    ):
        raise ConflictError(
            "Payment must succeed before accepting the order.",
            code="PAYMENT_REQUIRED",
            details={
                "order_id": order.id,
                "payment_status": order.payment_status,
            },
        )

    previous_status = order.status
    now = datetime.now(UTC)
    order.status = target_status
    order.updated_at = now

    history = OrderStatusHistory(
        order_id=order.id,
        from_status=previous_status,
        to_status=target_status,
        changed_by_role=actor_role,
        reason=reason,
    )

    try:
        if target_status == OrderStatus.CANCELLED.value:
            await db.execute(
                update(DispatchOffer)
                .where(
                    DispatchOffer.order_id == order.id,
                    DispatchOffer.status == OfferStatus.PENDING.value,
                )
                .values(status=OfferStatus.CANCELLED.value)
            )
            if order.assigned_rider_id is not None:
                await _decrement_rider_capacity_locked(
                    db, order.assigned_rider_id
                )
                order.assigned_rider_id = None
        elif (
            target_status == OrderStatus.DELIVERED.value
            and order.assigned_rider_id is not None
        ):
            await _decrement_rider_capacity_locked(db, order.assigned_rider_id)

        db.add(history)
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    await db.refresh(order)

    # Publish SSE status update and enqueue dispatch only after PostgreSQL commit succeeds.
    event_payload = {
        "event": "status",
        "data": {
            "order_id": order.id,
            "status": order.status,
            "timestamp": now.isoformat().replace("+00:00", "Z"),
        },
    }
    await redis.publish(order_track_channel(order.id), json.dumps(event_payload))

    if target_status == OrderStatus.READY.value:
        await redis.rpush(DISPATCH_QUEUE_KEY, order.id)

    return order
