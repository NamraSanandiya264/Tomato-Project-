"""Payment webhook route: POST /api/payments/webhook."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import NotFoundError, UnauthorizedError, ValidationError
from app.core.security import verify_webhook_signature
from app.models.tables import Order, PaymentEvent, PaymentStatus
from app.schemas.contracts import PaymentWebhookPayload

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
