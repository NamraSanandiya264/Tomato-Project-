"""Public restaurant discovery route: GET /api/restaurants."""

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.tables import Restaurant
from app.schemas.contracts import RestaurantSummary

router = APIRouter()


@router.get(
    "/restaurants",
    response_model=list[RestaurantSummary],
    status_code=status.HTTP_200_OK,
    summary="List available restaurants for customer browsing",
)
async def list_restaurants(
    db: AsyncSession = Depends(get_db),
) -> list[RestaurantSummary]:
    """Return all registered and seeded restaurants."""
    rows = (
        await db.execute(select(Restaurant).order_by(Restaurant.name.asc(), Restaurant.id.asc()))
    ).scalars().all()
    return [
        RestaurantSummary(id=r.id, name=r.name, lat=r.lat, lng=r.lng)
        for r in rows
    ]
