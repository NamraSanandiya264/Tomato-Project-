"""Order API routes: POST /api/orders, GET /api/orders/{order_id}, POST /api/orders/{order_id}/status."""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Header, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, get_redis
from app.core.errors import ValidationError
from app.core.security import UserRole, get_current_user, require_role
from app.models.tables import Order
from app.schemas.contracts import (
    CreateOrderRequest,
    OrderResponse,
    UpdateOrderStatusRequest,
)
from app.services import order_service

router = APIRouter()


def _serialize_order(order: Order) -> dict:
    order_dto = OrderResponse.model_validate(order)
    exclude_fields = {"eta_minutes"} if order_dto.eta_minutes is None else None
    return order_dto.model_dump(mode="json", exclude=exclude_fields)


@router.post(
    "/orders",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new order idempotently",
)
async def create_order_endpoint(
    payload: CreateOrderRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: dict[str, str] = Depends(
        require_role(UserRole.CUSTOMER, UserRole.ADMIN)
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Create an order idempotently using `Idempotency-Key` (`201` new, `200` retry)."""
    if idempotency_key is None or not idempotency_key.strip():
        raise ValidationError(
            "Missing or blank Idempotency-Key header.",
            code="VALIDATION_ERROR",
            details={"header": "Idempotency-Key"},
        )

    order, created = await order_service.create_order(
        db=db,
        customer_id=current_user["id"],
        idempotency_key=idempotency_key.strip(),
        payload=payload,
        changed_by_role=current_user["role"],
    )
    return JSONResponse(
        status_code=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        content=_serialize_order(order),
    )


@router.get(
    "/orders/{order_id}",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    summary="Fetch current order state and assignment details",
)
async def get_order_endpoint(
    order_id: str,
    current_user: dict[str, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Get order details if actor is the owner, assigned rider, or admin."""
    order = await order_service.get_order(
        db=db,
        order_id=order_id,
        current_user=current_user,
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=_serialize_order(order),
    )


@router.post(
    "/orders/{order_id}/status",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    summary="Transition order status through the strict state machine",
)
async def update_order_status_endpoint(
    order_id: str,
    payload: UpdateOrderStatusRequest,
    current_user: dict[str, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> JSONResponse:
    """Transition an order status atomically and emit tracking/dispatch events."""
    order = await order_service.transition_order_status(
        db=db,
        redis=redis,
        order_id=order_id,
        new_status=payload.status,
        reason=payload.reason,
        current_user=current_user,
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=_serialize_order(order),
    )
