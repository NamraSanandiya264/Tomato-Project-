"""SQLAlchemy 2.0 ORM models for PostgreSQL entities."""

from datetime import datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class OrderStatus(str, Enum):
    """Strict order lifecycle statuses."""

    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    READY = "READY"
    PICKED_UP = "PICKED_UP"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class PaymentStatus(str, Enum):
    """Payment lifecycle statuses for orders."""

    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class OfferStatus(str, Enum):
    """Dispatch offer lifecycle statuses."""

    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    EXPIRED = "EXPIRED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class User(Base):
    """Actor identity and role (`customer`, `restaurant`, `rider`, `admin`)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('customer', 'restaurant', 'rider', 'admin')",
            name="ck_users_role",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    restaurant_profile: Mapped["Restaurant | None"] = relationship(
        back_populates="user",
        uselist=False,
    )
    rider_profile: Mapped["Rider | None"] = relationship(
        back_populates="user",
        uselist=False,
    )
    customer_orders: Mapped[list["Order"]] = relationship(
        back_populates="customer",
        foreign_keys="Order.customer_id",
    )


class Restaurant(Base):
    """Restaurant entity storing coordinates for dispatch radius and ETA."""

    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id"),
        primary_key=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    lat: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    lng: Mapped[float] = mapped_column(Float(precision=53), nullable=False)

    user: Mapped["User"] = relationship(back_populates="restaurant_profile")
    orders: Mapped[list["Order"]] = relationship(back_populates="restaurant")


class Rider(Base):
    """Delivery rider entity with concurrency capacity bounds."""

    __tablename__ = "riders"
    __table_args__ = (
        CheckConstraint(
            "active_order_count >= 0 AND active_order_count <= capacity",
            name="ck_riders_active_order_count_bounds",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id"),
        primary_key=True,
    )
    capacity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=2,
        server_default="2",
    )
    active_order_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    user: Mapped["User"] = relationship(back_populates="rider_profile")
    assigned_orders: Mapped[list["Order"]] = relationship(
        back_populates="assigned_rider",
    )
    offers: Mapped[list["DispatchOffer"]] = relationship(back_populates="rider")


class Order(Base):
    """Customer order and state machine source of truth."""

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "idempotency_key",
            name="uq_orders_customer_idempotency",
        ),
        CheckConstraint(
            "status IN ('PLACED', 'ACCEPTED', 'READY', 'PICKED_UP', 'DELIVERED', 'CANCELLED')",
            name="ck_orders_status",
        ),
        CheckConstraint(
            "payment_status IN ('PENDING', 'SUCCEEDED', 'FAILED')",
            name="ck_orders_payment_status",
        ),
        CheckConstraint("total >= 0", name="ck_orders_total_non_negative"),
        Index("idx_orders_status_assigned_rider", "status", "assigned_rider_id"),
        Index("idx_orders_assigned_rider", "assigned_rider_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id"),
        nullable=False,
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("restaurants.id"),
        nullable=False,
    )
    assigned_rider_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("riders.id"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=OrderStatus.PLACED.value,
        server_default=OrderStatus.PLACED.value,
    )
    payment_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=PaymentStatus.PENDING.value,
        server_default=PaymentStatus.PENDING.value,
    )
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    delivery_lat: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    delivery_lng: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    customer: Mapped["User"] = relationship(
        back_populates="customer_orders",
        foreign_keys=[customer_id],
    )
    restaurant: Mapped["Restaurant"] = relationship(back_populates="orders")
    assigned_rider: Mapped["Rider | None"] = relationship(
        back_populates="assigned_orders",
    )
    status_history: Mapped[list["OrderStatusHistory"]] = relationship(
        back_populates="order",
        order_by="OrderStatusHistory.id",
    )
    offers: Mapped[list["DispatchOffer"]] = relationship(back_populates="order")
    payment_events: Mapped[list["PaymentEvent"]] = relationship(
        back_populates="order",
    )


class OrderStatusHistory(Base):
    """Immutable audit log of order status transitions."""

    __tablename__ = "order_status_history"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    order_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orders.id"),
        nullable=False,
    )
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    changed_by_role: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    order: Mapped["Order"] = relationship(back_populates="status_history")


class DispatchOffer(Base):
    """Time-limited delivery offer sent to a candidate rider."""

    __tablename__ = "dispatch_offers"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'ACCEPTED', 'EXPIRED', 'REJECTED', 'CANCELLED')",
            name="ck_dispatch_offers_status",
        ),
        Index("idx_offers_rider_pending", "rider_id", "status", "expires_at"),
        Index("idx_offers_order", "order_id", "status"),
        Index(
            "idx_one_pending_offer_per_order",
            "order_id",
            unique=True,
            postgresql_where=text("status = 'PENDING'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orders.id"),
        nullable=False,
    )
    rider_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("riders.id"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=OfferStatus.PENDING.value,
        server_default=OfferStatus.PENDING.value,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    order: Mapped["Order"] = relationship(back_populates="offers")
    rider: Mapped["Rider"] = relationship(back_populates="offers")


class PaymentEvent(Base):
    """Idempotency log of processed payment webhook events."""

    __tablename__ = "payment_events"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    order_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orders.id"),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    order: Mapped["Order"] = relationship(back_populates="payment_events")
