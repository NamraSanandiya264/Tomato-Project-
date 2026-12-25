"""Standalone async load-testing suite (LT-01 through LT-07) for Tomato Live."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import os
import random
import signal
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import httpx

BASE_LAT = 12.9716
BASE_LNG = 77.5946
DEFAULT_WEBHOOK_SECRET = "whsec_aiopen_r2_test"


@dataclass
class ScenarioResult:
    scenario: str
    scale: int
    total_requests: int = 0
    duration_sec: float = 0.0
    latencies_ms: list[float] = field(default_factory=list)
    errors_5xx: int = 0
    errors_429: int = 0
    other_errors: int = 0
    status_counts: Counter[int] = field(default_factory=Counter)
    invariant_ok: bool = True
    invariant_summary: str = "PASS"
    notes: list[str] = field(default_factory=list)

    @property
    def rps(self) -> float:
        if self.duration_sec <= 0:
            return 0.0
        return self.total_requests / self.duration_sec

    def record(self, status_code: int, latency_ms: float) -> None:
        self.total_requests += 1
        self.latencies_ms.append(latency_ms)
        self.status_counts[status_code] += 1
        if 500 <= status_code <= 599:
            self.errors_5xx += 1
        elif status_code == 429:
            self.errors_429 += 1

    def record_exception(self, latency_ms: float) -> None:
        self.total_requests += 1
        self.latencies_ms.append(latency_ms)
        self.other_errors += 1

    @property
    def p50(self) -> float:
        return percentile(self.latencies_ms, 50)

    @property
    def p95(self) -> float:
        return percentile(self.latencies_ms, 95)

    @property
    def p99(self) -> float:
        return percentile(self.latencies_ms, 99)


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (pct / 100.0)
    low = int(idx)
    high = min(low + 1, len(ordered) - 1)
    frac = idx - low
    return ordered[low] + (ordered[high] - ordered[low]) * frac


def sign_webhook(raw_body: bytes, secret: str, ts: int | None = None) -> str:
    timestamp = ts if ts is not None else int(time.time())
    signed = f"{timestamp}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def build_client_limits(scale: int) -> httpx.Limits:
    max_conn = max(500, 400 * scale)
    return httpx.Limits(
        max_connections=max_conn,
        max_keepalive_connections=max(250, 250 * scale),
    )


async def seed_actors(
    client: httpx.AsyncClient,
    riders: int,
    restaurants: int,
    customers: int,
    rider_capacity: int = 2,
) -> dict[str, list[dict[str, Any]]]:
    """Seed actors via POST /api/eval/actors, chunking to stay under le=1000."""
    out: dict[str, list[dict[str, Any]]] = {
        "riders": [],
        "restaurants": [],
        "customers": [],
    }
    rem_r, rem_rest, rem_c = riders, restaurants, customers
    while rem_r > 0 or rem_rest > 0 or rem_c > 0:
        chunk_r = min(rem_r, 500)
        chunk_rest = min(rem_rest, 500)
        chunk_c = min(rem_c, 500)
        resp = await client.post(
            "/api/eval/actors",
            json={
                "riders": chunk_r,
                "restaurants": chunk_rest,
                "customers": chunk_c,
                "near": {"lat": BASE_LAT, "lng": BASE_LNG},
                "rider_capacity": rider_capacity,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        out["riders"].extend(data["riders"])
        out["restaurants"].extend(data["restaurants"])
        out["customers"].extend(data["customers"])
        rem_r -= chunk_r
        rem_rest -= chunk_rest
        rem_c -= chunk_c
    return out


async def timed_request(
    client: httpx.AsyncClient,
    result: ScenarioResult,
    method: str,
    url: str,
    **kwargs: Any,
) -> httpx.Response | None:
    t0 = time.perf_counter()
    try:
        resp = await client.request(method, url, **kwargs)
        result.record(resp.status_code, (time.perf_counter() - t0) * 1000.0)
        return resp
    except httpx.HTTPError:
        result.record_exception((time.perf_counter() - t0) * 1000.0)
        return None


async def rider_ping_loop(
    client: httpx.AsyncClient,
    riders: list[dict[str, Any]],
    coords: dict[str, tuple[float, float]],
    stop_event: asyncio.Event,
    result: ScenarioResult | None = None,
    interval: float = 5.0,
) -> None:
    sem = asyncio.Semaphore(max(100, len(riders)))

    async def _ping_one(rider: dict[str, Any]) -> None:
        async with sem:
            lat, lng = coords[rider["id"]]
            lat = max(-89.9, min(89.9, lat + random.uniform(-0.0003, 0.0003)))
            lng = max(-179.9, min(179.9, lng + random.uniform(-0.0003, 0.0003)))
            coords[rider["id"]] = (lat, lng)
            if result is not None:
                await timed_request(
                    client,
                    result,
                    "POST",
                    f"/api/riders/{rider['id']}/location",
                    json={"lat": lat, "lng": lng},
                    headers={"Authorization": f"Bearer {rider['token']}"},
                )
            else:
                try:
                    await client.post(
                        f"/api/riders/{rider['id']}/location",
                        json={"lat": lat, "lng": lng},
                        headers={"Authorization": f"Bearer {rider['token']}"},
                    )
                except httpx.HTTPError:
                    pass

    while not stop_event.is_set():
        await asyncio.gather(*(_ping_one(r) for r in riders))
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except TimeoutError:
            pass


def init_rider_coords(riders: list[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    return {
        r["id"]: (
            BASE_LAT + random.uniform(-0.01, 0.01),
            BASE_LNG + random.uniform(-0.01, 0.01),
        )
        for r in riders
    }


def make_order_body(restaurant_id: str, total: float = 250.0) -> dict[str, Any]:
    return {
        "restaurant_id": restaurant_id,
        "items": [{"name": "Load Test Combo", "qty": 1, "price": total}],
        "total": total,
        "delivery_location": {
            "lat": BASE_LAT + random.uniform(-0.012, 0.012),
            "lng": BASE_LNG + random.uniform(-0.012, 0.012),
        },
    }


async def run_lt01(
    client: httpx.AsyncClient,
    scale: int,
    duration: float,
    global_stop: asyncio.Event,
) -> ScenarioResult:
    """LT-01 — Rider GPS Ingestion."""
    res = ScenarioResult(scenario="LT-01 GPS Ingestion", scale=scale)
    actors = await seed_actors(client, riders=100 * scale, restaurants=1, customers=1)
    riders = actors["riders"]
    coords = init_rider_coords(riders)

    local_stop = asyncio.Event()
    t0 = time.perf_counter()

    async def _timer() -> None:
        try:
            await asyncio.wait_for(global_stop.wait(), timeout=duration)
        except TimeoutError:
            pass
        local_stop.set()

    timer_task = asyncio.create_task(_timer())
    await rider_ping_loop(client, riders, coords, local_stop, result=res, interval=5.0)
    await timer_task
    res.duration_sec = time.perf_counter() - t0

    if res.errors_5xx > 0 or res.errors_429 > 0 or res.other_errors > 0:
        res.invariant_ok = False
        res.invariant_summary = f"FAIL (5xx={res.errors_5xx}, 429={res.errors_429}, err={res.other_errors})"
    else:
        res.invariant_summary = "PASS (0 errors)"
    return res


async def run_lt02(
    client: httpx.AsyncClient,
    scale: int,
) -> ScenarioResult:
    """LT-02 — Order Burst & Idempotency Races."""
    res = ScenarioResult(scenario="LT-02 Order Burst", scale=scale)
    num_unique = 200 * scale
    num_dups = num_unique // 2
    actors = await seed_actors(client, riders=0, restaurants=10, customers=50 * scale)
    restaurants = actors["restaurants"]
    customers = actors["customers"]

    sem = asyncio.Semaphore(50 * scale)
    orders_meta: list[tuple[int, dict[str, Any], dict[str, Any], str, dict[str, Any]]] = []
    for i in range(num_unique):
        cust = customers[i % len(customers)]
        rest = restaurants[i % len(restaurants)]
        key = f"lt02-{scale}-{i}-{uuid4().hex[:8]}"
        orders_meta.append((i, cust, rest, key, make_order_body(rest["id"], 250.0)))

    ids_by_key: dict[str, set[str]] = defaultdict(set)
    status_by_key: dict[str, list[int]] = defaultdict(list)

    async def _send(meta: tuple[int, dict[str, Any], dict[str, Any], str, dict[str, Any]]) -> None:
        _, cust, _, key, body = meta
        async with sem:
            resp = await timed_request(
                client,
                res,
                "POST",
                "/api/orders",
                json=body,
                headers={
                    "Authorization": f"Bearer {cust['token']}",
                    "Idempotency-Key": key,
                },
            )
            if resp is not None:
                status_by_key[key].append(resp.status_code)
                if resp.status_code in (200, 201):
                    ids_by_key[key].add(resp.json()["id"])

    tasks_meta = list(orders_meta) + list(orders_meta[:num_dups])
    random.shuffle(tasks_meta)

    t0 = time.perf_counter()
    await asyncio.gather(*(_send(m) for m in tasks_meta))
    res.duration_sec = time.perf_counter() - t0

    all_unique_ids = {oid for id_set in ids_by_key.values() for oid in id_set}
    dup_id_mismatches = sum(1 for id_set in ids_by_key.values() if len(id_set) > 1)
    dup_200_count = sum(
        statuses.count(200)
        for key, statuses in status_by_key.items()
        if len(statuses) == 2
    )

    ok = (
        len(all_unique_ids) == num_unique
        and dup_id_mismatches == 0
        and res.errors_5xx == 0
        and res.other_errors == 0
        and dup_200_count == num_dups
    )
    res.invariant_ok = ok
    if ok:
        res.invariant_summary = f"PASS ({len(all_unique_ids)}/{num_unique} unique, {dup_200_count} dup=200)"
    else:
        res.invariant_summary = (
            f"FAIL (unique={len(all_unique_ids)}/{num_unique}, mismatch={dup_id_mismatches}, "
            f"dup200={dup_200_count}/{num_dups}, 5xx={res.errors_5xx})"
        )
    return res


async def run_lt03(
    client: httpx.AsyncClient,
    scale: int,
    webhook_secret: str,
) -> ScenarioResult:
    """LT-03 — Payment Webhook Flood."""
    res = ScenarioResult(scenario="LT-03 Webhook Flood", scale=scale)
    num_orders = min(100 * scale, 500)
    actors = await seed_actors(client, riders=0, restaurants=5, customers=25 * scale)
    restaurants = actors["restaurants"]
    customers = actors["customers"]

    sem = asyncio.Semaphore(50 * scale)
    order_ids: list[str] = []

    async def _create_order(i: int) -> None:
        cust = customers[i % len(customers)]
        rest = restaurants[i % len(restaurants)]
        async with sem:
            resp = await client.post(
                "/api/orders",
                json=make_order_body(rest["id"], 500.0),
                headers={
                    "Authorization": f"Bearer {cust['token']}",
                    "Idempotency-Key": f"lt03-setup-{i}-{uuid4().hex[:8]}",
                },
            )
            if resp.status_code in (200, 201):
                order_ids.append(resp.json()["id"])

    await asyncio.gather(*(_create_order(i) for i in range(num_orders)))

    valid_ok = 0
    replay_ok = 0
    forged_401 = 0
    mismatch_400 = 0

    async def _attack_order(i: int, oid: str) -> None:
        nonlocal valid_ok, replay_ok, forged_401, mismatch_400
        async with sem:
            evt_id = f"evt_lt03_{i}_{uuid4().hex[:8]}"
            valid_body = json.dumps(
                {"id": evt_id, "type": "payment.succeeded", "data": {"order_id": oid, "amount": 500.0}}
            ).encode("utf-8")
            bad_amt_body = json.dumps(
                {"id": f"evt_bad_{i}_{uuid4().hex[:8]}", "type": "payment.succeeded", "data": {"order_id": oid, "amount": 1.0}}
            ).encode("utf-8")

            r_forged = await timed_request(
                client, res, "POST", "/api/payments/webhook",
                content=valid_body,
                headers={"Content-Type": "application/json", "X-Signature": f"t={int(time.time())},v1={'0' * 64}"},
            )
            if r_forged is not None and r_forged.status_code == 401:
                forged_401 += 1

            r_bad = await timed_request(
                client, res, "POST", "/api/payments/webhook",
                content=bad_amt_body,
                headers={"Content-Type": "application/json", "X-Signature": sign_webhook(bad_amt_body, webhook_secret)},
            )
            if r_bad is not None and r_bad.status_code == 400:
                mismatch_400 += 1

            r_valid = await timed_request(
                client, res, "POST", "/api/payments/webhook",
                content=valid_body,
                headers={"Content-Type": "application/json", "X-Signature": sign_webhook(valid_body, webhook_secret)},
            )
            if r_valid is not None and r_valid.status_code == 200:
                valid_ok += 1

            r_replay = await timed_request(
                client, res, "POST", "/api/payments/webhook",
                content=valid_body,
                headers={"Content-Type": "application/json", "X-Signature": sign_webhook(valid_body, webhook_secret)},
            )
            if r_replay is not None and r_replay.status_code == 200:
                replay_ok += 1

    t0 = time.perf_counter()
    await asyncio.gather(*(_attack_order(i, oid) for i, oid in enumerate(order_ids)))
    res.duration_sec = time.perf_counter() - t0

    n = len(order_ids)
    ok = (
        valid_ok == n
        and replay_ok == n
        and forged_401 == n
        and mismatch_400 == n
        and res.errors_5xx == 0
    )
    res.invariant_ok = ok
    res.invariant_summary = (
        f"{'PASS' if ok else 'FAIL'} (200={valid_ok}+{replay_ok}, 401={forged_401}, 400={mismatch_400})"
    )
    return res


async def run_lt04(
    client: httpx.AsyncClient,
    scale: int,
    webhook_secret: str,
    global_stop: asyncio.Event,
) -> ScenarioResult:
    """LT-04 — Dispatch Queue & Worker Throughput."""
    res = ScenarioResult(scenario="LT-04 Dispatch Thruput", scale=scale)
    num_orders = 200 * scale
    actors = await seed_actors(client, riders=100, restaurants=10, customers=50, rider_capacity=2)
    riders = actors["riders"]
    restaurants = actors["restaurants"]
    customers = actors["customers"]
    coords = init_rider_coords(riders)

    stop_pings = asyncio.Event()
    await asyncio.gather(
        *(
            client.post(
                f"/api/riders/{r['id']}/location",
                json={"lat": coords[r["id"]][0], "lng": coords[r["id"]][1]},
                headers={"Authorization": f"Bearer {r['token']}"},
            )
            for r in riders
        )
    )
    ping_task = asyncio.create_task(rider_ping_loop(client, riders, coords, stop_pings, interval=5.0))

    ready_at: dict[str, float] = {}
    offer_latencies_ms: list[float] = []
    offers_seen: set[str] = set()
    sem = asyncio.Semaphore(50 * scale)

    async def _prep_ready(i: int) -> None:
        cust = customers[i % len(customers)]
        rest = restaurants[i % len(restaurants)]
        async with sem:
            r_ord = await timed_request(
                client, res, "POST", "/api/orders",
                json=make_order_body(rest["id"], 300.0),
                headers={"Authorization": f"Bearer {cust['token']}", "Idempotency-Key": f"lt04-{i}-{uuid4().hex[:8]}"},
            )
            if r_ord is None or r_ord.status_code not in (200, 201):
                return
            oid = r_ord.json()["id"]
            wh_body = json.dumps({"id": f"evt_lt04_{i}_{uuid4().hex[:8]}", "type": "payment.succeeded", "data": {"order_id": oid, "amount": 300.0}}).encode("utf-8")
            await timed_request(
                client, res, "POST", "/api/payments/webhook",
                content=wh_body,
                headers={"Content-Type": "application/json", "X-Signature": sign_webhook(wh_body, webhook_secret)},
            )
            await timed_request(
                client, res, "POST", f"/api/orders/{oid}/status",
                json={"status": "ACCEPTED"}, headers={"Authorization": f"Bearer {rest['token']}"},
            )
            r_ready = await timed_request(
                client, res, "POST", f"/api/orders/{oid}/status",
                json={"status": "READY"}, headers={"Authorization": f"Bearer {rest['token']}"},
            )
            if r_ready is not None and r_ready.status_code == 200:
                ready_at[oid] = time.perf_counter()

    t0 = time.perf_counter()
    await asyncio.gather(*(_prep_ready(i) for i in range(num_orders)))

    deadline = time.monotonic() + 60.0
    while len(offers_seen) < len(ready_at) and time.monotonic() < deadline and not global_stop.is_set():
        async def _poll(rider: dict[str, Any]) -> None:
            r = await client.get(
                f"/api/riders/{rider['id']}/offers",
                headers={"Authorization": f"Bearer {rider['token']}"},
            )
            if r.status_code == 200:
                now = time.perf_counter()
                for item in r.json().get("offers", []):
                    oid = item["order_id"]
                    if oid in ready_at and oid not in offers_seen:
                        offers_seen.add(oid)
                        offer_latencies_ms.append((now - ready_at[oid]) * 1000.0)
        await asyncio.gather(*(_poll(r) for r in riders))
        await asyncio.sleep(0.5)

    res.duration_sec = time.perf_counter() - t0
    stop_pings.set()
    await asyncio.gather(ping_task, return_exceptions=True)

    stuck = max(0, len(ready_at) - len(offers_seen))
    offer_p50 = percentile(offer_latencies_ms, 50)
    offer_p95 = percentile(offer_latencies_ms, 95)
    res.invariant_ok = res.errors_5xx == 0
    res.invariant_summary = (
        f"offers={len(offers_seen)}/{len(ready_at)}, stuck={stuck}, "
        f"READY->offer p50={offer_p50:.0f}ms/p95={offer_p95:.0f}ms"
    )
    if stuck > 0:
        res.notes.append(f"LT-04: {stuck} READY orders had no offer within 60s (expected when 100 riders x cap 2 = 200 max active offers).")
    return res


async def run_lt05(
    client: httpx.AsyncClient,
    scale: int,
    webhook_secret: str,
) -> ScenarioResult:
    """LT-05 — Concurrent Offer Acceptance & Capacity Races."""
    res = ScenarioResult(scenario="LT-05 Accept Races", scale=scale)
    actors = await seed_actors(client, riders=20 * scale, restaurants=5, customers=20 * scale, rider_capacity=2)
    riders = actors["riders"]
    restaurants = actors["restaurants"]
    customers = actors["customers"]
    coords = init_rider_coords(riders)

    await asyncio.gather(
        *(
            client.post(
                f"/api/riders/{r['id']}/location",
                json={"lat": coords[r["id"]][0], "lng": coords[r["id"]][1]},
                headers={"Authorization": f"Bearer {r['token']}"},
            )
            for r in riders
        )
    )

    num_orders = 40 * scale
    ready_orders: list[str] = []
    sem = asyncio.Semaphore(40)

    async def _create_ready(i: int) -> None:
        cust = customers[i % len(customers)]
        rest = restaurants[i % len(restaurants)]
        async with sem:
            r_ord = await client.post(
                "/api/orders",
                json=make_order_body(rest["id"], 200.0),
                headers={"Authorization": f"Bearer {cust['token']}", "Idempotency-Key": f"lt05-{i}-{uuid4().hex[:8]}"},
            )
            if r_ord.status_code not in (200, 201):
                return
            oid = r_ord.json()["id"]
            wh_body = json.dumps({"id": f"evt_lt05_{i}_{uuid4().hex[:8]}", "type": "payment.succeeded", "data": {"order_id": oid, "amount": 200.0}}).encode("utf-8")
            await client.post(
                "/api/payments/webhook", content=wh_body,
                headers={"Content-Type": "application/json", "X-Signature": sign_webhook(wh_body, webhook_secret)},
            )
            await client.post(f"/api/orders/{oid}/status", json={"status": "ACCEPTED"}, headers={"Authorization": f"Bearer {rest['token']}"})
            r_ready = await client.post(f"/api/orders/{oid}/status", json={"status": "READY"}, headers={"Authorization": f"Bearer {rest['token']}"})
            if r_ready.status_code == 200:
                ready_orders.append(oid)

    await asyncio.gather(*(_create_ready(i) for i in range(num_orders)))

    deadline = time.monotonic() + 20.0
    discovered: list[tuple[dict[str, Any], str, str]] = []
    seen_offers: set[str] = set()
    while not discovered and time.monotonic() < deadline:
        for r in riders:
            resp = await client.get(f"/api/riders/{r['id']}/offers", headers={"Authorization": f"Bearer {r['token']}"})
            if resp.status_code == 200:
                for off in resp.json().get("offers", []):
                    if off["offer_id"] not in seen_offers:
                        seen_offers.add(off["offer_id"])
                        discovered.append((r, off["offer_id"], off["order_id"]))
        if not discovered:
            await asyncio.sleep(0.3)

    order_winners: dict[str, list[str]] = defaultdict(list)
    rider_wins: dict[str, int] = defaultdict(int)
    race_tasks: list[asyncio.Task[None]] = []
    t0 = time.perf_counter()

    async def _race(rider: dict[str, Any], offer_id: str, order_id: str) -> None:
        resp = await timed_request(
            client, res, "POST",
            f"/api/riders/{rider['id']}/offers/{offer_id}/accept",
            headers={"Authorization": f"Bearer {rider['token']}"},
        )
        if resp is not None and resp.status_code == 200:
            order_winners[order_id].append(rider["id"])
            rider_wins[rider["id"]] += 1

    # Fire 5 parallel accept attempts per discovered offer to force contention
    for rider, offer_id, order_id in discovered:
        for _ in range(5):
            race_tasks.append(asyncio.create_task(_race(rider, offer_id, order_id)))

    if race_tasks:
        await asyncio.gather(*race_tasks)
    res.duration_sec = time.perf_counter() - t0

    double_assignments = sum(1 for winners in order_winners.values() if len(winners) > 1)
    capacity_violations = sum(1 for count in rider_wins.values() if count > 2)
    losing_409 = res.status_counts.get(409, 0)

    ok = double_assignments == 0 and capacity_violations == 0 and res.errors_5xx == 0 and res.other_errors == 0
    res.invariant_ok = ok
    res.invariant_summary = (
        f"{'PASS' if ok else 'FAIL'} (dbl={double_assignments}, cap_viol={capacity_violations}, 409={losing_409})"
    )
    return res


async def run_lt06(
    client: httpx.AsyncClient,
    scale: int,
    duration: float,
    global_stop: asyncio.Event,
) -> ScenarioResult:
    """LT-06 — SSE Connection Scaling."""
    res = ScenarioResult(scenario="LT-06 SSE Scaling", scale=scale)
    num_streams = 100 * scale
    actors = await seed_actors(client, riders=10 * scale, restaurants=2, customers=10 * scale)
    riders = actors["riders"]
    restaurants = actors["restaurants"]
    customers = actors["customers"]
    coords = init_rider_coords(riders)

    # Create one order per stream target (cycle across customers)
    order_targets: list[tuple[str, str]] = []
    sem = asyncio.Semaphore(50 * scale)

    async def _create_one(i: int) -> None:
        cust = customers[i % len(customers)]
        rest = restaurants[i % len(restaurants)]
        async with sem:
            resp = await client.post(
                "/api/orders",
                json=make_order_body(rest["id"], 250.0),
                headers={"Authorization": f"Bearer {cust['token']}", "Idempotency-Key": f"lt06-{i}-{uuid4().hex[:8]}"},
            )
            if resp.status_code in (200, 201):
                order_targets.append((resp.json()["id"], cust["token"]))

    await asyncio.gather(*(_create_one(i) for i in range(num_streams)))

    stop_local = asyncio.Event()
    ping_task = asyncio.create_task(rider_ping_loop(client, riders, coords, stop_local, interval=5.0))

    succeeded = 0
    failed = 0
    initial_latencies_ms: list[float] = []
    location_events = 0
    lock = asyncio.Lock()

    async def _stream_one(oid: str, token: str) -> None:
        nonlocal succeeded, failed, location_events
        t_start = time.perf_counter()
        try:
            async with client.stream(
                "GET",
                f"/api/orders/{oid}/track",
                headers={"Authorization": f"Bearer {token}"},
                timeout=httpx.Timeout(connect=15.0, read=duration + 15.0, write=15.0, pool=15.0),
            ) as resp:
                elapsed_ms = (time.perf_counter() - t_start) * 1000.0
                res.record(resp.status_code, elapsed_ms)
                if resp.status_code != 200:
                    async with lock:
                        failed += 1
                    return

                got_initial = False
                current_event = ""
                async for line in resp.aiter_lines():
                    if stop_local.is_set() or global_stop.is_set():
                        break
                    if line.startswith("event:"):
                        current_event = line.split(":", 1)[1].strip()
                    elif line.startswith("data:"):
                        if not got_initial and current_event == "status":
                            got_initial = True
                            async with lock:
                                succeeded += 1
                                initial_latencies_ms.append((time.perf_counter() - t_start) * 1000.0)
                        elif current_event == "location":
                            async with lock:
                                location_events += 1
        except (httpx.HTTPError, asyncio.CancelledError):
            res.record_exception((time.perf_counter() - t_start) * 1000.0)
            async with lock:
                failed += 1

    async def _timer() -> None:
        try:
            await asyncio.wait_for(global_stop.wait(), timeout=duration)
        except TimeoutError:
            pass
        stop_local.set()

    t0 = time.perf_counter()
    stream_tasks = [asyncio.create_task(_stream_one(oid, tok)) for oid, tok in order_targets]
    timer_task = asyncio.create_task(_timer())
    try:
        await timer_task
        stop_local.set()
        for task in stream_tasks:
            task.cancel()
        await asyncio.gather(*stream_tasks, return_exceptions=True)
    finally:
        stop_local.set()
        await asyncio.gather(ping_task, return_exceptions=True)
    res.duration_sec = time.perf_counter() - t0

    avg_init_ms = statistics.mean(initial_latencies_ms) if initial_latencies_ms else 0.0
    res.invariant_ok = failed == 0 and res.errors_5xx == 0
    res.invariant_summary = (
        f"{'PASS' if res.invariant_ok else 'FAIL'} "
        f"(open={succeeded}/{len(order_targets)}, failed={failed}, init={avg_init_ms:.0f}ms, loc_ev={location_events})"
    )
    return res


async def run_lt07(
    client: httpx.AsyncClient,
    scale: int,
    duration: float,
    webhook_secret: str,
    global_stop: asyncio.Event,
) -> ScenarioResult:
    """LT-07 — Mixed Friday-Night Peak (End-to-End)."""
    res = ScenarioResult(scenario="LT-07 Mixed Peak", scale=scale)
    order_res = ScenarioResult(scenario="_orders", scale=scale)
    support_res = ScenarioResult(scenario="_support", scale=scale)

    actors = await seed_actors(
        client,
        riders=100 * scale,
        restaurants=10,
        customers=50 * scale,
        rider_capacity=2,
    )
    riders = actors["riders"]
    restaurants = actors["restaurants"]
    customers = actors["customers"]
    coords = init_rider_coords(riders)

    stop_local = asyncio.Event()
    await asyncio.gather(
        *(
            client.post(
                f"/api/riders/{r['id']}/location",
                json={"lat": coords[r["id"]][0], "lng": coords[r["id"]][1]},
                headers={"Authorization": f"Bearer {r['token']}"},
            )
            for r in riders
        )
    )

    ping_task = asyncio.create_task(rider_ping_loop(client, riders, coords, stop_local, result=res, interval=5.0))
    lock = asyncio.Lock()
    order_winners: dict[str, list[str]] = defaultdict(list)
    active_by_rider: dict[str, int] = defaultdict(int)
    capacity_violations = 0
    delivered = 0
    created_orders: list[tuple[str, str]] = []
    sse_tasks: list[asyncio.Task[None]] = []
    fulfill_tasks: set[asyncio.Task[None]] = set()

    async def _fulfill(rider: dict[str, Any], oid: str) -> None:
        nonlocal delivered
        h = {"Authorization": f"Bearer {rider['token']}"}
        await timed_request(client, res, "POST", f"/api/orders/{oid}/status", json={"status": "PICKED_UP"}, headers=h)
        r_del = await timed_request(client, res, "POST", f"/api/orders/{oid}/status", json={"status": "DELIVERED"}, headers=h)
        async with lock:
            active_by_rider[rider["id"]] = max(0, active_by_rider[rider["id"]] - 1)
            if r_del is not None and r_del.status_code == 200:
                delivered += 1

    async def _rider_offers(rider: dict[str, Any]) -> None:
        nonlocal capacity_violations
        h = {"Authorization": f"Bearer {rider['token']}"}
        seen: set[str] = set()
        while not stop_local.is_set() and not global_stop.is_set():
            r = await timed_request(client, res, "GET", f"/api/riders/{rider['id']}/offers", headers=h)
            if r is not None and r.status_code == 200:
                for off in r.json().get("offers", []):
                    offer_id, oid = off["offer_id"], off["order_id"]
                    if offer_id in seen:
                        continue
                    seen.add(offer_id)
                    acc = await timed_request(client, res, "POST", f"/api/riders/{rider['id']}/offers/{offer_id}/accept", headers=h)
                    if acc is not None and acc.status_code == 200:
                        async with lock:
                            order_winners[oid].append(rider["id"])
                            active_by_rider[rider["id"]] += 1
                            if active_by_rider[rider["id"]] > 2:
                                capacity_violations += 1
                        t = asyncio.create_task(_fulfill(rider, oid))
                        fulfill_tasks.add(t)
                        t.add_done_callback(fulfill_tasks.discard)
            await asyncio.sleep(0.35)

    async def _produce(i: int) -> None:
        cust = customers[i % len(customers)]
        rest = restaurants[i % len(restaurants)]
        r_ord = await timed_request(
            client, order_res, "POST", "/api/orders",
            json=make_order_body(rest["id"], 300.0),
            headers={"Authorization": f"Bearer {cust['token']}", "Idempotency-Key": f"lt07-{i}-{uuid4().hex[:8]}"},
        )
        if r_ord is None or r_ord.status_code not in (200, 201):
            return
        oid = r_ord.json()["id"]
        async with lock:
            created_orders.append((oid, cust["token"]))
        wh_body = json.dumps({"id": f"evt_lt07_{i}_{uuid4().hex[:8]}", "type": "payment.succeeded", "data": {"order_id": oid, "amount": 300.0}}).encode("utf-8")
        await timed_request(
            client, res, "POST", "/api/payments/webhook",
            content=wh_body,
            headers={"Content-Type": "application/json", "X-Signature": sign_webhook(wh_body, webhook_secret)},
        )
        await timed_request(client, res, "POST", f"/api/orders/{oid}/status", json={"status": "ACCEPTED"}, headers={"Authorization": f"Bearer {rest['token']}"})
        await timed_request(client, res, "POST", f"/api/orders/{oid}/status", json={"status": "READY"}, headers={"Authorization": f"Bearer {rest['token']}"})

    async def _support_worker(i: int) -> None:
        while not stop_local.is_set() and not global_stop.is_set():
            if not created_orders:
                await asyncio.sleep(0.3)
                continue
            oid, tok = created_orders[i % len(created_orders)]
            await timed_request(
                client, support_res, "POST", "/api/support/ask",
                json={"order_id": oid, "question": "Where is my order?"},
                headers={"Authorization": f"Bearer {tok}"},
            )
            await asyncio.sleep(1.0)

    async def _sse_reader(oid: str, tok: str) -> None:
        try:
            async with client.stream(
                "GET", f"/api/orders/{oid}/track",
                headers={"Authorization": f"Bearer {tok}"},
                timeout=httpx.Timeout(connect=15.0, read=duration + 10.0, write=15.0, pool=15.0),
            ) as resp:
                async for _ in resp.aiter_lines():
                    if stop_local.is_set() or global_stop.is_set():
                        break
        except (httpx.HTTPError, asyncio.CancelledError):
            pass

    t0 = time.perf_counter()
    offer_tasks = [asyncio.create_task(_rider_offers(r)) for r in riders]
    prod_tasks = [asyncio.create_task(_produce(i)) for i in range(100 * scale)]
    support_tasks = [asyncio.create_task(_support_worker(i)) for i in range(10 * scale)]

    await asyncio.gather(*prod_tasks, return_exceptions=True)
    for oid, tok in created_orders[: 100 * scale]:
        sse_tasks.append(asyncio.create_task(_sse_reader(oid, tok)))

    try:
        await asyncio.wait_for(global_stop.wait(), timeout=duration)
    except TimeoutError:
        pass
    finally:
        stop_local.set()
        for t in sse_tasks:
            t.cancel()
        await asyncio.gather(ping_task, *offer_tasks, *support_tasks, *sse_tasks, return_exceptions=True)
        if fulfill_tasks:
            await asyncio.gather(*list(fulfill_tasks), return_exceptions=True)

    # Merge sub-metrics into combined result
    res.total_requests += order_res.total_requests + support_res.total_requests
    res.latencies_ms.extend(order_res.latencies_ms)
    res.latencies_ms.extend(support_res.latencies_ms)
    res.errors_5xx += order_res.errors_5xx + support_res.errors_5xx
    res.errors_429 += order_res.errors_429 + support_res.errors_429
    res.other_errors += order_res.other_errors + support_res.other_errors
    res.duration_sec = time.perf_counter() - t0

    double_assignments = sum(1 for winners in order_winners.values() if len(winners) > 1)
    ok = double_assignments == 0 and capacity_violations == 0 and res.errors_5xx == 0
    res.invariant_ok = ok
    res.invariant_summary = (
        f"{'PASS' if ok else 'FAIL'} (deliv={delivered}, dbl={double_assignments}, "
        f"cap_viol={capacity_violations}, ord_p95={order_res.p95:.0f}ms, sup_p95={support_res.p95:.0f}ms)"
    )
    if support_res.p95 > 1000 and order_res.p95 < 500:
        res.notes.append("LT-07: Support endpoint was slow (>1s p95) without stalling /api/orders (<500ms p95).")
    return res


def print_report(results: list[ScenarioResult]) -> None:
    print("\n| Scenario | Scale | Total Requests | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Errors (5xx/429) | Invariant Check |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for r in results:
        print(
            f"| {r.scenario} | {r.scale} | {r.total_requests} | {r.rps:.1f} | "
            f"{r.p50:.1f} | {r.p95:.1f} | {r.p99:.1f} | "
            f"{r.errors_5xx}/{r.errors_429} | {r.invariant_summary} |"
        )

    print("\n### Bottleneck Notes")
    any_note = False
    for r in results:
        if r.p95 > 500.0:
            print(f"- **{r.scenario}**: p95 latency ({r.p95:.1f} ms) exceeded 500 ms target.")
            any_note = True
        if r.errors_5xx > 0 or r.errors_429 > 0 or r.other_errors > 0:
            print(
                f"- **{r.scenario}**: Observed errors — 5xx={r.errors_5xx}, "
                f"429={r.errors_429}, client/transport={r.other_errors}."
            )
            any_note = True
        if not r.invariant_ok:
            print(f"- **{r.scenario}**: Invariant check failed ({r.invariant_summary}).")
            any_note = True
        for note in r.notes:
            print(f"- {note}")
            any_note = True
    if not any_note:
        print("- All selected scenarios stayed under 500 ms p95 with zero 5xx/429 errors and passed invariants.")


async def run_all(args: argparse.Namespace) -> int:
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    selected = (
        ["lt01", "lt02", "lt03", "lt04", "lt05", "lt06", "lt07"]
        if args.scenario == "all"
        else [args.scenario]
    )
    results: list[ScenarioResult] = []
    limits = build_client_limits(args.scale)

    async with httpx.AsyncClient(
        base_url=args.base_url.rstrip("/"),
        timeout=httpx.Timeout(30.0),
        limits=limits,
    ) as client:
        for name in selected:
            if stop_event.is_set():
                break
            print(f"Running {name.upper()} (scale={args.scale})...")
            if name == "lt01":
                results.append(await run_lt01(client, args.scale, args.duration, stop_event))
            elif name == "lt02":
                results.append(await run_lt02(client, args.scale))
            elif name == "lt03":
                results.append(await run_lt03(client, args.scale, args.webhook_secret))
            elif name == "lt04":
                results.append(await run_lt04(client, args.scale, args.webhook_secret, stop_event))
            elif name == "lt05":
                results.append(await run_lt05(client, args.scale, args.webhook_secret))
            elif name == "lt06":
                results.append(await run_lt06(client, args.scale, args.duration, stop_event))
            elif name == "lt07":
                results.append(await run_lt07(client, args.scale, args.duration, args.webhook_secret, stop_event))

    print_report(results)
    return 0 if all(r.invariant_ok for r in results) else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Tomato Live async load-test suite (LT-01..LT-07).")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument(
        "--scenario",
        default="all",
        choices=["all", "lt01", "lt02", "lt03", "lt04", "lt05", "lt06", "lt07"],
    )
    parser.add_argument("--scale", type=int, default=1)
    parser.add_argument(
        "--webhook-secret",
        default=os.environ.get("WEBHOOK_SECRET", DEFAULT_WEBHOOK_SECRET),
    )
    parser.add_argument("--duration", type=float, default=30.0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        code = asyncio.run(run_all(args))
    except KeyboardInterrupt:
        print("\nInterrupted; exited cleanly.")
        code = 130
    raise SystemExit(code)


if __name__ == "__main__":
    main()
