# Tomato Live

Tomato Live is a full-stack, real-time food delivery order, dispatch, live tracking, and AI support platform.

The backend is built as a Python modular monolith using **FastAPI**, **PostgreSQL 16** (SQLAlchemy 2.0 async + `asyncpg`), **Redis 7**, and **Gemini 2.5 Flash**. It separates **CP** (Consistency + Partition Tolerance) transactional state—order state machine transitions, idempotent order/webhook ingestion, and row-locked `SELECT ... FOR UPDATE` offer acceptance in PostgreSQL to guarantee zero double-assignments and strict rider capacity enforcement—from **AP** (Availability + Partition Tolerance) real-time workloads—high-frequency rider GPS ingestion (`riders:locations` GEO + 60s `rider:online:<id>` TTL heartbeats), decoupled `dispatch:queue` matching, and Redis Pub/Sub live SSE tracking streams.

The frontend (`frontend/`) is a **React 18 + Vite + Tailwind CSS** application providing a multi-page **Swiggy/Zomato-style experience** for customers, riders, and restaurants (with live browser geolocation), plus a legacy 3-column **Live Demo Ops Console** at `/console`.

---

## Tech Stack

- **Backend:** Python 3.12 / 3.13 (`asyncio`), FastAPI, Pydantic v2, OpenAPI (`/docs`)
- **Primary Database (CP):** PostgreSQL 16 with SQLAlchemy 2.0 (async) + `asyncpg`
- **In-Memory Store, Queue & Pub/Sub (AP):** Redis 7 (`redis-py` async)
- **Background Worker:** Dedicated `asyncio` loop (`app/workers/dispatch_worker.py`)
- **Auth & Security:** PyJWT (`HS256` RBAC), stdlib `hashlib.scrypt` password hashing, HMAC-SHA256 webhook verification (`hmac.compare_digest`)
- **AI Support:** Gemini 2.5 Flash via the official Google GenAI SDK (`google-genai`) with read-only tool calling
- **Frontend:** React 18, Vite, Tailwind CSS, `react-router-dom`, `lucide-react`
- **Testing & Load Testing:** `pytest`, `pytest-asyncio`, `httpx`
- **Deployment:** Docker & Docker Compose (`api`, `worker`, `db`, `redis`), Railway (backend), Vercel-ready SPA (`frontend/vercel.json`)

---

## Key Features

### Backend
- **Race-Safe Idempotent Orders:** `POST /api/orders` requires `Idempotency-Key` (`201` on creation, `200` on replay) backed by a unique `(customer_id, idempotency_key)` constraint and `IntegrityError` recovery. Enforces server-side total validation (`sum(item.price * item.qty) == total`).
- **Row-Locked State Machine & Payment Gating:** `PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED` (plus `CANCELLED`) under `SELECT ... FOR UPDATE`. Blocks `PLACED → ACCEPTED` until paid (`409 PAYMENT_REQUIRED`). Cancellations automatically cancel live `PENDING` offers and safely decrement rider `active_order_count`.
- **HMAC-SHA256 Payment Webhooks:** `POST /api/payments/webhook` validates raw-body signatures (`X-Signature: t=<unix>,v1=<hex>`), enforces a 300s replay window, deduplicates events in `payment_events`, and verifies exact `Decimal` amount equality before updating payment status.
- **Geospatial Rider Dispatch & 3-Loop Worker:**
  - Stores rider coordinates in Redis GEO (`riders:locations`) with 60s TTL heartbeats (`rider:online:<id>`).
  - Batched `MGET` online filtering without an artificial `count` limit so offline or busy riders cannot crowd out available riders farther away.
  - Atomic `dispatch_offers → orders → riders` locking counts both `active_order_count` and unexpired `PENDING` offers against rider capacity.
  - Partial unique index `idx_one_pending_offer_per_order` guarantees at most one live `PENDING` offer per order.
  - Worker (`dispatch_worker.py`) runs three concurrent loops: dispatch queue consumer, 30s offer timeout sweeper, and 5s stuck-order recovery with Redis dedup (`dispatch:queued:<id>`) and `tried_riders` cooldown resets.
- **Race-Free SSE Live Tracking:** `GET /api/orders/{order_id}/track` subscribes to Redis Pub/Sub **before** reading the initial snapshot via a short-lived DB session (releasing the connection before streaming). Emits `status`, `location`, and `: keep-alive` events every 15s with `X-Accel-Buffering: no`.
- **Grounded AI Support Agent:** `POST /api/support/ask` uses Gemini 2.5 Flash with two read-only tools (`get_order_details`, `get_live_eta`), deterministic delay classification (`PAYMENT_PENDING`, `RESTAURANT_PREP_DELAY`, `DISPATCH_WAITING_FOR_RIDER`, `TRANSIT_DELAY`, `NONE`), short-lived DB sessions, and a `15.0s` timeout fallback.
- **Multi-User Auth & Discovery:** Email/password registration and login (`scrypt` + HS256 JWT), public restaurant listing, role-scoped order lists, and customer-authenticated mock checkout (`POST /api/payments/checkout`).
- **Rate Limiting & Cloud Readiness:** Pure ASGI Redis fixed-window rate limiter (exempts `/docs`, `/openapi.json`, `/health`, `/api/eval/actors`, and high-frequency rider endpoints), configurable `CORSMiddleware` (`CORS_ORIGINS`), Railway `postgres://` / `postgresql://` URL normalization, PostgreSQL pool (`pool_size=20`, `max_overflow=30`), and Redis pool (`max_connections=1000`).

