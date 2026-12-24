# Tomato Live — Requirements Specification

> **Track:** Software Engineer (Backend) · Build\
> **Problem:** Order dispatch and live tracking backend for Tomato (50,000 orders/day in one city).\
> **Deployment note:** Frontend is optional; the automated evaluator tests the live API directly.

---

## 1. Functional Requirements

### 1.1 Authentication & Role Management (M1)

* **JWT Authentication:** Issue and verify JWT tokens for four distinct roles: `customer`, `restaurant`, `rider`, and `admin`.
* **Role-Based Access Control (RBAC):** Restrict endpoints so each role can only perform permitted actions (e.g., only a rider can accept their own offer; only a restaurant or admin can mark food ready).
* **Input Validation:** Validate all request payloads and query/path parameters.
* **Consistent Error Format:** Return all API errors in a single, standardized JSON envelope.

### 1.2 Order Management & State Machine (M2)

* **Idempotent Order Creation:** `POST /api/orders` must require an `Idempotency-Key` header so duplicate or retried requests return the original order instead of creating duplicates.
* **Order Data Contract:** Order JSON responses must include `id`, `status`, and `total`.
* **Strict State Machine:** Enforce only legal status transitions: `PLACED` → `ACCEPTED` → `READY` → `PICKED_UP` → `DELIVERED` (plus defined cancellation rules). Reject illegal jumps.
* **Status Updates & Retrieval:** Expose `POST /api/orders/:id/status` to transition states and `GET /api/orders/:id` to fetch current order details.

### 1.3 Payment Processing (M6)

* **Signed Webhook Ingestion:** Expose `POST /api/payments/webhook` accepting: `{"id", "type": "payment.succeeded", "data": {"order_id", "amount"}}`.
* **Signature Verification:** Verify the `X-Signature` header formatted as `t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>` using the secret `whsec_aiopen_r2_test`. Reject forged or invalid signatures.
* **Idempotent Webhook Handling:** Track processed webhook `id`s so replayed webhooks are safely ignored without double-processing.
* **Payment Gating:** Prevent an order from transitioning to `ACCEPTED` until its payment has succeeded.

### 1.4 Rider Location Ingestion (M3)

* **High-Frequency Pings:** Expose `POST /api/riders/:id/location` to accept rider GPS updates every \~5 seconds.
* **Geospatial Storage:** Store locations efficiently using a geo-capable store (Redis GEO or PostGIS) to support fast nearest-rider radius queries.
* **Automatic Offline Detection:** Mark any rider who has not sent a location ping in **60 seconds** as offline so they stop receiving dispatch offers.

### 1.5 Async Dispatch Engine (M4)

* **Queue-Driven Architecture:** Trigger dispatch via a background worker reading from a queue when an order becomes `READY`—never execute matching inside the HTTP request lifecycle.
* **Nearest-Rider Matching:** Find the nearest available online rider within a search radius and send them a delivery offer.
* **Offer Timeout & Fallback:** Give the rider **30 seconds** to accept (`POST /api/riders/:id/offers/:offerId/accept`). If ignored or expired, automatically route the offer to the next nearest available rider.
* **List Active Offers:** Expose `GET /api/riders/:id/offers` returning `{"offers": [{"offer_id", "order_id"}]}`.
* **Concurrency & Capacity Safety:** Under parallel load (tested at 100 riders and 300 orders in 2 minutes), guarantee **zero double-assignments** (one order cannot go to two riders) and **never exceed a rider's max capacity** (e.g., 2 concurrent orders).

### 1.6 Live Tracking & ETA (M5)

* **Realtime Stream:** Provide `GET /api/orders/:id/track` using **Server-Sent Events (SSE)** (or a documented WebSocket channel) where customers subscribe to their order.
* **Live Updates:** Push rider coordinates, order status changes, and a continuously updating, sensible ETA in real time.

### 1.7 AI Customer Support (M7)

* **Grounded Q&A:** Expose `POST /api/support/ask` to answer customer questions like `"where is my order?"` and `"why is it late?"`.
* **Tool Calling:** Fetch live order state and location via tool/function calls against the database—never invent or hallucinate order statuses.
* **Delay Classification:** Classify delay reasons for operations teams.

### 1.8 Evaluation & Test Hooks

* **Actor Seeding Endpoint:** Expose `POST /api/eval/actors` (gated behind an environment flag on deployment).
  * **Input:** `{"riders": n, "restaurants": n, "customers": n, "near": {"lat", "lng"}, "rider_capacity": 2}`
  * **Output:** `{"riders": [{"id", "token", "capacity"}], "restaurants": [{"id", "token"}], "customers": [{"id", "token"}]}`
* **OpenAPI Documentation:** Serve interactive API documentation at `/docs`.

### 1.9 Good-to-Have & Bonus Features (Optional)

