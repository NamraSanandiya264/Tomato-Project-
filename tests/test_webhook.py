"""Tests for payment webhook HMAC signature verification and idempotency."""

import hashlib
import hmac
import json
import time
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.config import Settings, get_settings
from app.core.database import close_db, close_redis, get_session_factory, init_db
from app.main import create_app
from app.models.tables import Order, OrderStatusHistory, PaymentEvent, Restaurant, User

WEBHOOK_SECRET = "whsec_aiopen_r2_test"


def _sign_body(raw_body: bytes, timestamp: int, secret: str = WEBHOOK_SECRET) -> str:
    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


@pytest.mark.asyncio
async def test_payment_webhook_signature_and_idempotency() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        WEBHOOK_SECRET=WEBHOOK_SECRET,
        WEBHOOK_TOLERANCE_SECONDS=300,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    event_ids: list[str] = []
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
            rest_token = actors["restaurants"][0]["token"]
            cust_id = actors["customers"][0]["id"]
            cust_token = actors["customers"][0]["token"]
            user_ids.extend([rest_id, cust_id])
            restaurant_ids.append(rest_id)

            ord_resp = await client.post(
                "/api/orders",
                json={
                    "restaurant_id": rest_id,
                    "items": [{"name": "Masala Dosa", "qty": 1, "price": 250}],
                    "total": 250,
                    "delivery_location": {"lat": 12.9750, "lng": 77.6000},
                },
                headers={
                    "Authorization": f"Bearer {cust_token}",
                    "Idempotency-Key": f"wh-ord-{uuid4().hex}",
                },
            )
            assert ord_resp.status_code == 201
            order_id = ord_resp.json()["id"]
            order_ids.append(order_id)

            evt_id = f"evt_test_{uuid4().hex[:12]}"
            event_ids.append(evt_id)
            payload_obj = {
                "id": evt_id,
                "type": "payment.succeeded",
                "data": {"order_id": order_id, "amount": 250},
            }
            raw_body = json.dumps(payload_obj).encode("utf-8")
            now_ts = int(time.time())

            # 1. Forged signature -> 401 UNAUTHORIZED
            forged_resp = await client.post(
                "/api/payments/webhook",
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": f"t={now_ts},v1={'0' * 64}",
                },
            )
            assert forged_resp.status_code == 401
            assert forged_resp.json()["error"]["code"] == "UNAUTHORIZED"

            # 2. Tampered raw body with original signature -> 401 UNAUTHORIZED
            valid_sig = _sign_body(raw_body, now_ts)
            tampered_body = json.dumps(
                {
                    "id": evt_id,
                    "type": "payment.succeeded",
                    "data": {"order_id": order_id, "amount": 1},
                }
            ).encode("utf-8")
            tampered_resp = await client.post(
                "/api/payments/webhook",
                content=tampered_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": valid_sig,
                },
            )
            assert tampered_resp.status_code == 401
            assert tampered_resp.json()["error"]["code"] == "UNAUTHORIZED"

            # 3. Stale timestamp (> 300s old) -> 401 UNAUTHORIZED
            stale_ts = now_ts - 301
            stale_resp = await client.post(
                "/api/payments/webhook",
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": _sign_body(raw_body, stale_ts),
                },
            )
            assert stale_resp.status_code == 401
            assert stale_resp.json()["error"]["code"] == "UNAUTHORIZED"

            # 4. Valid signed webhook -> 200 OK, marks payment SUCCEEDED, unblocks ACCEPTED
            ok_resp = await client.post(
                "/api/payments/webhook",
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": _sign_body(raw_body, now_ts),
                },
            )
            assert ok_resp.status_code == 200
            assert ok_resp.json() == {
                "received": True,
                "event_id": evt_id,
                "order_id": order_id,
            }

            get_ord = await client.get(
                f"/api/orders/{order_id}",
                headers={"Authorization": f"Bearer {cust_token}"},
            )
            assert get_ord.status_code == 200
            assert get_ord.json()["payment_status"] == "SUCCEEDED"

            acc_resp = await client.post(
                f"/api/orders/{order_id}/status",
                json={"status": "ACCEPTED"},
                headers={"Authorization": f"Bearer {rest_token}"},
            )
            assert acc_resp.status_code == 200
            assert acc_resp.json()["status"] == "ACCEPTED"

            # 5. Replayed webhook (same id) -> 200 already_processed without mutating state
            replay_resp = await client.post(
                "/api/payments/webhook",
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": _sign_body(raw_body, int(time.time())),
                },
            )
            assert replay_resp.status_code == 200
            assert replay_resp.json() == {"status": "already_processed"}

            get_ord_after = await client.get(
                f"/api/orders/{order_id}",
                headers={"Authorization": f"Bearer {cust_token}"},
            )
            assert get_ord_after.status_code == 200
            assert get_ord_after.json()["status"] == "ACCEPTED"
            assert get_ord_after.json()["payment_status"] == "SUCCEEDED"
    finally:
        sf = get_session_factory()
        async with sf() as db:
            if event_ids:
                await db.execute(delete(PaymentEvent).where(PaymentEvent.id.in_(event_ids)))
            if order_ids:
                await db.execute(delete(OrderStatusHistory).where(OrderStatusHistory.order_id.in_(order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(order_ids)))
            if restaurant_ids:
                await db.execute(delete(Restaurant).where(Restaurant.id.in_(restaurant_ids)))
            if user_ids:
                await db.execute(delete(User).where(User.id.in_(user_ids)))
            await db.commit()
        await close_redis()
        await close_db()


@pytest.mark.asyncio
async def test_payment_webhook_rejects_mismatched_amount_and_allows_retry() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        WEBHOOK_SECRET=WEBHOOK_SECRET,
        WEBHOOK_TOLERANCE_SECONDS=300,
        RATE_LIMIT_PER_MIN=10000,
    )

    order_ids: list[str] = []
    event_ids: list[str] = []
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
            user_ids.extend([rest_id, cust_id])
            restaurant_ids.append(rest_id)

            ord_resp = await client.post(
                "/api/orders",
                json={
                    "restaurant_id": rest_id,
                    "items": [{"name": "Family Combo", "qty": 1, "price": 500}],
                    "total": 500,
                    "delivery_location": {"lat": 12.9750, "lng": 77.6000},
                },
                headers={
                    "Authorization": f"Bearer {cust_token}",
                    "Idempotency-Key": f"wh-amt-{uuid4().hex}",
                },
            )
            assert ord_resp.status_code == 201
            order_id = ord_resp.json()["id"]
            order_ids.append(order_id)

            evt_id = f"evt_mismatch_{uuid4().hex[:12]}"
            event_ids.append(evt_id)
            now_ts = int(time.time())

            bad_body = json.dumps(
                {
                    "id": evt_id,
                    "type": "payment.succeeded",
                    "data": {"order_id": order_id, "amount": 1.00},
                }
            ).encode("utf-8")
            bad_resp = await client.post(
                "/api/payments/webhook",
                content=bad_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": _sign_body(bad_body, now_ts),
                },
            )
            assert bad_resp.status_code == 400
            assert bad_resp.json()["error"]["code"] == "VALIDATION_ERROR"

            sf = get_session_factory()
            async with sf() as db:
                db_order = await db.get(Order, order_id)
                assert db_order is not None
                assert db_order.payment_status == "PENDING"
                assert await db.get(PaymentEvent, evt_id) is None

            # Legitimate retry with exact order total using same event id must succeed
            good_body = json.dumps(
                {
                    "id": evt_id,
                    "type": "payment.succeeded",
                    "data": {"order_id": order_id, "amount": 500.00},
                }
            ).encode("utf-8")
            good_resp = await client.post(
                "/api/payments/webhook",
                content=good_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": _sign_body(good_body, now_ts),
                },
            )
            assert good_resp.status_code == 200
            async with sf() as db:
                db_order = await db.get(Order, order_id)
                assert db_order is not None
                assert db_order.payment_status == "SUCCEEDED"
    finally:
        sf = get_session_factory()
        async with sf() as db:
            if event_ids:
                await db.execute(delete(PaymentEvent).where(PaymentEvent.id.in_(event_ids)))
            if order_ids:
                await db.execute(delete(OrderStatusHistory).where(OrderStatusHistory.order_id.in_(order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(order_ids)))
            if restaurant_ids:
                await db.execute(delete(Restaurant).where(Restaurant.id.in_(restaurant_ids)))
            if user_ids:
                await db.execute(delete(User).where(User.id.in_(user_ids)))
            await db.commit()
        await close_redis()
        await close_db()
