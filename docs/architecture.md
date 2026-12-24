# Tomato Live — Architecture & Design

---

## 1. Core Entities & Relationships

### 1.1 PostgreSQL Entities (Source of Truth)

* **`User` (`users`):** Stores actor identity (`id`), `role` (`customer`, `restaurant`, `rider`, `admin`), and timestamps.
* **`Restaurant` (`restaurants`):** `id`, `name`, `lat`, `lng` (used for distance and ETA calculations).
* **`Rider` (`riders`):** `id`, `capacity` (default `2`), `active_order_count` (bounded by `0 <= active_order_count <= capacity`).
* **`Order` (`orders`):** `id`, `customer_id`, `restaurant_id`, `assigned_rider_id` (nullable), `status` (`PLACED`, `ACCEPTED`, `READY`, `PICKED_UP`, `DELIVERED`, `CANCELLED`), `payment_status` (`PENDING`, `SUCCEEDED`, `FAILED`), `total`, `delivery_lat`, `delivery_lng`, `idempotency_key`, timestamps.
* **`OrderStatusHistory` (`order_status_history`):** Audit log recording `order_id`, `from_status`, `to_status`, `changed_by_role`, `reason`, `changed_at`.
* **`DispatchOffer` (`dispatch_offers`):** `id` (`offer_id`), `order_id`, `rider_id`, `status` (`PENDING`, `ACCEPTED`, `EXPIRED`, `REJECTED`, `CANCELLED`), `expires_at` (30s TTL), `created_at`.
* **`PaymentEvent` (`payment_events`):** Webhook idempotency log keyed by the incoming webhook `id`.

### 1.2 Redis Entities (Ephemeral / Real-Time)

* **`RiderLocation` (`riders:locations`):** Redis GEO set mapping `rider_id` → `(lng, lat)`.
* **`RiderHeartbeat` (`rider:online:<rider_id>`):** String key with a **60-second TTL**. Expiry automatically marks the rider offline.
* **`DispatchQueue` (`dispatch:queue`):** Redis List/Stream holding `order_id`s awaiting rider dispatch.
* **`TrackingChannel` (`order:track:<order_id>`):** Redis Pub/Sub channel fanning out live status and GPS updates to SSE clients.
* **`TriedRiders` (`order:tried_riders:<order_id>`):** Redis Set tracking riders already offered a given order so retries pick the next nearest rider.

### 1.3 Key Relationships

* `Customer` 1 : N `Order`
* `Restaurant` 1 : N `Order`
* `Order` 1 : N `PaymentEvent`
* `Order` 1 : N `OrderStatusHistory`
* `Order` 1 : N `DispatchOffer`
* `Rider` 1 : N `DispatchOffer`
* `Rider` 1 : N `Order` (bounded by `rider.capacity`)

---

## 2. High-Level Design (HLD)

```text
[Clients: Customer / Restaurant / Rider / Admin / Eval Suite]
                          │
                          ▼
            ┌───────────────────────────┐
            │   API Gateway / LB        │  (JWT Auth, RBAC, Validation, Rate Limit)
            └─────────────┬─────────────┘
                          │
      ┌───────────────────┼───────────────────┬───────────────────┐
      ▼                   ▼                   ▼                   ▼
┌───────────┐       ┌───────────┐       ┌───────────┐       ┌───────────┐
│ Order &   │       │ Rider     │       │ Realtime  │       │ AI Support│
│ Payment   │       │ Location  │       │ Tracking  │       │ Service   │
│ Service   │       │ Service   │       │ Gateway   │       │ (Tool-Use)│
│(M2,M6,M1) │       │   (M3)    │       │  (SSE)    │       │   (M7)    │
└─────┬─────┘       └─────┬─────┘       └─────▲─────┘       └─────┬─────┘
      │                   │                   │                   │
      │ (Order READY)     │ (GEOADD + 60s TTL)│ (Pub/Sub)         │ (Read-only SQL)
      ▼                   ▼                   │                   │
┌───────────┐       ┌───────────┐             │                   │
│  Queue /  │       │   Redis   ├─────────────┘                   │
│  Broker   │       │(GEO, TTL, │                                 │
│(Dispatch) │       │  Pub/Sub) │                                 │
└─────┬─────┘       └─────▲─────┘                                 │
      │                   │ (GEOSEARCH nearest riders)            │
      ▼                   │                                       │
┌─────────────────────────┴─┐                                     │
│  Async Dispatch Worker    │  (30s offer timeout & fallback)     │
│           (M4)            │                                     │
└─────────────┬─────────────┘                                     │
              │ (Atomic Offer / Accept TX)                        │
              ▼                                                   ▼
┌───────────────────────────────────────────────────────────────────┐
│                    PostgreSQL (Source of Truth)                   │
│  orders | order_status_history | dispatch_offers | riders         │
│  restaurants | users | payment_events (idempotent webhook log)    │
└───────────────────────────────────────────────────────────────────┘

  * External Mock Payment Provider ──(Signed HMAC Webhook)──► Order & Payment Service
```

