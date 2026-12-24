# Tomato Live — API Specification

* **Base URL:** `/api`
* **OpenAPI / Swagger Docs:** `/docs`
* **Auth Header:** `Authorization: Bearer <jwt_token>`
  * JWT payload: `{"sub": "<actor_id>", "role": "customer" | "restaurant" | "rider" | "admin", "exp": ...}`

---

## 1. Consistent Error Envelope

All `4xx` and `5xx` responses return:

```json
{
  "error": {
    "code": "INVALID_STATE_TRANSITION",
    "message": "Cannot transition order from PLACED to DELIVERED.",
    "details": {
      "current_status": "PLACED",
      "requested_status": "DELIVERED"
    }
  }
}
```

**Status Codes:** `200`/`201` Success · `400` Validation error · `401` Invalid/missing JWT or webhook signature · `403` Role mismatch · `404` Not found · `409` Illegal transition / conflict / capacity exceeded · `429` Rate limited (bonus).

---

## 2. Evaluation Hook

### `POST /api/eval/actors`

Gated behind `ENABLE_EVAL_HOOKS=true` (returns `404` when disabled).

* **Request Body:**

```json
{
  "riders": 10,
  "restaurants": 2,
  "customers": 5,
  "near": { "lat": 12.9716, "lng": 77.5946 },
  "rider_capacity": 2
}
```

* **Response (`201 Created`):**

```json
{
  "riders": [{ "id": "r_1", "token": "eyJ...", "capacity": 2 }],
  "restaurants": [{ "id": "rest_1", "token": "eyJ..." }],
  "customers": [{ "id": "c_1", "token": "eyJ..." }]
}
```

---

## 3. Orders (M2)

### `POST /api/orders`

Creates a new order idempotently.

* **Auth:** `customer` (or `admin`)
* **Required Header:** `Idempotency-Key: <unique-string>`
* **Request Body:**

```json
{
  "restaurant_id": "rest_1",
  "items": [{ "name": "Margherita Pizza", "qty": 2, "price": 250 }],
  "total": 500,
  "delivery_location": { "lat": 12.9750, "lng": 77.6000 }
}
```

* **Response (`201 Created` for new, `200 OK` for duplicate key):** *(Must include `id`, `status`, and `total`.)*

```json
{
  "id": "ord_123",
  "customer_id": "c_1",
  "restaurant_id": "rest_1",
  "status": "PLACED",
  "total": 500,
  "payment_status": "PENDING",
  "assigned_rider_id": null,
  "created_at": "2026-12-24T18:15:00Z"
}
```

### `GET /api/orders/:id`

Fetches current order state and assignment details.

* **Auth:** Owning `customer`, owning `restaurant`, assigned `rider`, or `admin`.
* **Response (`200 OK`):** Same Order JSON (plus `eta_minutes` when a rider is assigned).

### `POST /api/orders/:id/status`

Transitions an order through the strict state machine.

* **Role Rules:**
  * `PLACED` → `ACCEPTED` (`restaurant`/`admin`) — requires `payment_status == SUCCEEDED` (else `409`).
  * `ACCEPTED` → `READY` (`restaurant`/`admin`) — enqueues `order_id` to `dispatch:queue`.
  * `READY` → `PICKED_UP` (assigned `rider`/`admin`).
  * `PICKED_UP` → `DELIVERED` (assigned `rider`/`admin`) — decrements `rider.active_order_count`.
  * `PLACED`/`ACCEPTED` → `CANCELLED` (permitted roles only).
* **Request Body:**

```json
{
  "status": "READY",
  "reason": "Food packed and waiting at counter"
}
```

* **Response (`200 OK`):** Updated Order JSON.

---

## 4. Payments Webhook (M6)

### `POST /api/payments/webhook`

Receives signed payment events from the mock payment provider.

* **Auth:** None (verified via HMAC-SHA256 signature).
* **Required Header:** `X-Signature: t=<unix_seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>`
  * Secret configured on deployment: `whsec_aiopen_r2_test`.
* **Request Body:**

```json
{
  "id": "evt_987",
  "type": "payment.succeeded",
  "data": {
    "order_id": "ord_123",
    "amount": 500
  }
}
```

* **Response (`200 OK`):**

```json
{
  "received": true,
  "event_id": "evt_987",
  "order_id": "ord_123"
}
```

* Duplicate webhook `id`s return `200 OK` with `{"status": "already_processed"}` without mutating state. Forged/missing signatures return `401 Unauthorized`.

---

## 5. Riders & Dispatch (M3, M4)

### `POST /api/riders/:id/location`

Ingests high-frequency GPS pings (\~every 5s), refreshes 60s online TTL, and publishes ETA updates.

* **Auth:** `rider` (matching `:id`) or `admin`.
* **Request Body:**

```json
{
  "lat": 12.9721,
  "lng": 77.5952,
  "timestamp": "2026-12-24T18:16:00Z"
}
```

* **Response (`200 OK`):** `{"status": "ok", "rider_id": "r_1"}`

### `GET /api/riders/:id/offers`

Lists active (`PENDING`, non-expired) dispatch offers for a rider.

* **Auth:** `rider` (matching `:id`) or `admin`.
* **Response (`200 OK`):**

```json
{
  "offers": [
    { "offer_id": "off_456", "order_id": "ord_123" }
  ]
}
```

### `POST /api/riders/:id/offers/:offerId/accept`

Atomically accepts a pending offer inside a PostgreSQL transaction with row-level locks.

* **Auth:** `rider` (matching `:id`) or `admin`.
* **Response (`200 OK`):**

```json
{
  "offer_id": "off_456",
  "order_id": "ord_123",
  "rider_id": "r_1",
  "status": "ACCEPTED"
}
```

* Returns `409 Conflict` if expired, already assigned to another rider, or rider is at max capacity.

---

## 6. Live Tracking (M5)

### `GET /api/orders/:id/track` *(SSE)*

Streams live status changes, rider coordinates, and updating ETAs.

* **Auth:** Owning `customer`, owning `restaurant`, assigned `rider`, or `admin`.
* **Headers:** `Content-Type: text/event-stream`, `Cache-Control: no-cache`, `Connection: keep-alive`
* **Streamed Events:**

```text
event: status
data: {"order_id": "ord_123", "status": "READY", "timestamp": "2026-12-24T18:16:10Z"}

event: location
data: {"order_id": "ord_123", "rider_id": "r_1", "lat": 12.9721, "lng": 77.5952, "eta_minutes": 8}
```

---

## 7. AI Support (M7)

### `POST /api/support/ask`

Answers order status and delay questions strictly from live database/Redis tool calls.

* **Auth:** `customer` or `admin`.
* **Request Body:**

```json
{
  "order_id": "ord_123",
  "question": "Where is my order and why is it late?"
}
```

* **Response (`200 OK`):**

```json
{
  "order_id": "ord_123",
  "answer": "Your order is currently READY and waiting for a rider to accept pickup. It has been ready for 4 minutes.",
  "delay_classification": "DISPATCH_WAITING_FOR_RIDER",
  "sources": {
    "status": "READY",
    "assigned_rider_id": null,
    "ready_since": "2026-12-24T18:16:10Z"
  }
}
```

* **Delay Classifications:** `NONE`, `PAYMENT_PENDING`, `RESTAURANT_PREP_DELAY`, `DISPATCH_WAITING_FOR_RIDER`, `TRANSIT_DELAY`.
