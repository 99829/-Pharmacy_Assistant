"""Pricing: turn order lines + pricing rules into an exact quote.

Pure functions (no database inside `price_order`), so prices are easy to test and
the LLM never does maths: the agent calls this and shows the result.

Formula (PHARMA_PROJECT_V2.md §6.3), per line:
    line_subtotal = unit_price × quantity
    discount_pct  = tier % + bulk % (bulk only if the ORDER subtotal >= threshold)
    discount      = round(line_subtotal × discount_pct / 100)
    taxable       = line_subtotal − discount
    gst           = round(taxable × gst_rate / 100)          # GST is rounded per line
    line_total    = taxable + gst
Order totals are the sums of the lines, so invoice lines always add up exactly.
Rounding: 2 decimals, half-up (0.005 -> 0.01). Money is always Decimal.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.db.enums import Tier
from app.db.models import Medicine
from app.errors import ValidationFailedError
from app.services import settings_service

CENT = Decimal("0.01")
HUNDRED = Decimal("100")
ZERO = Decimal("0.00")


def to_money(value: Decimal) -> Decimal:
    """Round to paise, half-up: Decimal('61.625') -> Decimal('61.63')."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PriceLine:
    """One thing to price. Usually built from a Medicine with `line_for`."""

    medicine_id: int
    name: str
    quantity: int
    unit_price: Decimal
    gst_rate: Decimal


@dataclass(frozen=True)
class PricingRules:
    """The discount rules for one pharmacy (depends on its tier)."""

    tier_pct: Decimal
    bulk_threshold: Decimal
    bulk_extra_pct: Decimal


def line_for(medicine: Medicine, quantity: int) -> PriceLine:
    return PriceLine(
        medicine_id=medicine.id,
        name=medicine.name,
        quantity=quantity,
        unit_price=medicine.unit_price,
        gst_rate=medicine.gst_rate,
    )


def load_pricing_rules(db: Session, tier: Tier) -> PricingRules:
    """Read the current discount rules for a tier from settings."""
    tier_discounts = settings_service.get_typed(db, "tier_discounts")
    bulk = settings_service.get_typed(db, "bulk_discount")
    return PricingRules(
        tier_pct=tier_discounts[tier],
        bulk_threshold=bulk.threshold,
        bulk_extra_pct=bulk.extra_pct,
    )


# ---------------------------------------------------------------------------
# Output (pydantic, so it can be stored as JSON in the chat draft and sent to the UI)
# ---------------------------------------------------------------------------


class QuoteLine(BaseModel):
    model_config = ConfigDict(frozen=True)

    medicine_id: int
    name: str
    quantity: int
    unit_price: Decimal
    line_subtotal: Decimal
    discount_pct: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    gst_rate: Decimal
    gst_amount: Decimal
    line_total: Decimal


class Quote(BaseModel):
    model_config = ConfigDict(frozen=True)

    lines: list[QuoteLine]
    subtotal: Decimal
    tier_discount_pct: Decimal
    bulk_applied: bool
    discount_pct: Decimal  # tier + bulk
    discount_amount: Decimal
    taxable_amount: Decimal
    gst_amount: Decimal
    total_amount: Decimal


# ---------------------------------------------------------------------------
# The calculation
# ---------------------------------------------------------------------------


def _check_input(lines: list[PriceLine], rules: PricingRules) -> None:
    if not lines:
        raise ValidationFailedError("An order needs at least one item")

    seen: set[int] = set()
    for item in lines:
        if item.medicine_id in seen:
            raise ValidationFailedError(
                f"{item.name} appears twice; combine it into one line", medicine_id=item.medicine_id
            )
        seen.add(item.medicine_id)
        if not isinstance(item.quantity, int) or item.quantity <= 0:
            raise ValidationFailedError(f"Quantity for {item.name} must be a whole number above 0")
        if item.unit_price <= 0:
            raise ValidationFailedError(f"Price for {item.name} must be above 0")
        if not (0 <= item.gst_rate <= 28):
            raise ValidationFailedError(f"GST rate for {item.name} must be between 0 and 28%")

    if not (0 <= rules.tier_pct + rules.bulk_extra_pct <= 100):
        raise ValidationFailedError("Total discount must be between 0 and 100%")


def price_order(lines: list[PriceLine], rules: PricingRules) -> Quote:
    """Price an order. Raises ValidationFailedError on bad input."""
    _check_input(lines, rules)

    subtotal = sum((item.unit_price * item.quantity for item in lines), ZERO)
    bulk_applied = subtotal >= rules.bulk_threshold
    discount_pct = rules.tier_pct + (rules.bulk_extra_pct if bulk_applied else Decimal("0"))

    quote_lines = []
    for item in lines:
        line_subtotal = to_money(item.unit_price * item.quantity)
        discount = to_money(line_subtotal * discount_pct / HUNDRED)
        taxable = line_subtotal - discount
        gst = to_money(taxable * item.gst_rate / HUNDRED)
        quote_lines.append(
            QuoteLine(
                medicine_id=item.medicine_id,
                name=item.name,
                quantity=item.quantity,
                unit_price=to_money(item.unit_price),
                line_subtotal=line_subtotal,
                discount_pct=discount_pct,
                discount_amount=discount,
                taxable_amount=taxable,
                gst_rate=item.gst_rate,
                gst_amount=gst,
                line_total=taxable + gst,
            )
        )

    def total(field: str) -> Decimal:
        return sum((getattr(q, field) for q in quote_lines), ZERO)

    return Quote(
        lines=quote_lines,
        subtotal=total("line_subtotal"),
        tier_discount_pct=rules.tier_pct,
        bulk_applied=bulk_applied,
        discount_pct=discount_pct,
        discount_amount=total("discount_amount"),
        taxable_amount=total("taxable_amount"),
        gst_amount=total("gst_amount"),
        total_amount=total("line_total"),
    )
