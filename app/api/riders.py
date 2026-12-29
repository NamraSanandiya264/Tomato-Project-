"""Rider & dispatch routes: location pings, active offers, and offer acceptance."""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, get_redis
from app.core.errors import ForbiddenError
from app.core.security import UserRole, require_role
from app.models.tables import Order
from app.schemas.contracts import (
    AcceptOfferResponse,
    OrderResponse,
    RiderLocationRequest,
    RiderOffersResponse,
    RiderOfferSummary,
)
from app.services import dispatch_service, location_service

router = APIRouter()


def _ensure_rider_access(rider_id: str, current_user: dict[str, str]) -> None:
    if (
        current_user["role"] != UserRole.ADMIN.value
        and current_user["id"] != rider_id
    ):
        raise ForbiddenError(
            "You can only access your own rider resources.",
            code="FORBIDDEN",
            details={"rider_id": rider_id},
        )


@router.post(
    "/riders/{rider_id}/location",
    status_code=status.HTTP_200_OK,
    summary="Ingest rider GPS ping and refresh 60s online heartbeat",
)
async def update_rider_location_endpoint(
    rider_id: str,
    payload: RiderLocationRequest,
    current_user: dict[str, str] = Depends(
        require_role(UserRole.RIDER, UserRole.ADMIN)
    ),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> dict[str, str]:
    """Store rider coordinates in Redis GEO, refresh 60s TTL, and publish ETA."""
    _ensure_rider_access(rider_id, current_user)
    await location_service.update_rider_location(
        redis=redis,
        db=db,
        rider_id=rider_id,
        lat=payload.lat,
        lng=payload.lng,
    )
    return {"status": "ok", "rider_id": rider_id}


@router.get(
    "/riders/{rider_id}/offers",
    response_model=RiderOffersResponse,
    status_code=status.HTTP_200_OK,
    summary="List active pending dispatch offers for a rider",
)
async def list_rider_offers_endpoint(
    rider_id: str,
    current_user: dict[str, str] = Depends(
        require_role(UserRole.RIDER, UserRole.ADMIN)
    ),
    db: AsyncSession = Depends(get_db),
) -> RiderOffersResponse:
    """Return active non-expired PENDING offers assigned to `rider_id`."""
    _ensure_rider_access(rider_id, current_user)
    offers = await dispatch_service.list_active_offers(db=db, rider_id=rider_id)
    return RiderOffersResponse(
        offers=[RiderOfferSummary(**item) for item in offers]
    )


@router.post(
    "/riders/{rider_id}/offers/{offer_id}/accept",
    response_model=AcceptOfferResponse,
    status_code=status.HTTP_200_OK,
    summary="Atomically accept a pending dispatch offer",
)
async def accept_rider_offer_endpoint(
    rider_id: str,
    offer_id: str,
    current_user: dict[str, str] = Depends(
        require_role(UserRole.RIDER, UserRole.ADMIN)
    ),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> AcceptOfferResponse:
    """Accept an offer atomically inside a locked PostgreSQL transaction."""
    _ensure_rider_access(rider_id, current_user)
    accepted = await dispatch_service.accept_offer(
        db=db,
        redis=redis,
        rider_id=rider_id,
        offer_id=offer_id,
    )
    return AcceptOfferResponse(**accepted)


@router.get(
    "/riders/{rider_id}/orders",
    response_model=list[OrderResponse],
    status_code=status.HTTP_200_OK,
    summary="List orders assigned to a rider",
)
async def list_rider_orders_endpoint(
    rider_id: str,
    current_user: dict[str, str] = Depends(
        require_role(UserRole.RIDER, UserRole.ADMIN)
    ),
    db: AsyncSession = Depends(get_db),
) -> list[OrderResponse]:
    """Return active and completed orders assigned to `rider_id`."""
    _ensure_rider_access(rider_id, current_user)
    orders = (
        await db.execute(
            select(Order)
            .where(Order.assigned_rider_id == rider_id)
            .order_by(Order.updated_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return [OrderResponse.model_validate(o) for o in orders]