### Component Responsibilities

| Component | Requirement | Responsibility |
| :--- | :--- | :--- |
| **API Gateway / LB** | M1 + Bonus | Entry point for JWT verification, RBAC, consistent errors, OpenAPI `/docs`, and optional rate limiting. |
| **Order & Payment Service** | M2, M6 | Idempotent order creation, strict state machine transitions, HMAC webhook verification, and enqueuing `READY` orders. |
| **Rider Location Service** | M3 | High-frequency GPS ingestion (\~5s), Redis GEO writes, 60s TTL heartbeat refresh, and live ETA broadcasts. |
| **Dispatch Queue / Broker** | M4 | Decouples `order.ready` events from HTTP requests using Redis Lists/Streams. |
| **Async Dispatch Worker** | M4 | Consumes `order.ready` jobs, queries Redis GEO for nearest online riders, manages 30s offer expiry and retries. |
| **Realtime Tracking Gateway** | M5 | Serves SSE streams (`GET /api/orders/:id/track`) fed by Redis Pub/Sub. |
| **AI Support Service** | M7 | Answers order status/delay questions via read-only tool calls and classifies delay reasons for ops. |

---

## 3. Tech Stack

| Layer | Technology | Rationale |
| :--- | :--- | :--- |
| **Language & Runtime** | Python 3.12 / 3.13 | Fast iteration, native `asyncio`, ideal for AI tool calling (**M7**). |
| **Backend Framework** | FastAPI | Built-in OpenAPI `/docs`, Pydantic v2 validation, native async SSE (**M5**). |
| **Primary DB (CP)** | PostgreSQL + SQLAlchemy 2.0 (`asyncpg`) | ACID transactions and row-level locking (`SELECT ... FOR UPDATE`) prevent double assignments (**M2, M4, M6**). |
| **In-Memory / Queue (AP)** | Redis (`redis-py` async) | Unified tool for `GEOADD`/`GEOSEARCH`, 60s offline TTLs, dispatch queue, and SSE Pub/Sub (**M3, M4, M5**). |
| **Background Worker** | Dedicated `asyncio` worker loop | Consumes `dispatch:queue` and sweeps expired 30s offers without Kafka/Celery overhead. |
| **Auth & Security** | `PyJWT` + stdlib `hmac`/`hashlib` | Lightweight JWTs for 4 roles (**M1**) and constant-time HMAC-SHA256 verification (**M6**). |
| **AI Support** | Gemini 2.5 Flash (Google GenAI SDK) | Fast, low-cost function/tool calling grounded strictly on DB/Redis state (**M7**). |
| **Testing & Load Sim** | `pytest`, `pytest-asyncio`, `httpx` | Dispatch race integration tests (**G1**) and 200-order / 100-rider simulator (**G2**). |
| **Deployment** | Docker & Docker Compose | Bundles API, worker, PostgreSQL, and Redis into one reproducible setup. |

### Scaling Note (Redis Queue vs. Kafka)

A Redis queue is chosen here to keep deployment lean for a single modular deployable and the 300-order / 2-minute evaluation load. At multi-city scale with multiple independent consumers (analytics, billing, fraud, notifications), the broker layer can be swapped for Kafka to gain durable disk-backed event logs and consumer-group fan-out.

---

## 4. Detailed Design

### 4.1 Project Structure

```text
tomato-live/
├── app/
│   ├── main.py                  # FastAPI app, OpenAPI (/docs), exception handlers
│   ├── config.py                # Env vars & settings
│   ├── core/
│   │   ├── security.py          # JWT, RBAC dependencies, HMAC webhook verifier
│   │   ├── errors.py            # Custom AppError + consistent JSON error envelope
│   │   └── database.py          # Async SQLAlchemy engine & Redis client
│   ├── models/tables.py         # PostgreSQL ORM models
│   ├── schemas/contracts.py     # Pydantic v2 DTOs
│   ├── api/                     # Route modules (orders, payments, riders, tracking, support, eval_hooks)
│   ├── services/                # Business logic (order, location, dispatch, support_agent)
│   └── workers/dispatch_worker.py
├── tests/
│   ├── test_state_machine.py
│   ├── test_webhook.py
│   └── test_dispatch_races.py
├── scripts/simulator.py
├── Dockerfile
└── docker-compose.yml
```

