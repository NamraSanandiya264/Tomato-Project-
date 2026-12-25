"""Integration tests for concurrent SSE order tracking streams."""

import asyncio
import socket
from uuid import uuid4

import pytest
import uvicorn
from httpx import AsyncClient, Limits
from sqlalchemy import delete

from app.config import Settings, get_settings
from app.core.database import close_db, close_redis, get_session_factory, init_db
from app.main import create_app
from app.models.tables import Order, OrderStatusHistory, Restaurant, User


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.mark.asyncio
async def test_120_concurrent_sse_tracking_connections() -> None:
    await close_redis()
    await close_db()
    await init_db()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ENABLE_EVAL_HOOKS=True,
        RATE_LIMIT_PER_MIN=10000,
    )

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())

    while not server.started:
        await asyncio.sleep(0.05)

    order_ids: list[str] = []
    user_ids: list[str] = []
    restaurant_ids: list[str] = []

    try:
        async with AsyncClient(
            base_url=base_url,
            timeout=30.0,
            limits=Limits(max_connections=200, max_keepalive_connections=200),
        ) as client:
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

            ord_resp = await client.post(
                "/api/orders",
                json={
                    "restaurant_id": rest_id,
                    "items": [{"name": "Biryani", "qty": 1, "price": 300}],
                    "total": 300,
                    "delivery_location": {"lat": 12.9750, "lng": 77.6000},
                },
                headers={
                    "Authorization": f"Bearer {cust_token}",
                    "Idempotency-Key": f"sse-120-{uuid4().hex}",
                },
            )
            assert ord_resp.status_code == 201
            order_id = ord_resp.json()["id"]
            order_ids.append(order_id)

            ready_event = asyncio.Event()
            opened_count = 0
            lock = asyncio.Lock()
            statuses: list[int] = []
            content_types: list[str] = []
            initial_events: list[str] = []

            async def _open_stream() -> None:
                nonlocal opened_count
                async with client.stream(
                    "GET",
                    f"/api/orders/{order_id}/track",
                    headers={"Authorization": f"Bearer {cust_token}"},
                ) as resp:
                    statuses.append(resp.status_code)
                    content_types.append(resp.headers.get("content-type", ""))
                    first_event = ""
                    async for line in resp.aiter_lines():
                        first_event += line + "\n"
                        if line == "":
                            break
                    initial_events.append(first_event)
                    async with lock:
                        opened_count += 1
                        if opened_count == 120:
                            ready_event.set()
                    await asyncio.wait_for(ready_event.wait(), timeout=20.0)

            await asyncio.gather(*(_open_stream() for _ in range(120)))

            assert len(statuses) == 120
            assert all(code == 200 for code in statuses), set(statuses)
            assert all("text/event-stream" in ct for ct in content_types)
            assert all('"PLACED"' in ev for ev in initial_events)
    finally:
        server.should_exit = True
        await asyncio.wait_for(server_task, timeout=10.0)

        sf = get_session_factory()
        async with sf() as db:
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
