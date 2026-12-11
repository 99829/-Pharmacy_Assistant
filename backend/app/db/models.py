"""Database tables, written as Python classes (SQLAlchemy 2.x ORM).

One class = one table. One attribute = one column. See PHARMA_PROJECT_V2.md §7.

Conventions used here:
- Money is `Numeric(12, 2)` -> Python `Decimal` (never float).
- Times are stored as UTC without timezone info (see `utcnow`), so SQLite and
  Postgres behave the same.
- Enum columns are stored as plain strings + a CHECK constraint, so the database
  itself rejects values that aren't in the enum.
- The RAG tables (kb_documents, kb_chunks) are added in Phase 5.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.enums import (
    ActorType,
    AdminRole,
    Category,
    Channel,
    ConversationState,
    MedicineForm,
    MessageDirection,
    OrderStatus,
    StockMovementReason,
    Tier,
    Zone,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

Money = Numeric(12, 2)
Percent = Numeric(5, 2)


def utcnow() -> datetime:
    """Current UTC time without tzinfo (stored the same way in SQLite and Postgres)."""
    return datetime.now(UTC).replace(tzinfo=None)


def enum_column(enum_cls: type[StrEnum]) -> Enum:
    """Store an enum as a string column + CHECK constraint (works in SQLite and Postgres)."""
    return Enum(
        enum_cls,
        name=enum_cls.__name__.lower(),
        native_enum=False,  # plain VARCHAR, not a Postgres ENUM type
        create_constraint=True,  # CHECK (col IN (...)) in the database
        length=30,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,  # reject unknown strings in Python too
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------------------
# System: settings + dashboard users
# ---------------------------------------------------------------------------


class Setting(Base):
    """Key/value business rules, e.g. 'tier_discounts' -> {"GOLD": 15, ...}."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AdminUser(Base):
    """People who log in to the dashboard."""

    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[AdminRole] = mapped_column(enum_column(AdminRole), default=AdminRole.STAFF)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------


