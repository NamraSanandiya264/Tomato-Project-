"""G1: Integration tests for parallel dispatch and rider capacity race conditions."""

import asyncio
import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError

from app.config import Settings, get_settings
from app.core.database import (
    DISPATCH_QUEUE_KEY,
    RIDERS_LOCATIONS_KEY,
    close_db,
    close_redis,
    dispatch_queued_key,
    get_redis_client,
    get_session_factory,
    init_db,
    order_tried_reset_key,
    order_tried_riders_key,
    rider_online_key,
)
from app.main import create_app
from app.models.tables import (
    DispatchOffer,
    OfferStatus,
    Order,
    OrderStatusHistory,
    PaymentEvent,
    Restaurant,
    Rider,
    User,
)
from app.services.dispatch_service import (
    create_offer_for_order,
    expire_overdue_offers,
)
from app.services.location_service import find_nearest_online_riders

WEBHOOK_SECRET = "whsec_aiopen_r2_test"


async def _create_ready_order(
    client: AsyncClient,
    cust_token: str,
    rest_id: str,
    rest_token: str,
) -> tuple[str, str]:
    ord_resp = await client.post(
        "/api/orders",
        json={
            "restaurant_id": rest_id,
            "items": [{"name": "Biryani", "qty": 1, "price": 300}],
            "total": 300,
            "delivery_location": {"lat": 12.9760, "lng": 77.5990},
        },
        headers={
            "Authorization": f"Bearer {cust_token}",
            "Idempotency-Key": f"race-ord-{uuid4().hex}",
        },
    )
    assert ord_resp.status_code == 201
    order_id = ord_resp.json()["id"]

    evt_id = f"evt_race_{uuid4().hex[:12]}"
    raw_body = json.dumps(
        {
            "id": evt_id,
            "type": "payment.succeeded",
            "data": {"order_id": order_id, "amount": 300},
        }
    ).encode("utf-8")
    ts = int(time.time())
    sig = hmac.new(
        WEBHOOK_SECRET.encode("utf-8"),
        f"{ts}.".encode("utf-8") + raw_body,
        hashlib.sha256,
    ).hexdigest()
    wh_resp = await client.post(
        "/api/payments/webhook",
        content=raw_body,
        headers={"Content-Type": "application/json", "X-Signature": f"t={ts},v1={sig}"},
    )
    assert wh_resp.status_code == 200

    assert (
        await client.post(
            f"/api/orders/{order_id}/status",
            json={"status": "ACCEPTED"},
            headers={"Authorization": f"Bearer {rest_token}"},
        )
    ).status_code == 200

    # Move to READY directly in DB so an externally running dispatch_worker
    # does not consume the test order from dispatch:queue before assertions run.
    sf = get_session_factory()
    async with sf() as db:
        await db.execute(
            update(Order)
            .where(Order.id == order_id)
            .values(status="READY")
        )
        await db.commit()

    return order_id, evt_id


async def _cleanup_race_state(
    order_ids: list[str],
    event_ids: list[str],
    rider_ids: list[str],
    restaurant_ids: list[str],
    user_ids: list[str],
) -> None:
    sf = get_session_factory()
    redis = get_redis_client()
    async with sf() as db:
        if event_ids:
            await db.execute(delete(PaymentEvent).where(PaymentEvent.id.in_(event_ids)))
        if order_ids:
            await db.execute(delete(DispatchOffer).where(DispatchOffer.order_id.in_(order_ids)))
            await db.execute(delete(OrderStatusHistory).where(OrderStatusHistory.order_id.in_(order_ids)))
            await db.execute(delete(Order).where(Order.id.in_(order_ids)))
        if rider_ids:
            await db.execute(delete(Rider).where(Rider.id.in_(rider_ids)))
        if restaurant_ids:
            await db.execute(delete(Restaurant).where(Restaurant.id.in_(restaurant_ids)))
        if user_ids:
            await db.execute(delete(User).where(User.id.in_(user_ids)))
        await db.commit()

    if rider_ids:
        await redis.zrem(RIDERS_LOCATIONS_KEY, *rider_ids)
        await redis.delete(*(rider_online_key(rid) for rid in rider_ids))
    if order_ids:
        await redis.delete(
            *(order_tried_riders_key(oid) for oid in order_ids),
            *(order_tried_reset_key(oid) for oid in order_ids),
            *(dispatch_queued_key(oid) for oid in order_ids),
        )
        for oid in order_ids:
            await redis.lrem(DISPATCH_QUEUE_KEY, 0, oid)


