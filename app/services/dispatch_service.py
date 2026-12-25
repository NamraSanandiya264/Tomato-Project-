"""Atomic dispatch offer creation, acceptance transaction, and expiration service."""

import json
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import redis.asyncio as aioredis
from sqlalchemy import String, bindparam, func, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.database import (
    DISPATCH_QUEUE_KEY,
    order_track_channel,
    order_tried_reset_key,
    order_tried_riders_key,
)
from app.core.errors import ConflictError, NotFoundError
from app.models.tables import (
    DispatchOffer,
    OfferStatus,
    Order,
    OrderStatus,
    Restaurant,
    Rider,
)
from app.services.location_service import (
    compute_order_eta_minutes,
    find_nearest_online_riders,
    get_rider_coordinates,
)

logger = logging.getLogger(__name__)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def create_offer_for_order(
    db: AsyncSession,
    redis: aioredis.Redis,
    order_id: str,
) -> DispatchOffer | None:
    """Select the nearest eligible untried online rider and create a 30s PENDING offer."""
    row = (
        await db.execute(
            select(Order, Restaurant)
            .join(Restaurant, Order.restaurant_id == Restaurant.id)
            .where(Order.id == order_id)
            .with_for_update(of=Order)
        )
    ).first()
    if row is None:
        return None

    order, restaurant = row
    if order.status != OrderStatus.READY.value or order.assigned_rider_id is not None:
        return None

    now = datetime.now(UTC)
    existing_pending = (
        await db.execute(
            select(DispatchOffer.id).where(
                DispatchOffer.order_id == order_id,
                DispatchOffer.status == OfferStatus.PENDING.value,
                DispatchOffer.expires_at > now,
            )
        )
    ).scalar_one_or_none()
    if existing_pending is not None:
        return None

    settings = get_settings()
    candidates = await find_nearest_online_riders(
        redis,
        restaurant.lat,
        restaurant.lng,
        radius_km=settings.DISPATCH_SEARCH_RADIUS_KM,
    )
    if not candidates:
        return None

    tried_riders = await redis.smembers(order_tried_riders_key(order_id))
    remaining = [rid for rid in candidates if rid not in tried_riders]
    if not remaining:
        acquired = await redis.set(
            order_tried_reset_key(order_id),
            "1",
            nx=True,
            ex=30,
        )
        if acquired:
            await redis.delete(order_tried_riders_key(order_id))
        return None

    eligibility_stmt = text(
        """
        SELECT r.id
        FROM riders r
        WHERE r.id = ANY(:candidate_rider_ids)
          AND (
              r.active_order_count + (
                  SELECT COUNT(*)
                  FROM dispatch_offers d
                  WHERE d.rider_id = r.id
                    AND d.status = 'PENDING'
                    AND d.expires_at > NOW()
              )
          ) < r.capacity
        ORDER BY array_position(:candidate_rider_ids, r.id)
        LIMIT 1
        """
    ).bindparams(bindparam("candidate_rider_ids", type_=ARRAY(String(64))))

    chosen_rider_id = (
        await db.execute(eligibility_stmt, {"candidate_rider_ids": remaining})
    ).scalar_one_or_none()
    if chosen_rider_id is None:
        return None

    rider = (
        await db.execute(
            select(Rider)
            .where(Rider.id == chosen_rider_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if rider is None:
        return None

    pending_for_rider = (
        await db.execute(
            select(func.count(DispatchOffer.id)).where(
                DispatchOffer.rider_id == chosen_rider_id,
                DispatchOffer.status == OfferStatus.PENDING.value,
                DispatchOffer.expires_at > func.now(),
            )
        )
    ).scalar_one()
    if rider.active_order_count + int(pending_for_rider or 0) >= rider.capacity:
        return None

    offer = DispatchOffer(
        id=f"off_{uuid4().hex[:12]}",
        order_id=order.id,
        rider_id=chosen_rider_id,
        status=OfferStatus.PENDING.value,
        expires_at=now + timedelta(seconds=settings.DISPATCH_OFFER_TTL_SECONDS),
    )

    try:
        db.add(offer)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        logger.debug(
            "Skipped duplicate live offer creation for order %s", order_id
        )
        return None
    except Exception:
        await db.rollback()
        raise

    await db.refresh(offer)

    tried_key = order_tried_riders_key(order_id)
    await redis.sadd(tried_key, chosen_rider_id)
    await redis.expire(tried_key, 3600)

    return offer


async def list_active_offers(
    db: AsyncSession,
    rider_id: str,
) -> list[dict[str, str]]:
    """Return active non-expired PENDING offers for `rider_id`."""
    now = datetime.now(UTC)
    stmt = (
        select(DispatchOffer)
        .where(
            DispatchOffer.rider_id == rider_id,
            DispatchOffer.status == OfferStatus.PENDING.value,
            DispatchOffer.expires_at > now,
        )
        .order_by(DispatchOffer.created_at.asc())
    )
    offers = (await db.execute(stmt)).scalars().all()
    return [{"offer_id": offer.id, "order_id": offer.order_id} for offer in offers]


async def accept_offer(
    db: AsyncSession,
    redis: aioredis.Redis,
    rider_id: str,
    offer_id: str,
) -> dict[str, str]:
    """Atomically accept an offer using strict lock order: offers -> orders -> riders."""
    now = datetime.now(UTC)
    try:
        offer = (
            await db.execute(
                select(DispatchOffer)
                .where(
                    DispatchOffer.id == offer_id,
                    DispatchOffer.rider_id == rider_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if offer is None:
            raise NotFoundError(
                f"Offer '{offer_id}' not found for rider '{rider_id}'.",
                code="NOT_FOUND",
                details={"offer_id": offer_id, "rider_id": rider_id},
            )

        if offer.status != OfferStatus.PENDING.value or _as_utc(offer.expires_at) <= now:
            raise ConflictError(
                "Dispatch offer is expired or no longer pending.",
                code="OFFER_EXPIRED_OR_INVALID",
                details={"offer_id": offer_id, "status": offer.status},
            )

        order = (
            await db.execute(
                select(Order)
                .where(Order.id == offer.order_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise NotFoundError(
                f"Order '{offer.order_id}' not found.",
                code="NOT_FOUND",
                details={"order_id": offer.order_id},
            )

        if (
            order.status != OrderStatus.READY.value
            or order.assigned_rider_id is not None
        ):
            raise ConflictError(
                "Order has already been assigned or is no longer ready.",
                code="ORDER_ALREADY_ASSIGNED",
                details={
                    "order_id": order.id,
                    "status": order.status,
                    "assigned_rider_id": order.assigned_rider_id,
                },
            )

        rider = (
            await db.execute(
                select(Rider)
                .where(Rider.id == rider_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if rider is None:
            raise NotFoundError(
                f"Rider '{rider_id}' not found.",
                code="NOT_FOUND",
                details={"rider_id": rider_id},
            )

        if rider.active_order_count >= rider.capacity:
            raise ConflictError(
                "Rider has reached maximum active order capacity.",
                code="RIDER_CAPACITY_EXCEEDED",
                details={
                    "rider_id": rider_id,
                    "active_order_count": rider.active_order_count,
                    "capacity": rider.capacity,
                },
            )

        offer.status = OfferStatus.ACCEPTED.value
        await db.execute(
            update(DispatchOffer)
            .where(
                DispatchOffer.order_id == order.id,
                DispatchOffer.id != offer.id,
                DispatchOffer.status == OfferStatus.PENDING.value,
            )
            .values(status=OfferStatus.CANCELLED.value)
        )
        order.assigned_rider_id = rider_id
        order.updated_at = now
        rider.active_order_count += 1

        await db.commit()
    except Exception:
        await db.rollback()
        raise

    # Publish assignment/ETA update to SSE subscribers only after commit succeeds.
    channel = order_track_channel(order.id)
    status_event = {
        "event": "status",
        "data": {
            "order_id": order.id,
            "status": order.status,
            "assigned_rider_id": rider_id,
            "timestamp": now.isoformat().replace("+00:00", "Z"),
        },
    }
    await redis.publish(channel, json.dumps(status_event))

    coords = await get_rider_coordinates(redis, rider_id)
    if coords is not None:
        restaurant = await db.get(Restaurant, order.restaurant_id)
        if restaurant is not None:
            rider_lat, rider_lng = coords
            eta_minutes = compute_order_eta_minutes(
                order, restaurant, rider_lat, rider_lng
            )
            location_event = {
                "event": "location",
                "data": {
                    "order_id": order.id,
                    "rider_id": rider_id,
                    "lat": rider_lat,
                    "lng": rider_lng,
                    "eta_minutes": eta_minutes,
                },
            }
            await redis.publish(channel, json.dumps(location_event))

    return {
        "offer_id": offer.id,
        "order_id": order.id,
        "rider_id": rider_id,
        "status": OfferStatus.ACCEPTED.value,
    }


async def expire_overdue_offers(
    db: AsyncSession,
    redis: aioredis.Redis,
) -> int:
    """Expire overdue PENDING offers and re-enqueue unassigned READY orders."""
    try:
        expired_stmt = (
            update(DispatchOffer)
            .where(
                DispatchOffer.status == OfferStatus.PENDING.value,
                DispatchOffer.expires_at <= func.now(),
            )
            .values(status=OfferStatus.EXPIRED.value)
            .returning(DispatchOffer.order_id)
        )
        expired_order_ids = list((await db.execute(expired_stmt)).scalars().all())
        unique_order_ids = list(dict.fromkeys(expired_order_ids))

        requeue_ids: list[str] = []
        if unique_order_ids:
            requeue_stmt = select(Order.id).where(
                Order.id.in_(unique_order_ids),
                Order.status == OrderStatus.READY.value,
                Order.assigned_rider_id.is_(None),
            )
            requeue_ids = list((await db.execute(requeue_stmt)).scalars().all())

        await db.commit()
    except Exception:
        await db.rollback()
        raise

    for oid in requeue_ids:
        await redis.rpush(DISPATCH_QUEUE_KEY, oid)

    return len(expired_order_ids)
