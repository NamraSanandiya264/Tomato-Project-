"""Evaluation hook routes: POST /api/eval/actors (env-flag gated)."""

from uuid import uuid4

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import NotFoundError
from app.core.security import UserRole, create_access_token
from app.models.tables import Restaurant, Rider, User
from app.schemas.contracts import (
    EvalActorsRequest,
    EvalActorsResponse,
    EvalActorToken,
    EvalRiderActor,
)

router = APIRouter()


def _clamp_coord(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


@router.post(
    "/eval/actors",
    response_model=EvalActorsResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Seed test riders, restaurants, and customers with JWTs",
)
async def seed_eval_actors(
    payload: EvalActorsRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EvalActorsResponse:
    """Seed evaluation actors into PostgreSQL inside one transaction and issue JWTs."""
    if not settings.ENABLE_EVAL_HOOKS:
        raise NotFoundError("Evaluation hooks are disabled.", code="NOT_FOUND")

    user_rows: list[User] = []
    rider_rows: list[Rider] = []
    restaurant_rows: list[Restaurant] = []

    rider_responses: list[EvalRiderActor] = []
    restaurant_responses: list[EvalActorToken] = []
    customer_responses: list[EvalActorToken] = []

    for _ in range(payload.riders):
        rider_id = f"rid_{uuid4().hex[:12]}"
        user_rows.append(User(id=rider_id, role=UserRole.RIDER.value))
        rider_rows.append(
            Rider(
                id=rider_id,
                capacity=payload.rider_capacity,
                active_order_count=0,
            )
        )
        rider_responses.append(
            EvalRiderActor(
                id=rider_id,
                token=create_access_token(
                    user_id=rider_id,
                    role=UserRole.RIDER.value,
                    settings=settings,
                ),
                capacity=payload.rider_capacity,
            )
        )

    for idx in range(payload.restaurants):
        restaurant_id = f"rest_{uuid4().hex[:12]}"
        lat_jitter = 0.0 if idx == 0 else ((idx % 5) - 2) * 0.0005
        lng_jitter = 0.0 if idx == 0 else (((idx // 5) % 5) - 2) * 0.0005
        rest_lat = _clamp_coord(payload.near.lat + lat_jitter, -90.0, 90.0)
        rest_lng = _clamp_coord(payload.near.lng + lng_jitter, -180.0, 180.0)

        user_rows.append(User(id=restaurant_id, role=UserRole.RESTAURANT.value))
        restaurant_rows.append(
            Restaurant(
                id=restaurant_id,
                name=f"Eval Restaurant {idx + 1}",
                lat=rest_lat,
                lng=rest_lng,
            )
        )
        restaurant_responses.append(
            EvalActorToken(
                id=restaurant_id,
                token=create_access_token(
                    user_id=restaurant_id,
                    role=UserRole.RESTAURANT.value,
                    settings=settings,
                ),
            )
        )

    for _ in range(payload.customers):
        customer_id = f"cust_{uuid4().hex[:12]}"
        user_rows.append(User(id=customer_id, role=UserRole.CUSTOMER.value))
        customer_responses.append(
            EvalActorToken(
                id=customer_id,
                token=create_access_token(
                    user_id=customer_id,
                    role=UserRole.CUSTOMER.value,
                    settings=settings,
                ),
            )
        )

    try:
        if user_rows:
            db.add_all(user_rows)
            await db.flush()
        if rider_rows:
            db.add_all(rider_rows)
        if restaurant_rows:
            db.add_all(restaurant_rows)
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    return EvalActorsResponse(
        riders=rider_responses,
        restaurants=restaurant_responses,
        customers=customer_responses,
    )