@pytest.mark.asyncio
async def test_zero_double_assignment_under_concurrent_accepts() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        WEBHOOK_SECRET=WEBHOOK_SECRET,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    event_ids: list[str] = []
    rider_ids: list[str] = []
    restaurant_ids: list[str] = []
    user_ids: list[str] = []

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            eval_resp = await client.post(
                "/api/eval/actors",
                json={
                    "riders": 5,
                    "restaurants": 1,
                    "customers": 1,
                    "near": {"lat": 12.9716, "lng": 77.5946},
                    "rider_capacity": 2,
                },
            )
            assert eval_resp.status_code == 201
            actors = eval_resp.json()
            riders = actors["riders"]
            rider_ids.extend(r["id"] for r in riders)
            rest_id = actors["restaurants"][0]["id"]
            rest_token = actors["restaurants"][0]["token"]
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            restaurant_ids.append(rest_id)
            user_ids.extend([*rider_ids, rest_id, cust_id])

            order_id, evt_id = await _create_ready_order(client, cust_token, rest_id, rest_token)
            order_ids.append(order_id)
            event_ids.append(evt_id)

            # Optimization 3: partial unique index prevents 2 simultaneous PENDING offers
            sf = get_session_factory()
            expires = datetime.now(UTC) + timedelta(seconds=30)
            live_offer_id = f"off_race_{uuid4().hex[:12]}"
            async with sf() as db:
                db.add(
                    DispatchOffer(
                        id=live_offer_id,
                        order_id=order_id,
                        rider_id=riders[0]["id"],
                        status=OfferStatus.PENDING.value,
                        expires_at=expires,
                    )
                )
                await db.commit()

            async with sf() as db:
                db.add(
                    DispatchOffer(
                        id=f"off_dup_{uuid4().hex[:12]}",
                        order_id=order_id,
                        rider_id=riders[1]["id"],
                        status=OfferStatus.PENDING.value,
                        expires_at=expires,
                    )
                )
                with pytest.raises(IntegrityError):
                    await db.commit()
                await db.rollback()

            # Fire 5 concurrent acceptances on the live PENDING offer
            responses = await asyncio.gather(
                *(
                    client.post(
                        f"/api/riders/{riders[0]['id']}/offers/{live_offer_id}/accept",
                        headers={"Authorization": f"Bearer {riders[0]['token']}"},
                    )
                    for _ in range(5)
                )
            )

            statuses = [resp.status_code for resp in responses]
            assert statuses.count(200) == 1, statuses
            assert statuses.count(409) == 4, statuses

            winner_resp = next(resp for resp in responses if resp.status_code == 200)
            winner_rider_id = winner_resp.json()["rider_id"]

            async with sf() as db:
                db_order = await db.get(Order, order_id)
                assert db_order is not None
                assert db_order.assigned_rider_id == winner_rider_id

                winner_rider = await db.get(Rider, winner_rider_id)
                assert winner_rider is not None
                assert winner_rider.active_order_count == 1
    finally:
        await _cleanup_race_state(order_ids, event_ids, rider_ids, restaurant_ids, user_ids)
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_strict_rider_capacity_enforcement_under_concurrent_accepts() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        WEBHOOK_SECRET=WEBHOOK_SECRET,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    event_ids: list[str] = []
    rider_ids: list[str] = []
    restaurant_ids: list[str] = []
    user_ids: list[str] = []

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            eval_resp = await client.post(
                "/api/eval/actors",
                json={
                    "riders": 1,
                    "restaurants": 1,
                    "customers": 1,
                    "near": {"lat": 12.9716, "lng": 77.5946},
                    "rider_capacity": 2,
                },
            )
            assert eval_resp.status_code == 201
            actors = eval_resp.json()
            rider_id = actors["riders"][0]["id"]
            rider_token = actors["riders"][0]["token"]
            rest_id = actors["restaurants"][0]["id"]
            rest_token = actors["restaurants"][0]["token"]
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            rider_ids.append(rider_id)
            restaurant_ids.append(rest_id)
            user_ids.extend([rider_id, rest_id, cust_id])

            for _ in range(3):
                oid, eid = await _create_ready_order(client, cust_token, rest_id, rest_token)
                order_ids.append(oid)
                event_ids.append(eid)

            sf = get_session_factory()
            offer_ids: list[str] = []
            async with sf() as db:
                expires = datetime.now(UTC) + timedelta(seconds=30)
                for oid in order_ids:
                    off_id = f"off_cap_{uuid4().hex[:12]}"
                    offer_ids.append(off_id)
                    db.add(
                        DispatchOffer(
                            id=off_id,
                            order_id=oid,
                            rider_id=rider_id,
                            status=OfferStatus.PENDING.value,
                            expires_at=expires,
                        )
                    )
                await db.commit()

            responses = await asyncio.gather(
                *(
                    client.post(
                        f"/api/riders/{rider_id}/offers/{off_id}/accept",
                        headers={"Authorization": f"Bearer {rider_token}"},
                    )
                    for off_id in offer_ids
                )
            )

            statuses = [resp.status_code for resp in responses]
            assert statuses.count(200) == 2, statuses
            assert statuses.count(409) == 1, statuses
            rejected = next(resp for resp in responses if resp.status_code == 409)
            assert rejected.json()["error"]["code"] == "RIDER_CAPACITY_EXCEEDED"

            async with sf() as db:
                db_rider = await db.get(Rider, rider_id)
                assert db_rider is not None
                assert db_rider.active_order_count == 2
    finally:
        await _cleanup_race_state(order_ids, event_ids, rider_ids, restaurant_ids, user_ids)
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_offline_detection_and_offer_timeout_fallback() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        WEBHOOK_SECRET=WEBHOOK_SECRET,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    event_ids: list[str] = []
    rider_ids: list[str] = []
    restaurant_ids: list[str] = []
    user_ids: list[str] = []

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            eval_resp = await client.post(
                "/api/eval/actors",
                json={
                    "riders": 2,
                    "restaurants": 1,
                    "customers": 1,
                    "near": {"lat": 12.9716, "lng": 77.5946},
                    "rider_capacity": 2,
                },
            )
            assert eval_resp.status_code == 201
            actors = eval_resp.json()
            rid_offline = actors["riders"][0]["id"]
            rid_online = actors["riders"][1]["id"]
            rid_online_tok = actors["riders"][1]["token"]
            rest_id = actors["restaurants"][0]["id"]
            rest_token = actors["restaurants"][0]["token"]
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            rider_ids.extend([rid_offline, rid_online])
            restaurant_ids.append(rest_id)
            user_ids.extend([rid_offline, rid_online, rest_id, cust_id])

            redis = get_redis_client()
            # Place rid_offline in GEO right at restaurant WITHOUT a heartbeat key
            await redis.geoadd(RIDERS_LOCATIONS_KEY, [77.5946, 12.9716, rid_offline])
            await redis.delete(rider_online_key(rid_offline))

            # Place rid_online via location endpoint (sets GEO + 60s heartbeat)
            assert (
                await client.post(
                    f"/api/riders/{rid_online}/location",
                    json={"lat": 12.9720, "lng": 77.5950},
                    headers={"Authorization": f"Bearer {rid_online_tok}"},
                )
            ).status_code == 200

            nearest = await find_nearest_online_riders(redis, 12.9716, 77.5946)
            assert rid_offline not in nearest
            assert rid_online in nearest

            order_id, evt_id = await _create_ready_order(client, cust_token, rest_id, rest_token)
            order_ids.append(order_id)
            event_ids.append(evt_id)

            # Dispatch creates offer for rid_online (skipping rid_offline)
            sf = get_session_factory()
            async with sf() as db:
                offer = await create_offer_for_order(db, redis, order_id)
                assert offer is not None
                assert offer.rider_id == rid_online

                # Simulate 30s timeout expiration
                await db.execute(
                    update(DispatchOffer)
                    .where(DispatchOffer.id == offer.id)
                    .values(expires_at=datetime.now(UTC) - timedelta(seconds=5))
                )
                await db.commit()

            class _RedisSpy:
                def __init__(self, inner):
                    self._inner = inner
                    self.pushed: list[tuple[str, str]] = []

                async def rpush(self, key: str, value: str):
                    self.pushed.append((key, value))
                    return await self._inner.rpush(key, value)

                def __getattr__(self, name: str):
                    return getattr(self._inner, name)

            spy_redis = _RedisSpy(redis)
            async with sf() as db:
                expired_count = await expire_overdue_offers(db, spy_redis)
                assert expired_count >= 1

                expired_offer = await db.get(DispatchOffer, offer.id)
                assert expired_offer is not None
                assert expired_offer.status == OfferStatus.EXPIRED.value

            assert (DISPATCH_QUEUE_KEY, order_id) in spy_redis.pushed

            # Now rid_online is in tried_riders; the next call resets tried_riders under 30s cooldown
            async with sf() as db:
                second_offer = await create_offer_for_order(db, redis, order_id)
                assert second_offer is None
            assert await redis.exists(order_tried_reset_key(order_id)) == 1
            assert await redis.scard(order_tried_riders_key(order_id)) == 0
    finally:
        await _cleanup_race_state(order_ids, event_ids, rider_ids, restaurant_ids, user_ids)
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_pending_offers_count_toward_rider_capacity() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        WEBHOOK_SECRET=WEBHOOK_SECRET,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    event_ids: list[str] = []
    rider_ids: list[str] = []
    restaurant_ids: list[str] = []
    user_ids: list[str] = []

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            eval_resp = await client.post(
                "/api/eval/actors",
                json={
                    "riders": 2,
                    "restaurants": 1,
                    "customers": 1,
                    "near": {"lat": 12.9716, "lng": 77.5946},
                    "rider_capacity": 2,
                },
            )
            assert eval_resp.status_code == 201
            actors = eval_resp.json()
            rid_busy = actors["riders"][0]["id"]
            rid_busy_tok = actors["riders"][0]["token"]
            rid_free = actors["riders"][1]["id"]
            rid_free_tok = actors["riders"][1]["token"]
            rest_id = actors["restaurants"][0]["id"]
            rest_token = actors["restaurants"][0]["token"]
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            rider_ids.extend([rid_busy, rid_free])
            restaurant_ids.append(rest_id)
            user_ids.extend([rid_busy, rid_free, rest_id, cust_id])

            # rid_busy is closer to restaurant than rid_free
            assert (
                await client.post(
                    f"/api/riders/{rid_busy}/location",
                    json={"lat": 12.9717, "lng": 77.5947},
                    headers={"Authorization": f"Bearer {rid_busy_tok}"},
                )
            ).status_code == 200
            assert (
                await client.post(
                    f"/api/riders/{rid_free}/location",
                    json={"lat": 12.9750, "lng": 77.5980},
                    headers={"Authorization": f"Bearer {rid_free_tok}"},
                )
            ).status_code == 200

            oid1, eid1 = await _create_ready_order(client, cust_token, rest_id, rest_token)
            oid2, eid2 = await _create_ready_order(client, cust_token, rest_id, rest_token)
            order_ids.extend([oid1, oid2])
            event_ids.extend([eid1, eid2])

            sf = get_session_factory()
            redis = get_redis_client()

            # Give rid_busy 1 active order + 1 unexpired PENDING offer (1 + 1 == capacity 2)
            async with sf() as db:
                await db.execute(
                    update(Rider)
                    .where(Rider.id == rid_busy)
                    .values(active_order_count=1)
                )
                await db.commit()

            async with sf() as db:
                off1 = await create_offer_for_order(db, redis, oid1)
                assert off1 is not None
                assert off1.rider_id == rid_busy

            # Second READY order must skip rid_busy (1 active + 1 pending == 2) and pick rid_free
            async with sf() as db:
                off2 = await create_offer_for_order(db, redis, oid2)
                assert off2 is not None
                assert off2.rider_id == rid_free
    finally:
        await _cleanup_race_state(order_ids, event_ids, rider_ids, restaurant_ids, user_ids)
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_stuck_order_recovery_enqueues_with_dedup() -> None:
    from app.workers.dispatch_worker import recover_stuck_orders

    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        WEBHOOK_SECRET=WEBHOOK_SECRET,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    event_ids: list[str] = []
    rider_ids: list[str] = []
    restaurant_ids: list[str] = []
    user_ids: list[str] = []

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            eval_resp = await client.post(
                "/api/eval/actors",
                json={
                    "riders": 0,
                    "restaurants": 1,
                    "customers": 1,
                    "near": {"lat": 12.9716, "lng": 77.5946},
                },
            )
            assert eval_resp.status_code == 201
            actors = eval_resp.json()
            rest_id = actors["restaurants"][0]["id"]
            rest_token = actors["restaurants"][0]["token"]
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            restaurant_ids.append(rest_id)
            user_ids.extend([rest_id, cust_id])

            oid, eid = await _create_ready_order(client, cust_token, rest_id, rest_token)
            order_ids.append(oid)
            event_ids.append(eid)

            sf = get_session_factory()
            redis = get_redis_client()
            async with sf() as db:
                await db.execute(
                    update(Order)
                    .where(Order.id == oid)
                    .values(updated_at=datetime.now(UTC) - timedelta(days=365))
                )
                await db.commit()

            class _SpyRedis:
                def __init__(self, inner):
                    self._inner = inner
                    self.pushed: list[str] = []

                async def rpush(self, key: str, val: str):
                    if key == DISPATCH_QUEUE_KEY:
                        self.pushed.append(val)
                    return await self._inner.rpush(key, val)

                def __getattr__(self, name: str):
                    return getattr(self._inner, name)

            spy_redis = _SpyRedis(redis)
            stop_event = asyncio.Event()

            async def _run_once() -> None:
                task = asyncio.create_task(recover_stuck_orders(stop_event, sf, spy_redis))
                await asyncio.sleep(0.2)
                stop_event.set()
                await task

            await _run_once()
            assert spy_redis.pushed.count(oid) == 1
            assert await redis.exists(dispatch_queued_key(oid)) == 1

            # Running a second recovery pass within 15s must not push duplicate
            stop_event2 = asyncio.Event()
            task2 = asyncio.create_task(recover_stuck_orders(stop_event2, sf, spy_redis))
            await asyncio.sleep(0.2)
            stop_event2.set()
            await task2
            assert spy_redis.pushed.count(oid) == 1
    finally:
        await _cleanup_race_state(order_ids, event_ids, rider_ids, restaurant_ids, user_ids)
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_find_nearest_online_riders_not_crowded_out_by_offline_riders() -> None:
    await close_redis()
    await close_db()

    redis = get_redis_client()
    offline_riders = [f"rid_offline_crowd_{uuid4().hex[:8]}_{i}" for i in range(25)]
    online_rider = f"rid_online_far_{uuid4().hex[:8]}"
    all_riders = [*offline_riders, online_rider]

    try:
        # Place 25 offline riders right at the restaurant (no online heartbeat key)
        for i, rid in enumerate(offline_riders):
            await redis.geoadd(
                RIDERS_LOCATIONS_KEY,
                [77.5946 + (i * 0.0001), 12.9716 + (i * 0.0001), rid],
            )
            await redis.delete(rider_online_key(rid))

        # Place 1 online rider slightly further away (~1.5 km) within default 10 km radius
        await redis.geoadd(RIDERS_LOCATIONS_KEY, [77.6050, 12.9800, online_rider])
        await redis.set(rider_online_key(online_rider), "1", ex=60)

        nearest = await find_nearest_online_riders(redis, 12.9716, 77.5946)
        assert online_rider in nearest
        for rid in offline_riders:
            assert rid not in nearest
    finally:
        await redis.zrem(RIDERS_LOCATIONS_KEY, *all_riders)
        await redis.delete(*(rider_online_key(rid) for rid in all_riders))
        await close_redis()
        await close_db()
