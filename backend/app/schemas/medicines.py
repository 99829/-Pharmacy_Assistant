from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.db.enums import Category, MedicineForm, StockMovementReason
from app.schemas.common import AuditEventOut, InputModel, ORMModel
from app.services.inventory import StockStatus


class MedicineOut(ORMModel):
    id: int
    sku: str
    name: str
    generic_name: str
    strength: str | None
    form: MedicineForm
    pack_size: str | None
    category: Category
    unit_price: Decimal
    mrp: Decimal | None
    gst_rate: Decimal
    stock: int
    reorder_level: int
    expiry_date: date | None
    is_active: bool
    status: StockStatus | None = None  # filled in by the endpoint (needs "today")


class RestockIn(InputModel):
    packs: int = Field(gt=0, le=1_000_000)
    expiry_date: date | None = None
    note: str | None = Field(None, max_length=255)


class AdjustIn(InputModel):
    change: int = Field(ge=-1_000_000, le=1_000_000)
    note: str = Field(min_length=3, max_length=255)

    @field_validator("change")
    @classmethod
    def _not_zero(cls, change: int) -> int:
        if change == 0:
            raise ValueError("change cannot be zero")
        return change


Money = Decimal  # readability: 2-decimal rupee amounts
_price = dict(gt=0, le=1_000_000, decimal_places=2)
_gst = dict(ge=0, le=28, decimal_places=2)


class MedicineCreate(InputModel):
    sku: str = Field(min_length=2, max_length=50, pattern=r"^[A-Z0-9-]+$")
    name: str = Field(min_length=2, max_length=255)
    generic_name: str = Field(min_length=2, max_length=255)
    strength: str | None = Field(None, max_length=50)
    form: MedicineForm
    pack_size: str | None = Field(None, max_length=50)
    composition: str | None = Field(None, max_length=255)
    category: Category
    unit_price: Money = Field(**_price)
    mrp: Money | None = Field(None, **_price)
    gst_rate: Decimal = Field(Decimal("5"), **_gst)
    reorder_level: int = Field(100, ge=0, le=1_000_000)
    expiry_date: date | None = None
    aliases: list[str] = Field(default_factory=list, max_length=20)


class MedicineUpdate(InputModel):
    """PATCH: send only what changes. Stock is changed via restock/adjust."""

    unit_price: Money | None = Field(None, **_price)
    mrp: Money | None = Field(None, **_price)
    gst_rate: Decimal | None = Field(None, **_gst)
    reorder_level: int | None = Field(None, ge=0, le=1_000_000)
    pack_size: str | None = Field(None, max_length=50)
    is_active: bool | None = None
    add_aliases: list[str] = Field(default_factory=list, max_length=20)


class StockMovementOut(ORMModel):
    id: int
    change: int
    reason: StockMovementReason
    order_id: int | None
    note: str | None
    created_at: datetime


class IngredientOut(BaseModel):
    name: str
    strength: str


class MedicineDetailOut(MedicineOut):
    aliases: list[str]
    ingredients: list[IngredientOut]
    movements: list[StockMovementOut]  # newest first
    timeline: list[AuditEventOut]
