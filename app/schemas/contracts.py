"""Pydantic v2 request and response schemas matching docs/api-spec.md."""

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.tables import OrderStatus, PaymentStatus


class Location(BaseModel):
    """Geographic coordinates validated to standard WGS84 bounds."""

    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)


# ---------------------------------------------------------------------------
# Eval Hooks (POST /api/eval/actors)
# ---------------------------------------------------------------------------


class EvalActorsRequest(BaseModel):
    """Request payload for seeding evaluation actors."""

    riders: int = Field(default=0, ge=0, le=1000)
    restaurants: int = Field(default=0, ge=0, le=1000)
    customers: int = Field(default=0, ge=0, le=1000)
    near: Location
    rider_capacity: int = Field(default=2, ge=1, le=20)


class EvalRiderActor(BaseModel):
    """Seeded rider identity, JWT, and concurrent order capacity."""

    id: str
    token: str
    capacity: int


class EvalActorToken(BaseModel):
    """Seeded restaurant or customer identity and JWT."""

    id: str
    token: str


class EvalActorsResponse(BaseModel):
    """Response payload for POST /api/eval/actors."""

    riders: list[EvalRiderActor]
    restaurants: list[EvalActorToken]
    customers: list[EvalActorToken]


# ---------------------------------------------------------------------------
# Orders (M2)
# ---------------------------------------------------------------------------


class OrderItem(BaseModel):
    """Single line item in an order request."""

    name: str = Field(..., min_length=1, max_length=200)
    qty: int = Field(..., ge=1)
    price: float = Field(..., ge=0.0)


class CreateOrderRequest(BaseModel):
    """Request body for POST /api/orders."""

    restaurant_id: str = Field(..., min_length=1, max_length=64)
    items: list[OrderItem] = Field(..., min_length=1)
    total: float = Field(..., ge=0.0)
    delivery_location: Location


class OrderResponse(BaseModel):
    """Canonical Order JSON returned by order endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    customer_id: str
    restaurant_id: str
    status: OrderStatus
    total: float = Field(..., ge=0.0)
    payment_status: PaymentStatus
    assigned_rider_id: str | None = None
    created_at: datetime
    eta_minutes: int | None = None


class UpdateOrderStatusRequest(BaseModel):
    """Request body for POST /api/orders/{id}/status."""

    status: OrderStatus
    reason: str | None = Field(default=None, max_length=500)


# ---------------------------------------------------------------------------
# Payments Webhook (M6)
# ---------------------------------------------------------------------------


class PaymentWebhookData(BaseModel):
    """Nested payment event details."""

    order_id: str = Field(..., min_length=1, max_length=64)
    amount: float = Field(..., ge=0.0)


class PaymentWebhookPayload(BaseModel):
    """Signed webhook payload for POST /api/payments/webhook."""

    id: str = Field(..., min_length=1, max_length=128)
    type: str = Field(..., min_length=1, max_length=50)
    data: PaymentWebhookData


# ---------------------------------------------------------------------------
# Riders & Dispatch Offers (M3, M4)
# ---------------------------------------------------------------------------


class RiderLocationRequest(BaseModel):
    """GPS ping payload for POST /api/riders/{id}/location."""

    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    timestamp: datetime | None = None


class RiderOfferSummary(BaseModel):
    """Active dispatch offer summary returned in GET /api/riders/{id}/offers."""

    offer_id: str
    order_id: str


class RiderOffersResponse(BaseModel):
    """List of active pending dispatch offers for a rider."""

    offers: list[RiderOfferSummary]


class AcceptOfferResponse(BaseModel):
    """Response payload for POST /api/riders/{id}/offers/{offerId}/accept."""

    offer_id: str
    order_id: str
    rider_id: str
    status: str


# ---------------------------------------------------------------------------
# AI Customer Support (M7)
# ---------------------------------------------------------------------------


class DelayClassification(str, Enum):
    """Operational delay classifications returned by support Q&A."""

    NONE = "NONE"
    PAYMENT_PENDING = "PAYMENT_PENDING"
    RESTAURANT_PREP_DELAY = "RESTAURANT_PREP_DELAY"
    DISPATCH_WAITING_FOR_RIDER = "DISPATCH_WAITING_FOR_RIDER"
    TRANSIT_DELAY = "TRANSIT_DELAY"


class SupportAskRequest(BaseModel):
    """Request body for POST /api/support/ask."""

    order_id: str = Field(..., min_length=1, max_length=64)
    question: str = Field(..., min_length=1, max_length=1000)


class SupportAskResponse(BaseModel):
    """Grounded support response for POST /api/support/ask."""

    order_id: str
    answer: str
    delay_classification: DelayClassification
    sources: dict[str, Any]


# ---------------------------------------------------------------------------
# Multi-User Auth & Discovery (additive)
# ---------------------------------------------------------------------------


class RegisterRequest(BaseModel):
    """Request body for POST /api/auth/register."""

    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    role: Literal["customer", "rider", "restaurant"]
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    capacity: int = Field(default=2, ge=1, le=20)


class LoginRequest(BaseModel):
    """Request body for POST /api/auth/login."""

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class UserProfile(BaseModel):
    """Public profile returned for authenticated users."""

    id: str
    name: str | None = None
    email: str | None = None
    role: str
    capacity: int | None = None
    active_order_count: int | None = None
    lat: float | None = None
    lng: float | None = None


class AuthResponse(BaseModel):
    """Response payload for /api/auth/register and /api/auth/login."""

    token: str
    user: UserProfile


class RestaurantSummary(BaseModel):
    """Public restaurant summary returned by GET /api/restaurants."""

    id: str
    name: str
    lat: float
    lng: float


class CheckoutPaymentRequest(BaseModel):
    """Request body for customer mock checkout POST /api/payments/checkout."""

    order_id: str = Field(..., min_length=1, max_length=64)