### Frontend (`frontend/`)
- **Role-Based Auth (`/login`, `/signup`):** Sign up or sign in as a **Customer**, **Rider** (default capacity `2`), or **Restaurant** (shares live location via browser Geolocation API).
- **Customer App (`/`, `/restaurants/:id`, `/checkout`, `/orders`, `/orders/:id`):** Browse restaurants, manage cart, place orders with live browser location, view order history, track deliveries live over SSE, and ask the AI support agent.
- **Rider Partner Portal (`/rider`):** Online/Offline toggle, live browser GPS sharing with 5s auto-ping, and tabs for Offers, Active deliveries, and Completed orders.
- **Restaurant Kitchen Portal (`/restaurant`):** 4-column Kanban board auto-refreshing every 4s.
- **Legacy Ops Demo Console (`/console`):** 3-column console with customizable actor seeding, random per-rider GPS placement, multi-actor switching, Web Crypto HMAC-SHA256 webhook payment simulator, auto-highlight of offered riders, SSE stepper, AI support Q&A, and live API/SSE event log.

---

## Project Structure

```text
tomato-live/
├── AGENTS.md
├── docs/
│   ├── requirements.md
│   ├── architecture.md
│   └── api-spec.md
├── app/
│   ├── main.py                  # FastAPI app, CORS, /docs, /health, root /
│   ├── config.py                # Pydantic Settings env config
│   ├── core/
│   │   ├── database.py          # Async SQLAlchemy engine, URL normalization, Redis pool
│   │   ├── errors.py            # AppError + standardized JSON error envelope
│   │   ├── rate_limit.py        # Redis fixed-window ASGI rate limiter
│   │   └── security.py          # JWT, RBAC deps, scrypt hashing, HMAC verifier
│   ├── models/tables.py         # SQLAlchemy ORM models & indexes
│   ├── schemas/contracts.py     # Pydantic v2 request/response schemas
│   ├── api/                     # auth, restaurants, orders, payments, riders, tracking, support, eval_hooks
│   ├── services/                # order_service, location_service, dispatch_service, support_agent
│   └── workers/dispatch_worker.py
├── frontend/                    # React 18 + Vite + Tailwind CSS app
│   └── src/
│       ├── api/client.js
│       ├── context/             # AuthContext, CartContext
│       ├── pages/               # Login, Signup, DemoConsole, customer/, rider/, restaurant/
│       └── components/
├── tests/                       # test_auth, test_state_machine, test_webhook, test_dispatch_races, test_tracking
├── scripts/
│   ├── simulator.py             # 200 orders + 100 moving riders simulator
│   └── load_test.py             # 7-scenario async load-test suite (LT-01..LT-07)
├── Dockerfile
└── docker-compose.yml
```

---

## Local Setup

### 1. Backend (Docker Compose)

1. Copy the environment template and adjust values if needed:
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL, Redis, the FastAPI API server, and the async dispatch worker:
   ```bash
   docker compose up --build
   ```
3. Open interactive OpenAPI docs at `http://localhost:8000/docs` (healthcheck at `http://localhost:8000/health`).

### 2. Frontend (Vite Dev Server)

```bash
cd frontend
cp .env.example .env.local
# Set VITE_API_BASE_URL=http://localhost:8000 (or your deployed backend URL)
npm install
npm run dev
```

Open `http://localhost:5173` (or `http://localhost:5173/console` for the Ops Demo Console).

---

## Environment Variables

### Backend (`.env`)

| Variable | Required | Description |
| :--- | :--- | :--- |
| `DATABASE_URL` | Yes | Async PostgreSQL connection string (`postgresql+asyncpg://postgres:postgres@db:5432/tomato`; `postgres://` and `postgresql://` are auto-normalized) |
| `REDIS_URL` | Yes | Redis connection URL (`redis://redis:6379/0`) |
| `JWT_SECRET` | Yes | Secret key used to sign/verify HS256 JWTs |
| `WEBHOOK_SECRET` | Yes | HMAC-SHA256 webhook secret (`whsec_aiopen_r2_test`) |
| `ENABLE_EVAL_HOOKS` | Yes | Gates `POST /api/eval/actors` (`true` to enable, `false` returns `404`) |
| `GEMINI_API_KEY` | No | Google GenAI API key for `POST /api/support/ask` (falls back to grounded DB answers if unset) |
| `RATE_LIMIT_PER_MIN` | No | Per-IP fixed-window Redis rate limit per minute (default `10000`) |
| `CORS_ORIGINS` | No | Comma-separated allowed CORS origins (defaults to `*`) |

### Frontend (`frontend/.env.local`)

