"""Rider GPS ingestion (Redis GEOADD), 60s TTL heartbeat, and Haversine ETA service."""

import json
import math

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.database import (
    RIDERS_LOCATIONS_KEY,
    order_track_channel,
    rider_online_key,
)
from app.core.errors import NotFoundError
from app.models.tables import Order, OrderStatus, Restaurant, Rider

EARTH_RADIUS_KM = 6371.0
ROAD_FACTOR = 1.3
AVERAGE_CITY_SPEED_KMH = 25.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two lat/lng points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2.0) ** 2)
    )
    a = max(0.0, min(1.0, a))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def estimate_eta_minutes(distance_km: float) -> int:
    """Estimate travel time in minutes using road factor 1.3 at 25 km/h (>= 1 min)."""
    effective_km = max(0.0, distance_km) * ROAD_FACTOR
    minutes = math.ceil((effective_km / AVERAGE_CITY_SPEED_KMH) * 60.0)
    return max(1, minutes)


def compute_order_eta_minutes(
    order: Order,
    restaurant: Restaurant,
    rider_lat: float,
    rider_lng: float,
) -> int:
    """Compute live ETA based on whether rider is heading to restaurant or customer."""
    if order.status == OrderStatus.READY.value:
        leg1 = haversine_km(rider_lat, rider_lng, restaurant.lat, restaurant.lng)
        leg2 = haversine_km(
            restaurant.lat,
            restaurant.lng,
            order.delivery_lat,
            order.delivery_lng,
        )
        total_km = leg1 + leg2
    else:
        total_km = haversine_km(
            rider_lat,
            rider_lng,
            order.delivery_lat,
            order.delivery_lng,
        )
    return estimate_eta_minutes(total_km)


async def get_rider_coordinates(
    redis: aioredis.Redis,
    rider_id: str,
) -> tuple[float, float] | None:
    """Fetch `(lat, lng)` for `rider_id` from Redis GEO, or `None` if missing."""
    coords = await redis.geopos(RIDERS_LOCATIONS_KEY, rider_id)
    if not coords or coords[0] is None:
        return None
    lng, lat = coords[0]
    return float(lat), float(lng)


async def update_rider_location(
    redis: aioredis.Redis,
    db: AsyncSession,
    rider_id: str,
    lat: float,
    lng: float,
) -> None:
    """Record rider GPS in Redis GEO, refresh 60s online TTL, and publish order ETAs."""
    rider = await db.get(Rider, rider_id)
    if rider is None:
        raise NotFoundError(
            f"Rider '{rider_id}' not found.",
            code="NOT_FOUND",
            details={"rider_id": rider_id},
        )

    settings = get_settings()
    await redis.geoadd(RIDERS_LOCATIONS_KEY, [lng, lat, rider_id])
    await redis.set(
        rider_online_key(rider_id),
        "1",
        ex=settings.RIDER_OFFLINE_TTL_SECONDS,
    )

    stmt = (
        select(Order, Restaurant)
        .join(Restaurant, Order.restaurant_id == Restaurant.id)
        .where(
            Order.assigned_rider_id == rider_id,
            Order.status.in_(
                [OrderStatus.READY.value, OrderStatus.PICKED_UP.value]
            ),
        )
    )
    active_orders = (await db.execute(stmt)).all()

    for order, restaurant in active_orders:
        eta_minutes = compute_order_eta_minutes(order, restaurant, lat, lng)
        event_payload = {
            "event": "location",
            "data": {
                "order_id": order.id,
                "rider_id": rider_id,
                "lat": lat,
                "lng": lng,
                "eta_minutes": eta_minutes,
            },
        }
        await redis.publish(
            order_track_channel(order.id),
            json.dumps(event_payload),
        )


async def find_nearest_online_riders(
    redis: aioredis.Redis,
    lat: float,
    lng: float,
    radius_km: float = 10.0,
    count: int = 20,
) -> list[str]:
    """Return nearest rider IDs within `radius_km` whose 60s online key exists."""
    candidates = await redis.geosearch(
        RIDERS_LOCATIONS_KEY,
        longitude=lng,
        latitude=lat,
        radius=radius_km,
        unit="km",
        sort="ASC",
        count=count,
    )
    online_riders: list[str] = []
    for rider_id in candidates:
        if await redis.exists(rider_online_key(rider_id)):
            online_riders.append(rider_id)
    return online_riders