* **G1:** Integration tests covering dispatch race conditions.
* **G2:** Simulator script generating 200 orders and 100 moving riders.
* **Bonus (+30 pts):** Batching 2 orders on one route to a single rider, surge-aware assignment, and API rate limiting.

---

## 2. Non-Functional Requirements

### 2.1 Performance & Latency

* **Low-latency location ingestion:** Rider GPS pings arrive roughly every 5 seconds per rider; writes must be non-blocking and fast (Redis GEO) so ingestion does not choke PostgreSQL.
* **Fast dispatch turnaround:** Once an order becomes `READY`, the nearest rider should be identified and offered the order within seconds via an async queue worker.
* **Realtime streaming latency:** SSE updates should push status changes and rider coordinates to customers promptly without heavy polling.

### 2.2 Scalability & Throughput

* **Baseline volume:** Designed conceptually for **50,000 orders/day** in one city.
* **Burst/test throughput:** Must handle the evaluator's concurrency load of **100 riders and 300 orders within 2 minutes**.
* **Efficient geospatial queries:** Radius/nearest-rider lookups must avoid full-table scans on every dispatch.

### 2.3 Consistency, Concurrency & Data Integrity

* **Strict mutual exclusion on dispatch:** Zero double-assignments and strict rider capacity enforcement under parallel dispatch.
* **Idempotency:** Both `POST /api/orders` (`Idempotency-Key`) and `POST /api/payments/webhook` (webhook `id`) must be safe against retries and duplicate deliveries.
* **State machine integrity:** Illegal order status jumps must be rejected atomically.

### 2.4 Availability & Fault Tolerance

* **Automatic offline handling:** Riders silent for **60 seconds** automatically drop out of the active pool via TTL expiry.
* **Offer timeout & retry:** Unaccepted offers expire after **30 seconds** and automatically dispatch to the next nearest rider.
* **Queue decoupling:** Pending `READY` orders stay safely in the queue if the dispatch worker restarts or lags briefly.

### 2.5 Security

* **Authentication & RBAC:** JWT-based auth separating `customer`, `restaurant`, `rider`, and `admin` permissions.
* **Webhook integrity:** HMAC-SHA256 signature verification (`X-Signature`) over `<t>.<raw_body>` to block forged or tampered payment events.
* **Safe evaluation hooks:** Gate `/api/eval/actors` behind `ENABLE_EVAL_HOOKS=true`.
* **Rate limiting (Bonus):** Protect high-frequency or public endpoints from abuse.

### 2.6 Observability, Maintainability & Testability

* **Modular architecture:** Clear separation between Order API, Dispatch Worker, Location Ingestion, and Realtime Gateway inside one deployable.
* **API Documentation:** OpenAPI/Swagger docs served at `/docs` plus a clear README.
* **Automated testing:** Integration tests targeting dispatch race conditions and concurrency.
* **AI Grounding:** AI support must rely strictly on tool calls to real database state rather than hallucinating statuses.

---

## 3. CAP Theorem Tradeoffs

| Subsystem | CAP Choice | Rationale | Tradeoff Accepted |
| :--- | :--- | :--- | :--- |
| **Order Dispatch & Acceptance** | **CP** *(Consistency + Partition Tolerance)* | Double-assigning an order or exceeding rider capacity violates the core business invariant. | If the DB/lock is unreachable during a partition, offer acceptance fails/retries rather than risking double assignment. |
| **Order State Machine & Payments** | **CP** *(Consistency + Partition Tolerance)* | Orders cannot be `ACCEPTED` on stale payment data, and idempotency logs must not be lost. | Slight latency/unavailability during a DB hiccup is safer than duplicate charges or illegal transitions. |
| **Rider Location Pings & Live Tracking** | **AP** *(Availability + Partition Tolerance)* | GPS pings arrive every 5 seconds; showing a position from 3–5 seconds ago is acceptable for map/ETA display. | Temporary staleness or slightly out-of-order coordinates during a network blip—self-heals on the next ping. |
| **AI Support Q&A** | **CP** *(Read from primary/authoritative store)* | The brief strictly forbids inventing a status; reporting a brief fetch error is better than giving stale delivery state. | Slightly slower response compared to reading from a lagging cache. |

---

## 4. Evaluation Checklist (100 Base + 30 Bonus)

| Area | What Evaluators Test | Points |
| :--- | :--- | :--- |
| API design and auth | Roles, validation, errors, `/docs` | 10 |
| State machine and idempotency | Illegal transitions rejected, no duplicate orders | 15 |
| Location store | Efficient writes, nearest-rider queries, offline detection | 10 |
| Dispatch under concurrency | 100 riders, 300 orders in 2 minutes, zero double assignment | 20 |
| Realtime tracking and ETA | Events arrive, ETA sensible | 15 |
| Payment webhook | Forged and replayed webhooks rejected | 10 |
| AI support | Grounded answers, no invented status | 10 |
| Engineering | Tests, deployment, docs | 10 |
| Bonus | Any bonus feature working live | +30 |
