from datetime import datetime
from decimal import Decimal

from pydantic import Field, field_validator

from app.db.enums import Channel, OrderStatus
from app.schemas.common import AuditEventOut, InputModel, ORMModel


class OrderItemIn(InputModel):
    medicine_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=100_000)


class OrderCreate(InputModel):
    pharmacy_id: int = Field(gt=0)
    items: list[OrderItemIn] = Field(min_length=1, max_length=100)
    channel: Channel = Channel.ADMIN

    @field_validator("items")
    @classmethod
    def _no_duplicates(cls, items: list[OrderItemIn]) -> list[OrderItemIn]:
        ids = [i.medicine_id for i in items]
        if len(ids) != len(set(ids)):
            raise ValueError("each medicine may appear only once; combine the quantities")
        return items


class CancelIn(InputModel):
    reason: str = Field(min_length=3, max_length=255)


class MedicineBrief(ORMModel):
    id: int
    sku: str
    name: str


class OrderItemOut(ORMModel):
    medicine: MedicineBrief
    quantity: int
    unit_price: Decimal
    discount_pct: Decimal
    gst_rate: Decimal
    line_total: Decimal


class PharmacyBrief(ORMModel):
    id: int
    name: str
    phone: str


class OrderSummaryOut(ORMModel):
    """One row in the orders table."""

    id: int
    order_number: str
    status: OrderStatus
    channel: Channel
    pharmacy: PharmacyBrief
    total_amount: Decimal
    hold_reason: str | None
    placed_at: datetime


class OrderOut(OrderSummaryOut):
    """Full order (detail drawer)."""

    items: list[OrderItemOut]
    subtotal: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    gst_amount: Decimal
    cancel_reason: str | None
    admin_notes: str | None
    dispatched_at: datetime | None
    delivered_at: datetime | None
    cancelled_at: datetime | None


class OrderDetailOut(OrderOut):
    timeline: list[AuditEventOut] = []


class NotesIn(InputModel):
    notes: str | None = Field(None, max_length=1000)
