"""Tests for order state machine transitions, idempotency, RBAC, and rate limiting."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, update

from app.config import Settings, get_settings
from app.core.database import (
    close_db,
    close_redis,
    get_redis_client,
    get_session_factory,
    init_db,
)
from app.main import create_app
from app.models.tables import (
    DispatchOffer,
    OfferStatus,
    Order,
    OrderStatusHistory,
    Restaurant,
    Rider,
    User,
)


async def _cleanup_state(order_ids: list[str], user_ids: list[str], restaurant_ids: list[str]) -> None:
    sf = get_session_factory()
    async with sf() as db:
        if order_ids:
            await db.execute(delete(DispatchOffer).where(DispatchOffer.order_id.in_(order_ids)))
            await db.execute(delete(OrderStatusHistory).where(OrderStatusHistory.order_id.in_(order_ids)))
            await db.execute(delete(Order).where(Order.id.in_(order_ids)))
        if restaurant_ids:
            await db.execute(delete(Restaurant).where(Restaurant.id.in_(restaurant_ids)))
        if user_ids:
            await db.execute(delete(Rider).where(Rider.id.in_(user_ids)))
            await db.execute(delete(User).where(User.id.in_(user_ids)))
        await db.commit()


@pytest.mark.asyncio
async def test_order_idempotency_payment_gate_rbac_and_state_machine() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        WEBHOOK_SECRET="whsec_aiopen_r2_test",
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    user_ids: list[str] = []
    restaurant_ids: list[str] = []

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
            rid_id = actors["riders"][0]["id"]
            rest_id = actors["restaurants"][0]["id"]
            rest_token = actors["restaurants"][0]["token"]
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            user_ids.extend([rid_id, rest_id, cust_id])
            restaurant_ids.append(rest_id)

            order_body = {
                "restaurant_id": rest_id,
                "items": [{"name": "Margherita Pizza", "qty": 2, "price": 250}],
                "total": 500,
                "delivery_location": {"lat": 12.9750, "lng": 77.6000},
            }

            # 1. Missing Idempotency-Key -> 400 VALIDATION_ERROR
            missing_key_resp = await client.post(
                "/api/orders",
                json=order_body,
                headers={"Authorization": f"Bearer {cust_token}"},
            )
            assert missing_key_resp.status_code == 400
            err_body = missing_key_resp.json()
            assert err_body["error"]["code"] == "VALIDATION_ERROR"
            assert "message" in err_body["error"]
            assert "details" in err_body["error"]

            # 2. Same Idempotency-Key twice -> 201 then 200 with identical id
            idem_key = f"sm-idem-{uuid4().hex}"
            create_1 = await client.post(
                "/api/orders",
                json=order_body,
                headers={
                    "Authorization": f"Bearer {cust_token}",
                    "Idempotency-Key": idem_key,
                },
            )
            assert create_1.status_code == 201
            order_id = create_1.json()["id"]
            order_ids.append(order_id)
            assert create_1.json()["status"] == "PLACED"
            assert create_1.json()["total"] == 500.0

            create_2 = await client.post(
                "/api/orders",
                json=order_body,
                headers={
                    "Authorization": f"Bearer {cust_token}",
                    "Idempotency-Key": idem_key,
                },
            )
            assert create_2.status_code == 200
            assert create_2.json()["id"] == order_id

            # 3. Illegal transition PLACED -> DELIVERED -> 409 INVALID_STATE_TRANSITION
            illegal_resp = await client.post(
                f"/api/orders/{order_id}/status",
                json={"status": "DELIVERED"},
                headers={"Authorization": f"Bearer {rest_token}"},
            )
            assert illegal_resp.status_code == 409
            assert illegal_resp.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

            # 4. Payment gate: PLACED -> ACCEPTED before payment -> 409 PAYMENT_REQUIRED
            unpaid_resp = await client.post(
                f"/api/orders/{order_id}/status",
                json={"status": "ACCEPTED"},
                headers={"Authorization": f"Bearer {rest_token}"},
            )
            assert unpaid_resp.status_code == 409
            assert unpaid_resp.json()["error"]["code"] == "PAYMENT_REQUIRED"

            # 5. RBAC: customer trying to transition order -> 403 FORBIDDEN
            rbac_resp = await client.post(
                f"/api/orders/{order_id}/status",
                json={"status": "ACCEPTED"},
                headers={"Authorization": f"Bearer {cust_token}"},
            )
            assert rbac_resp.status_code == 403
            assert rbac_resp.json()["error"]["code"] == "FORBIDDEN"

            # Also verify customer trying READY from ACCEPTED -> 403 FORBIDDEN (or 409? Check ACCEPTED->READY RBAC)
            # First simulate payment succeeded & restaurant accepts, then verify customer READY -> 403 FORBIDDEN
            sf = get_session_factory()
            async with sf() as db:
                db_order = await db.get(Order, order_id)
                db_order.payment_status = "SUCCEEDED"
                await db.commit()

            acc_ok = await client.post(
                f"/api/orders/{order_id}/status",
                json={"status": "ACCEPTED"},
                headers={"Authorization": f"Bearer {rest_token}"},
            )
            assert acc_ok.status_code == 200

            cust_ready = await client.post(
                f"/api/orders/{order_id}/status",
                json={"status": "READY"},
                headers={"Authorization": f"Bearer {cust_token}"},
            )
            assert cust_ready.status_code == 403
            assert cust_ready.json()["error"]["code"] == "FORBIDDEN"
    finally:
        await _cleanup_state(order_ids, user_ids, restaurant_ids)
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_rate_limiting_returns_429_and_excludes_docs() -> None:
    await close_redis()
    await close_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(RATE_LIMIT_PER_MIN=2)

    test_ip = f"10.254.{int(time.time()) % 200}.1"
    redis = get_redis_client()
    window = int(time.time() // 60)
    rate_key = f"rate_limit:{test_ip}:{window}"
    await redis.delete(rate_key)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            headers = {"X-Forwarded-For": test_ip}
            r1 = await client.get("/api/orders/ord_missing", headers=headers)
            r2 = await client.get("/api/orders/ord_missing", headers=headers)
            r3 = await client.get("/api/orders/ord_missing", headers=headers)

            assert r1.status_code == 401
            assert r2.status_code == 401
            assert r3.status_code == 429
            assert r3.json()["error"]["code"] == "RATE_LIMITED"

            # /docs and /openapi.json bypass rate limits
            docs_resp = await client.get("/docs", headers=headers)
            assert docs_resp.status_code == 200
    finally:
        await redis.delete(rate_key)
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_concurrent_order_creation_idempotency_race() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    user_ids: list[str] = []
    restaurant_ids: list[str] = []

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
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            restaurant_ids.append(rest_id)
            user_ids.extend([rest_id, cust_id])

            idem_key = f"concurrent-idem-{uuid4().hex}"
            body = {
                "restaurant_id": rest_id,
                "items": [{"name": "Pasta", "qty": 1, "price": 320}],
                "total": 320,
                "delivery_location": {"lat": 12.9750, "lng": 77.6000},
            }
            headers = {
                "Authorization": f"Bearer {cust_token}",
                "Idempotency-Key": idem_key,
            }

            responses = await asyncio.gather(
                *(client.post("/api/orders", json=body, headers=headers) for _ in range(5))
            )
            statuses = [r.status_code for r in responses]
            assert statuses.count(201) == 1, statuses
            assert statuses.count(200) == 4, statuses
            returned_ids = {r.json()["id"] for r in responses}
            assert len(returned_ids) == 1
            order_ids.extend(returned_ids)
    finally:
        await _cleanup_state(order_ids, user_ids, restaurant_ids)
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_cancellation_cleanup_and_sse_streaming() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    user_ids: list[str] = []
    restaurant_ids: list[str] = []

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
            rid_id = actors["riders"][0]["id"]
            rest_id = actors["restaurants"][0]["id"]
            rest_token = actors["restaurants"][0]["token"]
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            restaurant_ids.append(rest_id)
            user_ids.extend([rid_id, rest_id, cust_id])

            ord_resp = await client.post(
                "/api/orders",
                json={
                    "restaurant_id": rest_id,
                    "items": [{"name": "Thali", "qty": 1, "price": 200}],
                    "total": 200,
                    "delivery_location": {"lat": 12.9750, "lng": 77.6000},
                },
                headers={
                    "Authorization": f"Bearer {cust_token}",
                    "Idempotency-Key": f"cancel-sse-{uuid4().hex}",
                },
            )
            assert ord_resp.status_code == 201
            order_id = ord_resp.json()["id"]
            order_ids.append(order_id)

            # Simulate pending offer and assigned rider count before cancellation
            sf = get_session_factory()
            offer_id = f"off_cancel_{uuid4().hex[:12]}"
            async with sf() as db:
                await db.execute(
                    update(Order)
                    .where(Order.id == order_id)
                    .values(payment_status="SUCCEEDED", status="ACCEPTED", assigned_rider_id=rid_id)
                )
                await db.execute(
                    update(Rider)
                    .where(Rider.id == rid_id)
                    .values(active_order_count=1)
                )
                db.add(
                    DispatchOffer(
                        id=offer_id,
                        order_id=order_id,
                        rider_id=rid_id,
                        status=OfferStatus.PENDING.value,
                        expires_at=datetime.now(UTC) + timedelta(seconds=30),
                    )
                )
                await db.commit()

            # Stream SSE while restaurant cancels the order
            lines: list[str] = []

            async def _cancel_soon() -> None:
                await asyncio.sleep(0.15)
                resp = await client.post(
                    f"/api/orders/{order_id}/status",
                    json={"status": "CANCELLED", "reason": "Kitchen closed"},
                    headers={"Authorization": f"Bearer {rest_token}"},
                )
                assert resp.status_code == 200
                assert resp.json()["assigned_rider_id"] is None

            cancel_task = asyncio.create_task(_cancel_soon())
            async with client.stream(
                "GET",
                f"/api/orders/{order_id}/track",
                headers={"Authorization": f"Bearer {cust_token}"},
            ) as stream_resp:
                assert stream_resp.status_code == 200
                assert stream_resp.headers["x-accel-buffering"] == "no"
                async for line in stream_resp.aiter_lines():
                    lines.append(line)
            await cancel_task

            joined = "\n".join(lines)
            assert '"ACCEPTED"' in joined
            assert '"CANCELLED"' in joined

            async with sf() as db:
                db_offer = await db.get(DispatchOffer, offer_id)
                assert db_offer is not None and db_offer.status == OfferStatus.CANCELLED.value
                db_rider = await db.get(Rider, rid_id)
                assert db_rider is not None and db_rider.active_order_count == 0
                db_order = await db.get(Order, order_id)
                assert db_order is not None and db_order.assigned_rider_id is None
    finally:
        await _cleanup_state(order_ids, user_ids, restaurant_ids)
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_create_order_rejects_mismatched_total() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    user_ids: list[str] = []
    restaurant_ids: list[str] = []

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
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            restaurant_ids.append(rest_id)
            user_ids.extend([rest_id, cust_id])

            resp = await client.post(
                "/api/orders",
                json={
                    "restaurant_id": rest_id,
                    "items": [
                        {"name": "Burger", "qty": 2, "price": 150},
                        {"name": "Fries", "qty": 1, "price": 80},
                    ],
                    "total": 100,
                    "delivery_location": {"lat": 12.9750, "lng": 77.6000},
                },
                headers={
                    "Authorization": f"Bearer {cust_token}",
                    "Idempotency-Key": f"mismatch-total-{uuid4().hex}",
                },
            )
            assert resp.status_code == 400
            err = resp.json()["error"]
            assert err["code"] == "VALIDATION_ERROR"
    finally:
        await _cleanup_state(order_ids, user_ids, restaurant_ids)
        await close_redis()
        await close_db()
