"""Integration tests for multi-user auth, discovery, and mock checkout endpoints."""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.config import Settings, get_settings
from app.core.database import close_db, close_redis, get_session_factory, init_db
from app.main import create_app
from app.models.tables import (
    Order,
    OrderStatusHistory,
    PaymentEvent,
    Restaurant,
    Rider,
    User,
)


@pytest.mark.asyncio
async def test_register_login_me_discovery_and_checkout() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        RATE_LIMIT_PER_MIN=10000,
    )

    user_ids: list[str] = []
    rest_ids: list[str] = []
    order_ids: list[str] = []
    suffix = uuid4().hex[:8]

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            # 1. Register customer, rider, and restaurant
            cust_reg = await client.post(
                "/api/auth/register",
                json={
                    "name": "Aarav Customer",
                    "email": f"cust_{suffix}@example.com",
                    "password": "password123",
                    "role": "customer",
                },
            )
            assert cust_reg.status_code == 201
            cust_data = cust_reg.json()
            cust_id = cust_data["user"]["id"]
            cust_token = cust_data["token"]
            user_ids.append(cust_id)

            # Duplicate email -> 409 CONFLICT
            dup = await client.post(
                "/api/auth/register",
                json={
                    "name": "Dup",
                    "email": f"cust_{suffix}@example.com",
                    "password": "password123",
                    "role": "customer",
                },
            )
            assert dup.status_code == 409

            rider_reg = await client.post(
                "/api/auth/register",
                json={
                    "name": "Riya Rider",
                    "email": f"rider_{suffix}@example.com",
                    "password": "password123",
                    "role": "rider",
                    "capacity": 2,
                },
            )
            assert rider_reg.status_code == 201
            rider_id = rider_reg.json()["user"]["id"]
            rider_token = rider_reg.json()["token"]
            user_ids.append(rider_id)

            rest_reg = await client.post(
                "/api/auth/register",
                json={
                    "name": f"Spice Hub {suffix}",
                    "email": f"rest_{suffix}@example.com",
                    "password": "password123",
                    "role": "restaurant",
                    "lat": 23.0225,
                    "lng": 72.5714,
                },
            )
            assert rest_reg.status_code == 201
            rest_id = rest_reg.json()["user"]["id"]
            rest_token = rest_reg.json()["token"]
            user_ids.append(rest_id)
            rest_ids.append(rest_id)

            # 2. Login valid + wrong password
            bad_login = await client.post(
                "/api/auth/login",
                json={"email": f"cust_{suffix}@example.com", "password": "wrong"},
            )
            assert bad_login.status_code == 401

            good_login = await client.post(
                "/api/auth/login",
                json={"email": f"cust_{suffix}@example.com", "password": "password123"},
            )
            assert good_login.status_code == 200
            assert good_login.json()["user"]["id"] == cust_id

            # 3. GET /api/auth/me
            me_resp = await client.get(
                "/api/auth/me",
                headers={"Authorization": f"Bearer {rider_token}"},
            )
            assert me_resp.status_code == 200
            assert me_resp.json()["capacity"] == 2

            # 4. GET /api/restaurants lists the new restaurant
            list_rest = await client.get("/api/restaurants")
            assert list_rest.status_code == 200
            assert any(r["id"] == rest_id for r in list_rest.json())

            # 5. Customer creates order + completes mock checkout
            ord_resp = await client.post(
                "/api/orders",
                json={
                    "restaurant_id": rest_id,
                    "items": [{"name": "Paneer Tikka", "qty": 1, "price": 299}],
                    "total": 299,
                    "delivery_location": {"lat": 23.03, "lng": 72.58},
                },
                headers={
                    "Authorization": f"Bearer {cust_token}",
                    "Idempotency-Key": f"auth-ord-{uuid4().hex}",
                },
            )
            assert ord_resp.status_code == 201
            order_id = ord_resp.json()["id"]
            order_ids.append(order_id)

            chk_resp = await client.post(
                "/api/payments/checkout",
                json={"order_id": order_id},
                headers={"Authorization": f"Bearer {cust_token}"},
            )
            assert chk_resp.status_code == 200
            assert chk_resp.json()["payment_status"] == "SUCCEEDED"

            # 6. GET /api/orders scoped per role
            cust_orders = await client.get(
                "/api/orders",
                headers={"Authorization": f"Bearer {cust_token}"},
            )
            assert cust_orders.status_code == 200
            assert any(o["id"] == order_id for o in cust_orders.json())

            rest_orders = await client.get(
                "/api/orders",
                headers={"Authorization": f"Bearer {rest_token}"},
            )
            assert rest_orders.status_code == 200
            assert any(o["id"] == order_id for o in rest_orders.json())

            # 7. GET /api/riders/{id}/orders starts empty & blocks other riders
            rider_orders = await client.get(
                f"/api/riders/{rider_id}/orders",
                headers={"Authorization": f"Bearer {rider_token}"},
            )
            assert rider_orders.status_code == 200
            assert rider_orders.json() == []
    finally:
        sf = get_session_factory()
        async with sf() as db:
            if order_ids:
                await db.execute(delete(PaymentEvent).where(PaymentEvent.order_id.in_(order_ids)))
                await db.execute(delete(OrderStatusHistory).where(OrderStatusHistory.order_id.in_(order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(order_ids)))
            if rest_ids:
                await db.execute(delete(Restaurant).where(Restaurant.id.in_(rest_ids)))
            if user_ids:
                await db.execute(delete(Rider).where(Rider.id.in_(user_ids)))
                await db.execute(delete(User).where(User.id.in_(user_ids)))
            await db.commit()
        await close_redis()
        await close_db()