### 4.2 Database Schema (PostgreSQL)

```sql
CREATE TABLE users (
    id          VARCHAR(64) PRIMARY KEY,
    role        VARCHAR(20) NOT NULL CHECK (role IN ('customer', 'restaurant', 'rider', 'admin')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE restaurants (
    id          VARCHAR(64) PRIMARY KEY REFERENCES users(id),
    name        VARCHAR(120) NOT NULL,
    lat         DOUBLE PRECISION NOT NULL,
    lng         DOUBLE PRECISION NOT NULL
);

CREATE TABLE riders (
    id                  VARCHAR(64) PRIMARY KEY REFERENCES users(id),
    capacity            INT NOT NULL DEFAULT 2,
    active_order_count  INT NOT NULL DEFAULT 0,
    CHECK (active_order_count >= 0 AND active_order_count <= capacity)
);

CREATE TABLE orders (
    id                  VARCHAR(64) PRIMARY KEY,
    customer_id         VARCHAR(64) NOT NULL REFERENCES users(id),
    restaurant_id       VARCHAR(64) NOT NULL REFERENCES restaurants(id),
    assigned_rider_id   VARCHAR(64) REFERENCES riders(id),
    status              VARCHAR(20) NOT NULL CHECK (
                            status IN ('PLACED', 'ACCEPTED', 'READY', 'PICKED_UP', 'DELIVERED', 'CANCELLED')
                        ),
    payment_status      VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (
                            payment_status IN ('PENDING', 'SUCCEEDED', 'FAILED')
                        ),
    total               NUMERIC(10, 2) NOT NULL CHECK (total >= 0),
    delivery_lat        DOUBLE PRECISION NOT NULL,
    delivery_lng        DOUBLE PRECISION NOT NULL,
    idempotency_key     VARCHAR(128) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (customer_id, idempotency_key)
);

CREATE TABLE order_status_history (
    id              BIGSERIAL PRIMARY KEY,
    order_id        VARCHAR(64) NOT NULL REFERENCES orders(id),
    from_status     VARCHAR(20),
    to_status       VARCHAR(20) NOT NULL,
    changed_by_role VARCHAR(20) NOT NULL,
    reason          TEXT,
    changed_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE dispatch_offers (
    id          VARCHAR(64) PRIMARY KEY,
    order_id    VARCHAR(64) NOT NULL REFERENCES orders(id),
    rider_id    VARCHAR(64) NOT NULL REFERENCES riders(id),
    status      VARCHAR(20) NOT NULL CHECK (
                    status IN ('PENDING', 'ACCEPTED', 'EXPIRED', 'REJECTED', 'CANCELLED')
                ),
    expires_at  TIMESTAMPTZ NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_offers_rider_pending ON dispatch_offers (rider_id, status, expires_at);
CREATE INDEX idx_offers_order ON dispatch_offers (order_id, status);

CREATE TABLE payment_events (
    id              VARCHAR(128) PRIMARY KEY,
    order_id        VARCHAR(64) NOT NULL REFERENCES orders(id),
    event_type      VARCHAR(50) NOT NULL,
    amount          NUMERIC(10, 2) NOT NULL,
    processed_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 4.3 Atomic Offer Acceptance Transaction (Zero Double-Assignment)

```sql
BEGIN;

SELECT * FROM dispatch_offers WHERE id = :offer_id AND rider_id = :rider_id FOR UPDATE;
-- Verify status = 'PENDING' AND expires_at > NOW()

SELECT * FROM orders WHERE id = :order_id FOR UPDATE;
-- Verify assigned_rider_id IS NULL AND status = 'READY'

SELECT * FROM riders WHERE id = :rider_id FOR UPDATE;
-- Verify active_order_count < capacity

UPDATE dispatch_offers SET status = 'ACCEPTED' WHERE id = :offer_id;
UPDATE dispatch_offers SET status = 'CANCELLED' WHERE order_id = :order_id AND id != :offer_id AND status = 'PENDING';
UPDATE orders SET assigned_rider_id = :rider_id, updated_at = NOW() WHERE id = :order_id;
UPDATE riders SET active_order_count = active_order_count + 1 WHERE id = :rider_id;

COMMIT;
```

### 4.4 Environment Variables

```env
DATABASE_URL=postgresql+asyncpg://postgres:postgres@db:5432/tomato
REDIS_URL=redis://redis:6379/0
JWT_SECRET=<strong-random-secret>
WEBHOOK_SECRET=whsec_aiopen_r2_test
ENABLE_EVAL_HOOKS=true
GEMINI_API_KEY=<your-gemini-key>
```
