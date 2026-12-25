"""G2: Simulator generating 200 orders and 100 moving riders."""

import argparse
import asyncio
import hashlib
import hmac
import json
import random
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass, field
from uuid import uuid4

import httpx


@dataclass
class SimulationMetrics:
    created: int = 0
    paid: int = 0
    ready: int = 0
    dispatched: int = 0
    delivered: int = 0
    double_assignments: int = 0
    capacity_violations: int = 0
    ready_at: dict[str, float] = field(default_factory=dict)
    accept_latencies: list[float] = field(default_factory=list)
    order_winners: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    active_by_rider: dict[str, int] = field(default_factory=lambda: defaultdict(int))


def _sign_webhook(raw_body: bytes, secret: str) -> str:
    ts = int(time.time())
    signed_payload = f"{ts}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


async def _ping_rider_location(
    client: httpx.AsyncClient,
    rider: dict,
    lat: float,
    lng: float,
) -> None:
    resp = await client.post(
        f"/api/riders/{rider['id']}/location",
        json={"lat": lat, "lng": lng},
        headers={"Authorization": f"Bearer {rider['token']}"},
    )
    resp.raise_for_status()


async def _rider_movement_loop(
    client: httpx.AsyncClient,
    riders: list[dict],
    coords: dict[str, tuple[float, float]],
    done_event: asyncio.Event,
) -> None:
    """Ping moving GPS coordinates for all riders roughly every 5 seconds."""
    sem = asyncio.Semaphore(50)

    async def _ping_one(rider: dict) -> None:
        async with sem:
            lat, lng = coords[rider["id"]]
            lat = max(-89.9, min(89.9, lat + random.uniform(-0.0004, 0.0004)))
            lng = max(-179.9, min(179.9, lng + random.uniform(-0.0004, 0.0004)))
            coords[rider["id"]] = (lat, lng)
            try:
                await _ping_rider_location(client, rider, lat, lng)
            except httpx.HTTPError:
                pass

    while not done_event.is_set():
        await asyncio.gather(*(_ping_one(r) for r in riders))
        try:
            await asyncio.wait_for(done_event.wait(), timeout=5.0)
        except TimeoutError:
            pass


async def _produce_order(
    idx: int,
    client: httpx.AsyncClient,
    customers: list[dict],
    restaurants: list[dict],
    webhook_secret: str,
    metrics: SimulationMetrics,
    sem: asyncio.Semaphore,
) -> None:
    cust = customers[idx % len(customers)]
    rest = restaurants[idx % len(restaurants)]

    async with sem:
        ord_resp = await client.post(
            "/api/orders",
            json={
                "restaurant_id": rest["id"],
                "items": [{"name": "Sim Combo", "qty": 1, "price": 250}],
                "total": 250,
                "delivery_location": {
                    "lat": 12.9716 + random.uniform(-0.015, 0.015),
                    "lng": 77.5946 + random.uniform(-0.015, 0.015),
                },
            },
            headers={
                "Authorization": f"Bearer {cust['token']}",
                "Idempotency-Key": f"sim-{idx}-{uuid4().hex[:8]}",
            },
        )
        ord_resp.raise_for_status()
        order_id = ord_resp.json()["id"]
        metrics.created += 1

        wh_body = json.dumps(
            {
                "id": f"evt_sim_{idx}_{uuid4().hex[:8]}",
                "type": "payment.succeeded",
                "data": {"order_id": order_id, "amount": 250},
            }
        ).encode("utf-8")
        wh_resp = await client.post(
            "/api/payments/webhook",
            content=wh_body,
            headers={
                "Content-Type": "application/json",
                "X-Signature": _sign_webhook(wh_body, webhook_secret),
            },
        )
        wh_resp.raise_for_status()
        metrics.paid += 1

        acc_resp = await client.post(
            f"/api/orders/{order_id}/status",
            json={"status": "ACCEPTED"},
            headers={"Authorization": f"Bearer {rest['token']}"},
        )
        acc_resp.raise_for_status()

        ready_resp = await client.post(
            f"/api/orders/{order_id}/status",
            json={"status": "READY", "reason": "Simulator order ready"},
            headers={"Authorization": f"Bearer {rest['token']}"},
        )
        ready_resp.raise_for_status()
        metrics.ready_at[order_id] = time.perf_counter()
        metrics.ready += 1


async def _fulfill_order(
    client: httpx.AsyncClient,
    rider: dict,
    order_id: str,
    metrics: SimulationMetrics,
    lock: asyncio.Lock,
) -> None:
    rider_id = rider["id"]
    headers = {"Authorization": f"Bearer {rider['token']}"}

    await asyncio.sleep(0.15)
    pick_resp = await client.post(
        f"/api/orders/{order_id}/status",
        json={"status": "PICKED_UP"},
        headers=headers,
    )
    pick_resp.raise_for_status()

    await asyncio.sleep(0.15)
    deliv_resp = await client.post(
        f"/api/orders/{order_id}/status",
        json={"status": "DELIVERED"},
        headers=headers,
    )
    deliv_resp.raise_for_status()

    async with lock:
        metrics.active_by_rider[rider_id] = max(0, metrics.active_by_rider[rider_id] - 1)
        metrics.delivered += 1


