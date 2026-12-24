# AGENTS.md — Tomato Live Engineering Rules

Before writing or modifying **any** code, read the specification files in `docs/`:
- `docs/requirements.md` — Functional (M1–M7, G1–G2) and non-functional requirements
- `docs/architecture.md` — Core entities, HLD, CAP tradeoffs, and detailed design
- `docs/api-spec.md` — Exact REST/SSE contracts, headers, and error formats

All implementations **must** strictly follow the tech stack, folder structure, API contracts, and concurrency invariants defined below.

---

## 1. Strict Tech Stack

Use **only** these approved technologies. Do not swap frameworks, databases, or message brokers without explicit user approval.

- **Language & Runtime:** Python 3.12 / 3.13 (`asyncio`)
- **API Framework:** FastAPI + Pydantic v2 (auto-served OpenAPI docs at `/docs`)
- **Primary Database (CP):** PostgreSQL 16+ with SQLAlchemy 2.0 (async) + `asyncpg`
- **In-Memory Store, Queue & Pub/Sub (AP):** Redis 7+ (`redis-py` async)
  - `riders:locations` (GEO)
  - `rider:online:<rider_id>` (String with `EX 60` TTL)
  - `dispatch:queue` (List/Stream for async dispatch)
  - `order:track:<order_id>` (Pub/Sub for SSE)
  - `order:tried_riders:<order_id>` (Set with 1h TTL)
- **Background Worker:** Dedicated `asyncio` loop in `app/workers/dispatch_worker.py` (no Kafka, RabbitMQ, or Celery)
- **Auth & Security:** PyJWT + Python stdlib `hmac` / `hashlib` (`hmac.compare_digest`)
- **AI Support (M7):** Gemini 2.5 Flash via official Google GenAI SDK with read-only tool calling
- **Testing & Simulation:** `pytest`, `pytest-asyncio`, `httpx`
- **Deployment:** Docker & Docker Compose (`api`, `worker`, `db`, `redis`)

---

## 2. Required Folder Structure

Keep the codebase as a single modular monolith matching this exact layout. Do not dump business logic into route handlers or create ad-hoc top-level folders.

```text
tomato-live/
├── AGENTS.md
├── docs/
│   ├── requirements.md
│   ├── architecture.md
│   └── api-spec.md
├── app/
│   ├── main.py                  # FastAPI app, /docs, exception handlers, lifespan
│   ├── config.py                # Env vars via Pydantic Settings
│   ├── core/
│   │   ├── security.py          # JWT encode/decode, RBAC deps, HMAC webhook verifier
│   │   ├── errors.py            # AppError + standardized JSON error envelope
│   │   └── database.py          # Async SQLAlchemy engine, session factory, Redis client
│   ├── models/
│   │   └── tables.py            # SQLAlchemy ORM models
│   ├── schemas/
│   │   └── contracts.py         # Pydantic v2 request/response schemas
│   ├── api/
│   │   ├── orders.py            # POST /orders, GET /orders/{id}, POST /orders/{id}/status
│   │   ├── payments.py          # POST /payments/webhook
│   │   ├── riders.py            # POST /riders/{id}/location, GET /riders/{id}/offers, POST /offers/{offerId}/accept
│   │   ├── tracking.py          # GET /orders/{id}/track (SSE)
│   │   ├── support.py           # POST /support/ask
│   │   └── eval_hooks.py        # POST /eval/actors (env-flag gated)
│   ├── services/
│   │   ├── order_service.py     # State machine rules, idempotency, payment gating
│   │   ├── location_service.py  # Redis GEOADD, 60s TTL heartbeat, Haversine ETA
│   │   ├── dispatch_service.py  # Atomic offer creation, acceptance TX, expiration logic
│   │   └── support_agent.py     # Gemini tool definitions & delay classifier
│   └── workers/
│       └── dispatch_worker.py   # Redis queue consumer + 30s offer timeout sweeper
├── tests/
│   ├── test_state_machine.py
│   ├── test_webhook.py
│   └── test_dispatch_races.py   # G1: Parallel dispatch & capacity race tests
├── scripts/
│   └── simulator.py             # G2: 200 orders + 100 moving riders simulator
├── Dockerfile
├── docker-compose.yml
└── README.md
```
