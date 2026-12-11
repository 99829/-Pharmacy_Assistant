"""Pricing rules (PHARMA_PROJECT_V2.md §6.3). Written BEFORE the code (test-first).

Formula, per line:
    line_subtotal = unit_price × quantity
    discount_pct  = tier % + bulk % (bulk only if ORDER subtotal >= threshold)
    discount      = round(line_subtotal × discount_pct / 100)
    taxable       = line_subtotal − discount
    gst           = round(taxable × gst_rate / 100)
    line_total    = taxable + gst
Order totals are the sums of the lines. Rounding: 2 decimals, half-up (0.005 -> 0.01).
"""

from decimal import Decimal

import pytest

from app.db.enums import Tier
from app.errors import ValidationFailedError
from app.services import settings_service
from app.services.pricing import PriceLine, PricingRules, Quote, load_pricing_rules, price_order

D = Decimal

GOLD = PricingRules(tier_pct=D("15"), bulk_threshold=D("25000"), bulk_extra_pct=D("2"))
SILVER = PricingRules(tier_pct=D("10"), bulk_threshold=D("25000"), bulk_extra_pct=D("2"))
STANDARD = PricingRules(tier_pct=D("0"), bulk_threshold=D("25000"), bulk_extra_pct=D("2"))


def line(medicine_id=1, qty=1, price="29.00", gst="5", name="Test medicine") -> PriceLine:
    return PriceLine(
        medicine_id=medicine_id, name=name, quantity=qty, unit_price=D(price), gst_rate=D(gst)
    )


PARACETAMOL_650 = dict(medicine_id=1, name="Paracetamol 650mg", price="29.00")
AZITHROMYCIN_500 = dict(medicine_id=2, name="Azithromycin 500mg", price="65.00")


# --- The worked example from the docs ---------------------------------------------


def test_docs_worked_example_gold():
    quote = price_order([line(**PARACETAMOL_650, qty=50), line(**AZITHROMYCIN_500, qty=20)], GOLD)

    assert quote.subtotal == D("2750.00")
    assert quote.discount_amount == D("412.50")
    assert quote.taxable_amount == D("2337.50")
    assert quote.gst_amount == D("116.88")
    assert quote.total_amount == D("2454.38")

    first, second = quote.lines
    assert (first.line_subtotal, first.discount_amount, first.taxable_amount) == (
        D("1450.00"), D("217.50"), D("1232.50"))
    assert (first.gst_amount, first.line_total) == (D("61.63"), D("1294.13"))  # 61.625 rounds up
    assert (second.gst_amount, second.line_total) == (D("55.25"), D("1160.25"))
    assert quote.discount_pct == D("15")
    assert quote.bulk_applied is False


def test_standard_tier_gets_no_discount():
    quote = price_order([line(**PARACETAMOL_650, qty=50)], STANDARD)

    assert quote.discount_amount == D("0.00")
    assert quote.gst_amount == D("72.50")
    assert quote.total_amount == D("1522.50")


# --- Bulk discount ---------------------------------------------------------------


def test_bulk_discount_applies_at_threshold():
    # 29.00 × 1000 = 29,000 >= 25,000 -> SILVER 10% + bulk 2% = 12%
    quote = price_order([line(qty=1000)], SILVER)

    assert quote.bulk_applied is True
    assert quote.discount_pct == D("12")
    assert quote.discount_amount == D("3480.00")
    assert quote.taxable_amount == D("25520.00")
    assert quote.gst_amount == D("1276.00")
    assert quote.total_amount == D("26796.00")


def test_bulk_threshold_is_inclusive():
    quote = price_order([line(qty=1000, price="25.00")], STANDARD)  # exactly 25,000
    assert quote.bulk_applied is True
    assert quote.discount_pct == D("2")


def test_just_below_threshold_gets_no_bulk():
    quote = price_order([line(qty=999, price="25.00")], STANDARD)  # 24,975
    assert quote.bulk_applied is False
    assert quote.discount_amount == D("0.00")


