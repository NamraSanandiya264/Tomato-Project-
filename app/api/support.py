"""AI support route: POST /api/support/ask."""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, status

from app.config import Settings, get_settings
from app.core.database import get_redis, get_session_factory
from app.core.security import UserRole, require_role
from app.schemas.contracts import SupportAskRequest, SupportAskResponse
from app.services import order_service, support_agent

router = APIRouter()


@router.post(
    "/support/ask",
    response_model=SupportAskResponse,
    status_code=status.HTTP_200_OK,
    summary="Answer customer order status and delay questions from live state",
)
async def ask_support(
    payload: SupportAskRequest,
    current_user: dict[str, str] = Depends(
        require_role(UserRole.CUSTOMER, UserRole.ADMIN)
    ),
    redis: aioredis.Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> SupportAskResponse:
    """Verify order ownership/existence in a short DB session and answer via read-only tools."""
    session_factory = get_session_factory()
    async with session_factory() as db:
        await order_service.get_order(
            db=db,
            order_id=payload.order_id,
            current_user=current_user,
        )
    return await support_agent.answer_support_question(
        db=None,
        redis=redis,
        order_id=payload.order_id,
        question=payload.question,
        settings=settings,
    )