async def _rider_offer_loop(
    client: httpx.AsyncClient,
    rider: dict,
    rider_capacity: int,
    metrics: SimulationMetrics,
    lock: asyncio.Lock,
    done_event: asyncio.Event,
    fulfillment_tasks: set[asyncio.Task[None]],
) -> None:
    rider_id = rider["id"]
    headers = {"Authorization": f"Bearer {rider['token']}"}
    seen_offers: set[str] = set()

    while not done_event.is_set():
        try:
            resp = await client.get(f"/api/riders/{rider_id}/offers", headers=headers)
            if resp.status_code == 200:
                for item in resp.json().get("offers", []):
                    offer_id = item["offer_id"]
                    order_id = item["order_id"]
                    if offer_id in seen_offers:
                        continue
                    seen_offers.add(offer_id)

                    acc_resp = await client.post(
                        f"/api/riders/{rider_id}/offers/{offer_id}/accept",
                        headers=headers,
                    )
                    if acc_resp.status_code == 200:
                        accepted_at = time.perf_counter()
                        async with lock:
                            metrics.dispatched += 1
                            if order_id in metrics.ready_at:
                                metrics.accept_latencies.append(
                                    accepted_at - metrics.ready_at[order_id]
                                )
                            metrics.order_winners[order_id].append(rider_id)
                            if len(metrics.order_winners[order_id]) > 1:
                                metrics.double_assignments += 1

                            metrics.active_by_rider[rider_id] += 1
                            if metrics.active_by_rider[rider_id] > rider_capacity:
                                metrics.capacity_violations += 1

                        task = asyncio.create_task(
                            _fulfill_order(client, rider, order_id, metrics, lock)
                        )
                        fulfillment_tasks.add(task)
                        task.add_done_callback(fulfillment_tasks.discard)
        except httpx.HTTPError:
            pass

        await asyncio.sleep(0.25)


async def run_simulation(
    base_url: str,
    num_orders: int,
    num_riders: int,
    num_restaurants: int,
    num_customers: int,
    rider_capacity: int,
    webhook_secret: str,
    timeout_seconds: float,
) -> int:
    metrics = SimulationMetrics()
    lock = asyncio.Lock()
    done_event = asyncio.Event()
    fulfillment_tasks: set[asyncio.Task[None]] = set()

    limits = httpx.Limits(max_connections=150, max_keepalive_connections=75)
    async with httpx.AsyncClient(
        base_url=base_url,
        timeout=httpx.Timeout(30.0),
        limits=limits,
    ) as client:
        eval_resp = await client.post(
            "/api/eval/actors",
            json={
                "riders": num_riders,
                "restaurants": num_restaurants,
                "customers": num_customers,
                "near": {"lat": 12.9716, "lng": 77.5946},
                "rider_capacity": rider_capacity,
            },
        )
        eval_resp.raise_for_status()
        actors = eval_resp.json()
        riders = actors["riders"]
        restaurants = actors["restaurants"]
        customers = actors["customers"]

        rider_coords: dict[str, tuple[float, float]] = {
            r["id"]: (
                12.9716 + random.uniform(-0.015, 0.015),
                77.5946 + random.uniform(-0.015, 0.015),
            )
            for r in riders
        }

        # Initial ping so all riders are online in Redis GEO before orders become READY
        await asyncio.gather(
            *(
                _ping_rider_location(client, r, *rider_coords[r["id"]])
                for r in riders
            )
        )

        movement_task = asyncio.create_task(
            _rider_movement_loop(client, riders, rider_coords, done_event)
        )
        rider_loops = [
            asyncio.create_task(
                _rider_offer_loop(
                    client,
                    r,
                    rider_capacity,
                    metrics,
                    lock,
                    done_event,
                    fulfillment_tasks,
                )
            )
            for r in riders
        ]

        sem = asyncio.Semaphore(25)
        await asyncio.gather(
            *(
                _produce_order(
                    i,
                    client,
                    customers,
                    restaurants,
                    webhook_secret,
                    metrics,
                    sem,
                )
                for i in range(num_orders)
            )
        )

        deadline = time.monotonic() + timeout_seconds
        while metrics.delivered < num_orders and time.monotonic() < deadline:
            await asyncio.sleep(0.5)

        done_event.set()
        await asyncio.gather(movement_task, *rider_loops, return_exceptions=True)
        if fulfillment_tasks:
            await asyncio.gather(*list(fulfillment_tasks), return_exceptions=True)

    avg_dispatch_sec = (
        statistics.mean(metrics.accept_latencies) if metrics.accept_latencies else 0.0
    )

    print("=== Tomato Live Simulation Summary ===")
    print(f"Orders created:      {metrics.created}/{num_orders}")
    print(f"Orders paid:         {metrics.paid}/{num_orders}")
    print(f"Orders dispatched:   {metrics.dispatched}/{num_orders}")
    print(f"Orders delivered:    {metrics.delivered}/{num_orders}")
    print(f"Double-assignments:  {metrics.double_assignments}")
    print(f"Capacity violations: {metrics.capacity_violations}")
    print(f"Avg READY->Accepted: {avg_dispatch_sec:.3f}s")

    if metrics.double_assignments > 0 or metrics.capacity_violations > 0:
        return 1
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Tomato Live G2 Simulator (200 orders + 100 moving riders)."
    )
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--orders", type=int, default=200)
    parser.add_argument("--riders", type=int, default=100)
    parser.add_argument("--restaurants", type=int, default=10)
    parser.add_argument("--customers", type=int, default=50)
    parser.add_argument("--rider-capacity", type=int, default=2)
    parser.add_argument("--webhook-secret", default="whsec_aiopen_r2_test")
    parser.add_argument("--timeout", type=float, default=120.0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    exit_code = asyncio.run(
        run_simulation(
            base_url=args.base_url.rstrip("/"),
            num_orders=args.orders,
            num_riders=args.riders,
            num_restaurants=args.restaurants,
            num_customers=args.customers,
            rider_capacity=args.rider_capacity,
            webhook_secret=args.webhook_secret,
            timeout_seconds=args.timeout,
        )
    )
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