def test_bulk_is_decided_on_the_whole_order_not_per_line():
    # Each line is below 25,000, together they are above it.
    quote = price_order([line(1, qty=500, price="30.00"), line(2, qty=400, price="30.00")], STANDARD)
    assert quote.subtotal == D("27000.00")
    assert all(l.discount_pct == D("2") for l in quote.lines)


# --- GST ------------------------------------------------------------------------


def test_mixed_gst_rates_are_taxed_per_line():
    quote = price_order(
        [line(1, qty=10, price="100.00", gst="5"), line(2, qty=10, price="100.00", gst="0"),
         line(3, qty=10, price="100.00", gst="18")],
        STANDARD,
    )
    assert [l.gst_amount for l in quote.lines] == [D("50.00"), D("0.00"), D("180.00")]
    assert quote.gst_amount == D("230.00")
    assert quote.total_amount == D("3230.00")


def test_rounding_is_half_up():
    # taxable 0.10 × 5% = 0.005 -> 0.01 (half-up), not 0.00 (banker's rounding)
    quote = price_order([line(qty=1, price="0.10")], STANDARD)
    assert quote.gst_amount == D("0.01")


# --- Invariants: things that must ALWAYS be true ---------------------------------


@pytest.mark.parametrize("qty", [1, 3, 7, 13, 77, 333, 1001])
@pytest.mark.parametrize("rules", [GOLD, SILVER, STANDARD])
def test_lines_always_add_up_to_totals(qty, rules):
    quote = price_order(
        [line(1, qty=qty, price="29.00"), line(2, qty=qty * 2, price="12.37", gst="18"),
         line(3, qty=qty + 5, price="999.99", gst="0")],
        rules,
    )
    assert quote.subtotal == sum(l.line_subtotal for l in quote.lines)
    assert quote.discount_amount == sum(l.discount_amount for l in quote.lines)
    assert quote.taxable_amount == quote.subtotal - quote.discount_amount
    assert quote.gst_amount == sum(l.gst_amount for l in quote.lines)
    assert quote.total_amount == sum(l.line_total for l in quote.lines)
    assert quote.total_amount == quote.taxable_amount + quote.gst_amount


def test_all_money_has_exactly_two_decimals():
    quote = price_order([line(qty=7, price="12.37", gst="18")], GOLD)
    for value in [quote.subtotal, quote.discount_amount, quote.taxable_amount,
                  quote.gst_amount, quote.total_amount]:
        assert isinstance(value, Decimal)
        assert value.as_tuple().exponent == -2


# --- Bad input -------------------------------------------------------------------


def test_empty_order_is_rejected():
    with pytest.raises(ValidationFailedError):
        price_order([], GOLD)


@pytest.mark.parametrize("bad", [dict(qty=0), dict(qty=-5), dict(price="0"), dict(gst="40")])
def test_bad_lines_are_rejected(bad):
    with pytest.raises(ValidationFailedError):
        price_order([line(**bad)], GOLD)


def test_same_medicine_twice_is_rejected():
    with pytest.raises(ValidationFailedError):
        price_order([line(1, qty=5), line(1, qty=3)], GOLD)


# --- Rules come from settings ------------------------------------------------------


def test_load_rules_from_settings(seeded_db):
    rules = load_pricing_rules(seeded_db, Tier.GOLD)
    assert rules == GOLD


def test_changed_settings_change_the_price(seeded_db):
    settings_service.set_setting(seeded_db, "tier_discounts", {"GOLD": 20, "SILVER": 10, "STANDARD": 0})
    rules = load_pricing_rules(seeded_db, Tier.GOLD)

    quote = price_order([line(**PARACETAMOL_650, qty=50)], rules)
    assert quote.discount_amount == D("290.00")  # 20% of 1,450


# --- Quotes are stored in the chat draft as JSON -------------------------------------


def test_quote_survives_json_round_trip():
    quote = price_order([line(**PARACETAMOL_650, qty=50), line(**AZITHROMYCIN_500, qty=20)], GOLD)
    as_json = quote.model_dump(mode="json")

    assert as_json["total_amount"] == "2454.38"  # exact string, not a float
    assert Quote.model_validate(as_json) == quote
