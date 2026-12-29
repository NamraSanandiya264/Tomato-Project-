"""Async SQLAlchemy engine, session factory, and async Redis client."""

from collections.abc import AsyncGenerator

import redis.asyncio as aioredis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

# Canonical Redis keys & channels from docs/architecture.md and AGENTS.md
RIDERS_LOCATIONS_KEY = "riders:locations"
DISPATCH_QUEUE_KEY = "dispatch:queue"


def rider_online_key(rider_id: str) -> str:
    """Return Redis heartbeat key for a rider (60s TTL)."""
    return f"rider:online:{rider_id}"


def order_track_channel(order_id: str) -> str:
    """Return Redis Pub/Sub channel name for live order SSE tracking."""
    return f"order:track:{order_id}"


def order_tried_riders_key(order_id: str) -> str:
    """Return Redis Set key tracking riders already offered an order."""
    return f"order:tried_riders:{order_id}"


def order_tried_reset_key(order_id: str) -> str:
    """Return Redis cooldown lock key for resetting an order's tried riders set."""
    return f"order:tried_reset:{order_id}"


def dispatch_queued_key(order_id: str) -> str:
    """Return Redis deduplication key guarding stuck-order re-enqueueing."""
    return f"dispatch:queued:{order_id}"


class Base(DeclarativeBase):
    """Base declarative class for all PostgreSQL ORM models."""


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_redis_client: aioredis.Redis | None = None


def get_engine() -> AsyncEngine:
    """Return the shared async SQLAlchemy engine, creating it lazily."""
    global _engine
    if _engine is None:
        settings = get_settings()
        db_url = settings.DATABASE_URL.strip()
        if db_url.startswith("postgres://"):
            db_url = db_url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif db_url.startswith("postgresql://"):
            db_url = db_url.replace("postgresql://", "postgresql+asyncpg://", 1)
        _engine = create_async_engine(
            db_url,
            pool_pre_ping=True,
            pool_size=20,
            max_overflow=30,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the shared async session factory, creating it lazily."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async SQLAlchemy session."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


def create_redis_client(url: str | None = None) -> aioredis.Redis:
    """Instantiate an async Redis client with UTF-8 string decoding."""
    resolved_url = url or get_settings().REDIS_URL
    return aioredis.from_url(
        resolved_url,
        decode_responses=True,
        max_connections=1000,
    )


def get_redis_client() -> aioredis.Redis:
    """Return the shared async Redis client, creating it lazily."""
    global _redis_client
    if _redis_client is None:
        _redis_client = create_redis_client()
    return _redis_client


async def get_redis() -> aioredis.Redis:
    """FastAPI dependency returning the shared async Redis client."""
    return get_redis_client()


async def init_db() -> None:
    """Create PostgreSQL tables and partial indexes idempotently on startup."""
    import app.models.tables  # noqa: F401

    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_one_pending_offer_per_order
                ON dispatch_offers (order_id)
                WHERE status = 'PENDING'
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS idx_orders_status_assigned_rider
                ON orders (status, assigned_rider_id)
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS idx_orders_assigned_rider
                ON orders (assigned_rider_id)
                """
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS name VARCHAR(120)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(255)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email
                ON users (email)
                WHERE email IS NOT NULL
                """
            )
        )


async def close_db() -> None:
    """Dispose the shared SQLAlchemy async engine and clear cached factory."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


async def close_redis() -> None:
    """Close the shared async Redis client."""
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
    _redis_client = None
