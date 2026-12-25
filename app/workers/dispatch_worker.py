"""Background asyncio worker consuming dispatch:queue and sweeping 30s expired offers."""

import asyncio
import logging
import signal
from datetime import UTC, datetime

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import (
    DISPATCH_QUEUE_KEY,
    close_db,
    close_redis,
    get_redis_client,
    get_session_factory,
    init_db,
)
from app.models.tables import DispatchOffer, OfferStatus, Order, OrderStatus
from app.services.dispatch_service import (
    create_offer_for_order,
    expire_overdue_offers,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("dispatch_worker")

RETRY_BACKOFF_SECONDS = 3.0
SWEEP_INTERVAL_SECONDS = 2.0


async def _should_retry_order(db: AsyncSession, order_id: str) -> bool:
    """Return True when an order is still READY, unassigned, and has no active offer."""
    order = await db.get(Order, order_id)
    if (
        order is None
        or order.status != OrderStatus.READY.value
        or order.assigned_rider_id is not None
    ):
        return False

    active_offer = (
        await db.execute(
            select(DispatchOffer.id).where(
                DispatchOffer.order_id == order_id,
                DispatchOffer.status == OfferStatus.PENDING.value,
                DispatchOffer.expires_at > datetime.now(UTC),
            )
        )
    ).scalar_one_or_none()
    return active_offer is None


async def _requeue_after_backoff(
    redis: aioredis.Redis,
    order_id: str,
    stop_event: asyncio.Event,
    delay: float = RETRY_BACKOFF_SECONDS,
) -> None:
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=delay)
    except TimeoutError:
        pass
    except asyncio.CancelledError:
        await redis.rpush(DISPATCH_QUEUE_KEY, order_id)
        raise
    await redis.rpush(DISPATCH_QUEUE_KEY, order_id)


async def recover_unassigned_ready_orders(
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    redis: aioredis.Redis | None = None,
) -> int:
    """Re-enqueue READY unassigned orders lacking an active PENDING offer on startup."""
    sf = session_factory or get_session_factory()
    r = redis or get_redis_client()
    now = datetime.now(UTC)

    queued = set(await r.lrange(DISPATCH_QUEUE_KEY, 0, -1))
    async with sf() as db:
        ready_ids = list(
            (
                await db.execute(
                    select(Order.id).where(
                        Order.status == OrderStatus.READY.value,
                        Order.assigned_rider_id.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not ready_ids:
            return 0

        active_offer_order_ids = set(
            (
                await db.execute(
                    select(DispatchOffer.order_id).where(
                        DispatchOffer.order_id.in_(ready_ids),
                        DispatchOffer.status == OfferStatus.PENDING.value,
                        DispatchOffer.expires_at > now,
                    )
                )
            )
            .scalars()
            .all()
        )

    recovered = 0
    for oid in ready_ids:
        if oid not in queued and oid not in active_offer_order_ids:
            await r.rpush(DISPATCH_QUEUE_KEY, oid)
            recovered += 1
    return recovered


async def consume_dispatch_queue(
    stop_event: asyncio.Event,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    redis: aioredis.Redis | None = None,
) -> None:
    """Continuously pop `order_id`s from `dispatch:queue` and create rider offers."""
    sf = session_factory or get_session_factory()
    r = redis or get_redis_client()
    retry_tasks: set[asyncio.Task[None]] = set()

    try:
        while not stop_event.is_set():
            try:
                item = await r.blpop(DISPATCH_QUEUE_KEY, timeout=1)
                if item is None:
                    continue
                _, raw_order_id = item
                order_id = str(raw_order_id)

                async with sf() as db:
                    offer = await create_offer_for_order(db, r, order_id)
                    if offer is not None:
                        logger.info(
                            "Created offer %s for order %s -> rider %s",
                            offer.id,
                            offer.order_id,
                            offer.rider_id,
                        )
                    else:
                        retry = await _should_retry_order(db, order_id)
                        if retry:
                            logger.info(
                                "No eligible rider currently available for order %s; retrying in %.1fs",
                                order_id,
                                RETRY_BACKOFF_SECONDS,
                            )
                            task = asyncio.create_task(
                                _requeue_after_backoff(r, order_id, stop_event)
                            )
                            retry_tasks.add(task)
                            task.add_done_callback(retry_tasks.discard)
                        else:
                            logger.debug(
                                "Skipped dispatch for order %s (not READY, already assigned, or active offer exists)",
                                order_id,
                            )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Error while consuming dispatch queue")
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=1.0)
                except TimeoutError:
                    pass
    finally:
        for task in list(retry_tasks):
            task.cancel()
        if retry_tasks:
            await asyncio.gather(*retry_tasks, return_exceptions=True)


async def sweep_expired_offers(
    stop_event: asyncio.Event,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    redis: aioredis.Redis | None = None,
) -> None:
    """Periodically expire overdue 30s offers and re-enqueue unassigned orders."""
    sf = session_factory or get_session_factory()
    r = redis or get_redis_client()

    while not stop_event.is_set():
        try:
            async with sf() as db:
                expired_count = await expire_overdue_offers(db, r)
            if expired_count > 0:
                logger.info(
                    "Expired %d overdue dispatch offer(s) and re-queued unassigned orders",
                    expired_count,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Error while sweeping expired dispatch offers")

        try:
            await asyncio.wait_for(
                stop_event.wait(),
                timeout=SWEEP_INTERVAL_SECONDS,
            )
        except TimeoutError:
            pass


async def run_worker() -> None:
    """Run dispatch consumer and expiration sweeper until SIGINT/SIGTERM."""
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    logger.info("Starting Tomato Live dispatch worker")
    try:
        await init_db()
        recovered = await recover_unassigned_ready_orders()
        if recovered > 0:
            logger.info("Recovered %d unassigned READY order(s) into dispatch queue", recovered)
        await asyncio.gather(
            consume_dispatch_queue(stop_event),
            sweep_expired_offers(stop_event),
        )
    finally:
        logger.info("Shutting down Tomato Live dispatch worker")
        await close_redis()
        await close_db()


def main() -> None:
    """Entrypoint for `python -m app.workers.dispatch_worker`."""
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
