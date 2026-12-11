from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator

from app.db.enums import Category, MedicineForm
from app.schemas.common import InputModel, ORMModel
from app.services.inventory import StockStatus


class MedicineOut(ORMModel):
    id: int
    sku: str
    name: str
    generic_name: str
    strength: str | None
    form: MedicineForm
    pack_size: str
    category: Category
    unit_price: Decimal
    mrp: Decimal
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
