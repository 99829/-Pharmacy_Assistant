from decimal import Decimal

from pydantic import Field

from app.db.enums import Tier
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