class Pharmacy(TimestampMixin, Base):
    """A customer. Identified in chat by phone number (no login)."""

    __tablename__ = "pharmacies"
    __table_args__ = (
        CheckConstraint("credit_limit >= 0", name="credit_limit_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    owner_name: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str] = mapped_column(String(20), unique=True)  # '919876543210'
    zone: Mapped[Zone] = mapped_column(enum_column(Zone))
    address: Mapped[str | None] = mapped_column(String(500))
    tier: Mapped[Tier] = mapped_column(enum_column(Tier), default=Tier.STANDARD)
    credit_limit: Mapped[Decimal] = mapped_column(Money, default=Decimal("50000"))
    outstanding_balance: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    orders: Mapped[list["Order"]] = relationship(back_populates="pharmacy")
    conversation: Mapped["Conversation | None"] = relationship(back_populates="pharmacy")

    def __repr__(self) -> str:
        return f"<Pharmacy {self.id} {self.name!r} {self.tier}>"


# ---------------------------------------------------------------------------
# Catalogue / inventory
# ---------------------------------------------------------------------------


class Ingredient(Base):
    """An active ingredient, e.g. paracetamol. Used for substitutes and RAG lookups."""

    __tablename__ = "ingredients"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)  # 'paracetamol'
    label_name: Mapped[str | None] = mapped_column(String(100))  # US label: 'acetaminophen'
    synonyms: Mapped[list[str]] = mapped_column(JSON, default=list)

    medicines: Mapped[list["MedicineIngredient"]] = relationship(back_populates="ingredient")

    def __repr__(self) -> str:
        return f"<Ingredient {self.name!r}>"


class Medicine(TimestampMixin, Base):
    """A product we sell, priced per pack (strip / bottle / box)."""

    __tablename__ = "medicines"
    __table_args__ = (
        CheckConstraint("stock >= 0", name="stock_non_negative"),
        CheckConstraint("unit_price > 0", name="unit_price_positive"),
        CheckConstraint("gst_rate >= 0 AND gst_rate <= 28", name="gst_rate_range"),
        CheckConstraint("reorder_level >= 0", name="reorder_level_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(50), unique=True)  # 'PCM650-15'
    name: Mapped[str] = mapped_column(String(255), unique=True)  # 'Paracetamol 650mg'
    generic_name: Mapped[str] = mapped_column(String(255))
    strength: Mapped[str | None] = mapped_column(String(50))
    form: Mapped[MedicineForm] = mapped_column(enum_column(MedicineForm))
    pack_size: Mapped[str | None] = mapped_column(String(50))  # '15 tablets/strip'
    composition: Mapped[str | None] = mapped_column(String(255))
    category: Mapped[Category] = mapped_column(enum_column(Category), index=True)
    unit_price: Mapped[Decimal] = mapped_column(Money)  # price to retailer per pack
    mrp: Mapped[Decimal | None] = mapped_column(Money)
    gst_rate: Mapped[Decimal] = mapped_column(Percent, default=Decimal("5.00"))
    stock: Mapped[int] = mapped_column(Integer, default=0)  # in packs
    reorder_level: Mapped[int] = mapped_column(Integer, default=100)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    aliases: Mapped[list["MedicineAlias"]] = relationship(
        back_populates="medicine", cascade="all, delete-orphan"
    )
    ingredients: Mapped[list["MedicineIngredient"]] = relationship(
        back_populates="medicine", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Medicine {self.sku} {self.name!r} stock={self.stock}>"


class MedicineIngredient(Base):
    """Which ingredients (and how much) are in a medicine. Composite primary key."""

    __tablename__ = "medicine_ingredients"

    medicine_id: Mapped[int] = mapped_column(
        ForeignKey("medicines.id", ondelete="CASCADE"), primary_key=True
    )
    ingredient_id: Mapped[int] = mapped_column(ForeignKey("ingredients.id"), primary_key=True)
    strength: Mapped[str] = mapped_column(String(30))  # '500mg'

    medicine: Mapped[Medicine] = relationship(back_populates="ingredients")
    ingredient: Mapped[Ingredient] = relationship(back_populates="medicines")


class MedicineAlias(Base):
    """Other names people type: brand names, short forms, typos. Stored lowercase."""

    __tablename__ = "medicine_aliases"

    id: Mapped[int] = mapped_column(primary_key=True)
    medicine_id: Mapped[int] = mapped_column(
        ForeignKey("medicines.id", ondelete="CASCADE"), index=True
    )
    alias: Mapped[str] = mapped_column(String(100), unique=True)  # 'dolo 650'

    medicine: Mapped[Medicine] = relationship(back_populates="aliases")


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------


class Order(Base):
    """One order. Money fields are a snapshot calculated by the pricing service."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total_amount >= 0", name="total_non_negative"),
        Index("ix_orders_pharmacy_placed", "pharmacy_id", "placed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_number: Mapped[str] = mapped_column(String(30), unique=True)  # 'ORD-2026-00125'
    pharmacy_id: Mapped[int] = mapped_column(ForeignKey("pharmacies.id"))
    status: Mapped[OrderStatus] = mapped_column(enum_column(OrderStatus), index=True)
    channel: Mapped[Channel] = mapped_column(enum_column(Channel), default=Channel.SIMULATOR)

    subtotal: Mapped[Decimal] = mapped_column(Money)
    discount_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    taxable_amount: Mapped[Decimal] = mapped_column(Money)
    gst_amount: Mapped[Decimal] = mapped_column(Money)
    total_amount: Mapped[Decimal] = mapped_column(Money)

    hold_reason: Mapped[str | None] = mapped_column(String(255))
    cancel_reason: Mapped[str | None] = mapped_column(String(255))
    admin_notes: Mapped[str | None] = mapped_column(String(1000))

    placed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime)

    pharmacy: Mapped[Pharmacy] = relationship(back_populates="orders")
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Order {self.order_number} {self.status} ₹{self.total_amount}>"


class OrderItem(Base):
    """One line of an order, with the price as it was at order time."""

    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    discount_pct: Mapped[Decimal] = mapped_column(Percent, default=Decimal("0"))
    gst_rate: Mapped[Decimal] = mapped_column(Percent)
    line_total: Mapped[Decimal] = mapped_column(Money)  # after discount, including GST

    order: Mapped[Order] = relationship(back_populates="items")
    medicine: Mapped[Medicine] = relationship()


class StockMovement(Base):
    """Stock ledger: every change to a medicine's stock, with the reason."""

    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint("change <> 0", name="change_non_zero"),
        Index("ix_stock_movements_medicine_created", "medicine_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    change: Mapped[int] = mapped_column(Integer)  # -50 reserve, +50 release, +500 restock
    reason: Mapped[StockMovementReason] = mapped_column(enum_column(StockMovementReason))
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"))
    admin_user_id: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"))
    note: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    medicine: Mapped[Medicine] = relationship()


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------


class Conversation(TimestampMixin, Base):
    """Chat memory: one row per pharmacy."""

    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    pharmacy_id: Mapped[int] = mapped_column(ForeignKey("pharmacies.id"), unique=True)
    state: Mapped[ConversationState] = mapped_column(
        enum_column(ConversationState), default=ConversationState.IDLE
    )
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # items, quote, options
    draft_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Small memory for follow-ups: {"last_order_id": 125, "last_medicine_ids": [3]}
    context: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    pharmacy: Mapped[Pharmacy] = relationship(back_populates="conversation")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", order_by="Message.created_at"
    )


class Message(Base):
    """Every chat message, in (pharmacy -> bot) and out (bot -> pharmacy)."""

    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_conversation_created", "conversation_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id"))
    direction: Mapped[MessageDirection] = mapped_column(enum_column(MessageDirection))
    external_id: Mapped[str | None] = mapped_column(String(100), unique=True)  # dedupe
    text: Mapped[str] = mapped_column(Text)
    intent: Mapped[str | None] = mapped_column(String(30))
    trace: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # nodes, tools, tokens
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


class AuditLog(Base):
    """Who did what, when. Written by services, never edited."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_entity", "entity_type", "entity_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_type: Mapped[ActorType] = mapped_column(enum_column(ActorType))
    actor_id: Mapped[int | None] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(50))  # 'ORDER_PLACED', 'STOCK_RESTOCKED'
    entity_type: Mapped[str] = mapped_column(String(30))  # 'ORDER', 'MEDICINE'
    entity_id: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------------------
# Knowledge base (medicine information RAG)
# ---------------------------------------------------------------------------


class KbDocument(Base):
    """One source document: an openFDA label or a manual note, for one ingredient."""

    __tablename__ = "kb_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    ingredient_key: Mapped[str] = mapped_column(String(100), index=True)  # 'paracetamol'
    source: Mapped[str] = mapped_column(String(20))  # 'FDA_LABEL' | 'MANUAL'
    title: Mapped[str] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(String(500))
    label_date: Mapped[str | None] = mapped_column(String(20))  # '2024-05-01'
    content_hash: Mapped[str] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    chunks: Mapped[list["KbChunk"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class KbChunk(Base):
    """A searchable passage (~300 words) from one section of a document."""

    __tablename__ = "kb_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("kb_documents.id", ondelete="CASCADE"), index=True)
    ingredient_key: Mapped[str] = mapped_column(String(100), index=True)
    section: Mapped[str] = mapped_column(String(30), index=True)  # USES, SIDE_EFFECTS, ...
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)  # float32 vector

    document: Mapped[KbDocument] = relationship(back_populates="chunks")
