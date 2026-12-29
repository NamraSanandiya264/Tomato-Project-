"""Payment webhook route: POST /api/payments/webhook."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, status
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import ForbiddenError, NotFoundError, UnauthorizedError, ValidationError
from app.core.security import UserRole, require_role, verify_webhook_signature
from app.models.tables import Order, PaymentEvent, PaymentStatus
from app.schemas.contracts import CheckoutPaymentRequest, PaymentWebhookPayload

router = APIRouter()


@router.post(
    "/payments/webhook",
    status_code=status.HTTP_200_OK,
    summary="Process signed payment provider webhook idempotently",
)
async def payment_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Verify HMAC-SHA256 `X-Signature`, deduplicate event ID, and mark order paid."""
    raw_body = await request.body()
    sig_header = request.headers.get("X-Signature")

    if not verify_webhook_signature(raw_body, sig_header, settings.WEBHOOK_SECRET):
        raise UnauthorizedError(
            "Invalid or missing webhook signature.",
            code="UNAUTHORIZED",
        )

    try:
        payload = PaymentWebhookPayload.model_validate_json(raw_body)
    except PydanticValidationError as exc:
        raise ValidationError(
            "Invalid webhook payload.",
            code="VALIDATION_ERROR",
            details={"errors": exc.errors()},
        ) from exc

    try:
        stmt = select(Order).where(Order.id == payload.data.order_id).with_for_update()
        result = await db.execute(stmt)
        order = result.scalar_one_or_none()
        if order is None:
            raise NotFoundError(
                f"Order '{payload.data.order_id}' not found.",
                code="NOT_FOUND",
                details={"order_id": payload.data.order_id},
            )

        if (
            payload.type == "payment.succeeded"
            and Decimal(str(payload.data.amount)) != order.total
        ):
            raise ValidationError(
                "Payment amount does not match order total.",
                code="VALIDATION_ERROR",
            )

        insert_stmt = (
            pg_insert(PaymentEvent)
            .values(
                id=payload.id,
                order_id=payload.data.order_id,
                event_type=payload.type,
                amount=Decimal(str(payload.data.amount)),
            )
            .on_conflict_do_nothing(index_elements=[PaymentEvent.id])
            .returning(PaymentEvent.id)
        )
        insert_res = await db.execute(insert_stmt)
        inserted_id = insert_res.scalar_one_or_none()
        if inserted_id is None:
            await db.rollback()
            return {"status": "already_processed"}

        if payload.type == "payment.succeeded":
            order.payment_status = PaymentStatus.SUCCEEDED.value
            order.updated_at = datetime.now(UTC)

        await db.commit()
    except Exception:
        await db.rollback()
        raise

    return {
        "received": True,
        "event_id": payload.id,
        "order_id": payload.data.order_id,
    }


@router.post(
    "/payments/checkout",
    status_code=status.HTTP_200_OK,
    summary="Complete mock customer checkout payment without exposing webhook secret",
)
async def mock_checkout_payment(
    payload: CheckoutPaymentRequest,
    current_user: dict[str, str] = Depends(
        require_role(UserRole.CUSTOMER, UserRole.ADMIN)
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Allow an order's customer (or admin) to mark payment SUCCEEDED."""
    try:
        stmt = select(Order).where(Order.id == payload.order_id).with_for_update()
        order = (await db.execute(stmt)).scalar_one_or_none()
        if order is None:
            raise NotFoundError(
                f"Order '{payload.order_id}' not found.",
                code="NOT_FOUND",
                details={"order_id": payload.order_id},
            )

        if (
            current_user["role"] != UserRole.ADMIN.value
            and order.customer_id != current_user["id"]
        ):
            raise ForbiddenError(
                "You can only pay for your own order.",
                code="FORBIDDEN",
                details={"order_id": order.id},
            )

        if order.payment_status == PaymentStatus.SUCCEEDED.value:
            return {
                "order_id": order.id,
                "payment_status": order.payment_status,
                "status": "already_paid",
            }

        event_id = f"evt_chk_{uuid4().hex[:12]}"
        db.add(
            PaymentEvent(
                id=event_id,
                order_id=order.id,
                event_type="payment.succeeded",
                amount=order.total,
            )
        )
        order.payment_status = PaymentStatus.SUCCEEDED.value
        order.updated_at = datetime.now(UTC)
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    return {
        "order_id": order.id,
        "event_id": event_id,
        "payment_status": PaymentStatus.SUCCEEDED.value,
    }
