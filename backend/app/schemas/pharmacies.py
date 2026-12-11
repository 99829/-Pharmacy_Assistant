from decimal import Decimal

from pydantic import Field

from app.db.enums import Tier, Zone
from app.schemas.common import InputModel

# List rows and the detail page reuse the service models as response shapes.
from app.services.pharmacies import PharmacyDetail, PharmacySummary  # noqa: F401


class PharmacyUpdate(InputModel):
    """PATCH: send only what changes."""

    tier: Tier | None = None
    credit_limit: Decimal | None = Field(None, ge=0, le=100_000_000, decimal_places=2)
    is_active: bool | None = None


class PaymentIn(InputModel):
    amount: Decimal = Field(gt=0, le=100_000_000, decimal_places=2)
    note: str | None = Field(None, max_length=255)


class PharmacyCreate(InputModel):
    name: str = Field(min_length=2, max_length=255)
    phone: str = Field(min_length=10, max_length=20)
    zone: Zone
    tier: Tier = Tier.STANDARD
    credit_limit: Decimal = Field(Decimal("50000"), ge=0, le=100_000_000, decimal_places=2)
    owner_name: str | None = Field(None, max_length=255)
    address: str | None = Field(None, max_length=500)