| Variable | Required | Description |
| :--- | :--- | :--- |
| `VITE_API_BASE_URL` | Yes | Base URL of the Tomato Live backend API |
| `VITE_WEBHOOK_SECRET` | No | Optional secret pre-filled in the `/console` payment webhook simulator |

---

## API Endpoints & SSE Contract

All `4xx`/`5xx` errors use the standardized envelope `{"error": {"code", "message", "details"}}`.

| Method & Path | Auth / Role | Purpose |
| :--- | :--- | :--- |
| `GET /` | Public | Service status & doc links (hidden from OpenAPI schema) |
| `GET /health` | Public | Health check |
| `POST /api/auth/register` | Public | Register a `customer`, `rider`, or `restaurant` account (`201`, `409` on duplicate email) |
| `POST /api/auth/login` | Public | Authenticate with email/password and receive JWT (`200`, `401` on invalid) |
| `GET /api/auth/me` | Authenticated | Fetch current user profile |
| `GET /api/restaurants` | Public | List available restaurants |
| `POST /api/eval/actors` | `ENABLE_EVAL_HOOKS=true` | Seed riders, restaurants, and customers with signed JWTs (`201`) |
| `POST /api/orders` | `customer`, `admin` + `Idempotency-Key` | Idempotent order creation (`201` new, `200` retry) |
| `GET /api/orders` | Authenticated | Role-scoped order listing (supports optional `?status=`) |
| `GET /api/orders/{order_id}` | Owner `customer`/`restaurant`, assigned `rider`, `admin` | Fetch order state and assignment details |
| `POST /api/orders/{order_id}/status` | Role-gated state machine | Transition `PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED` / `CANCELLED`; enqueues `READY` orders to `dispatch:queue` |
| `POST /api/payments/webhook` | `X-Signature: t=<unix>,v1=<hex>` | HMAC-SHA256 verified, idempotent payment webhook (`200 already_processed` on replay) |
| `POST /api/payments/checkout` | `customer` | Mock customer checkout endpoint (keeps `WEBHOOK_SECRET` server-side) |
| `POST /api/riders/{rider_id}/location` | Matching `rider`, `admin` | Store GPS in Redis GEO, refresh 60s online TTL, publish live ETAs |
| `GET /api/riders/{rider_id}/offers` | Matching `rider`, `admin` | List active (`PENDING`, non-expired) dispatch offers |
| `GET /api/riders/{rider_id}/orders` | Matching `rider`, `admin` | List active and completed orders assigned to the rider |
| `POST /api/riders/{rider_id}/offers/{offer_id}/accept` | Matching `rider`, `admin` | Atomically accept offer under row locks (`dispatch_offers → orders → riders`) |
| `GET /api/orders/{order_id}/track` | Owner, assigned `rider`, `admin` | SSE stream (`text/event-stream`) emitting `status`, `location`, and `: keep-alive` |
| `POST /api/support/ask` | Owning `customer`, `admin` | Grounded Q&A via read-only DB/Redis tool calls + deterministic delay classification |

### SSE Tracking Stream (`GET /api/orders/{order_id}/track`)

```text
event: status
data: {"order_id": "ord_123", "status": "READY", "timestamp": "2026-12-24T18:16:10Z", "eta_minutes": 8}

event: location
data: {"order_id": "ord_123", "rider_id": "rid_1", "lat": 12.9721, "lng": 77.5952, "eta_minutes": 6}
```

---

## Testing, Simulation & Load Testing

### Integration Tests (`pytest`)

With PostgreSQL and Redis running (e.g., `docker compose up -d db redis`) and `.env` pointed at `localhost`:

```bash
.venv/bin/pytest -v
```

- `tests/test_auth.py` — registration, login, `/api/auth/me`, restaurant listing, checkout, role-scoped orders
- `tests/test_state_machine.py` — idempotency, state transitions, payment gating, RBAC, rate limiting
- `tests/test_webhook.py` — HMAC verification, tampered body, stale timestamp (>300s), mismatched amount, replay deduplication
- `tests/test_dispatch_races.py` — concurrent zero double-assignment, strict rider capacity enforcement, offline filtering, 30s timeout fallback
- `tests/test_tracking.py` — 120 concurrent real SSE connections without connection pool exhaustion

### Movement & Dispatch Simulator (`scripts/simulator.py`)

With the API and dispatch worker running:

```bash
.venv/bin/python scripts/simulator.py --base-url http://localhost:8000
```

Seeds **100 moving riders**, **10 restaurants**, and **50 customers**, creates and pays **200 orders**, polls/accepts offers concurrently, completes deliveries, and verifies **0 double-assignments** and **0 capacity violations**.

### 7-Scenario Async Load Test (`scripts/load_test.py`)

```bash
.venv/bin/python scripts/load_test.py --base-url http://localhost:8000 --scenario all --scale 1 --duration 30
```

Scenarios:
- `lt01` — Rider GPS ingestion
- `lt02` — Order burst & idempotency races
- `lt03` — Payment webhook flood (valid, replay, forged, mismatched amount)
- `lt04` — Dispatch queue & worker throughput
- `lt05` — Concurrent offer acceptance & capacity races
- `lt06` — SSE connection scaling
- `lt07` — Mixed Friday-night peak (end-to-end)
