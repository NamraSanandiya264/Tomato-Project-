# Tomato Live

Tomato Live is an asynchronous order dispatch and live tracking backend built as a Python modular monolith with FastAPI, PostgreSQL 16 (SQLAlchemy 2.0 + `asyncpg`), Redis 7, and Gemini AI support. The system separates **CP** (Consistency + Partition Tolerance) transactional state—order state machine transitions, idempotent order/webhook ingestion, and row-locked `SELECT ... FOR UPDATE` offer acceptance in PostgreSQL to guarantee zero double-assignments and strict rider capacity enforcement—from **AP** (Availability + Partition Tolerance) real-time workloads—high-frequency rider GPS ingestion (`riders:locations` GEO + 60s `rider:online:<id>` TTL heartbeats), decoupled `dispatch:queue` matching, and Redis Pub/Sub live SSE tracking streams.

---

## Local Setup (Docker Compose)

1. Copy the environment template and adjust values if needed:
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL, Redis, the FastAPI server, and the async dispatch worker:
   ```bash
   docker compose up --build
   ```
3. Open interactive Swagger / OpenAPI docs at `http://localhost:8000/docs` (healthcheck at `http://localhost:8000/health`).

---

## Environment Variables

| Variable | Required | Description |
| :--- | :--- | :--- |
| `DATABASE_URL` | Yes | Async PostgreSQL connection string (`postgresql+asyncpg://postgres:postgres@db:5432/tomato`) |
| `REDIS_URL` | Yes | Redis connection URL (`redis://redis:6379/0`) |
| `JWT_SECRET` | Yes | Secret key used to sign/verify HS256 JWTs |
| `WEBHOOK_SECRET` | Yes | HMAC-SHA256 webhook secret (`whsec_aiopen_r2_test`) |
| `ENABLE_EVAL_HOOKS` | Yes | Gates `POST /api/eval/actors` (`true` to enable, `false` returns `404`) |
| `GEMINI_API_KEY` | Yes | Google GenAI API key for `POST /api/support/ask` (falls back to grounded DB answers if unset) |
| `RATE_LIMIT_PER_MIN` | No | Per-IP fixed-window Redis rate limit per minute (default `10000`; excludes `/docs`, `/openapi.json`, `/health`) |

---

## API Endpoints & SSE Contract

All `4xx`/`5xx` errors use the standardized envelope `{"error": {"code", "message", "details"}}`.

| Method & Path | Auth / Role | Purpose |
| :--- | :--- | :--- |
| `POST /api/eval/actors` | `ENABLE_EVAL_HOOKS=true` | Seed riders, restaurants, and customers with signed JWTs (`201`) |
| `POST /api/orders` | `customer`, `admin` + `Idempotency-Key` | Idempotent order creation (`201` new, `200` retry) |
| `GET /api/orders/{order_id}` | Owner `customer`/`restaurant`, assigned `rider`, `admin` | Fetch order state and assignment details |
| `POST /api/orders/{order_id}/status` | Role-gated state machine | Transition `PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED` / `CANCELLED`; enqueues `READY` orders to `dispatch:queue` |
| `POST /api/payments/webhook` | `X-Signature: t=<unix>,v1=<hex>` | HMAC-SHA256 verified, idempotent payment webhook (`200 already_processed` on replay) |
| `POST /api/riders/{rider_id}/location` | Matching `rider`, `admin` | Store GPS in Redis GEO, refresh 60s online TTL, publish live ETAs |
| `GET /api/riders/{rider_id}/offers` | Matching `rider`, `admin` | List active (`PENDING`, non-expired) dispatch offers |
| `POST /api/riders/{rider_id}/offers/{offer_id}/accept` | Matching `rider`, `admin` | Atomically accept offer under row locks (`dispatch_offers → orders → riders`) |
| `GET /api/orders/{order_id}/track` | Owner, assigned `rider`, `admin` | SSE stream (`text/event-stream`) emitting `event: status`, `event: location`, and `: keep-alive` comments |
| `POST /api/support/ask` | Owning `customer`, `admin` | Grounded Q&A via read-only DB/Redis tool calls + deterministic delay classification |

### SSE Tracking Stream (`GET /api/orders/{order_id}/track`)

```text
event: status
data: {"order_id": "ord_123", "status": "READY", "timestamp": "2026-12-24T18:16:10Z", "eta_minutes": 8}

event: location
data: {"order_id": "ord_123", "rider_id": "rid_1", "lat": 12.9721, "lng": 77.5952, "eta_minutes": 6}
```

---

## Running Tests (`pytest`)

With PostgreSQL and Redis running and configured in `.env` (using `localhost` for local `.venv` runs):

```bash
.venv/bin/pytest -v
```

Covers:
- `tests/test_state_machine.py` — idempotency, state transitions, payment gating, RBAC, and `429` rate limiting
- `tests/test_webhook.py` — HMAC signature verification, tampered body, stale timestamp (>300s), and replay idempotency
- `tests/test_dispatch_races.py` — concurrent zero double-assignment, strict rider capacity enforcement, offline filtering, and 30s timeout fallback

---

## Running the Load Simulator (`scripts/simulator.py`)

Start the API (`uvicorn app.main:app --port 8000`) and dispatch worker (`python -m app.workers.dispatch_worker`), or run `docker compose up --build`, then execute:

```bash
.venv/bin/python scripts/simulator.py --base-url http://localhost:8000
```

This seeds **100 moving riders**, **10 restaurants**, and **50 customers**, creates and pays **200 orders**, polls/accepts offers concurrently, completes deliveries, and verifies **0 double-assignments** and **0 capacity violations**.
