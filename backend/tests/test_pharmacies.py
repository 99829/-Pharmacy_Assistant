from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.db.enums import Category, Tier, Zone
from app.db.models import Medicine
from app.errors import NotFoundError, ValidationFailedError
from app.services import orders, pharmacies
from app.services.audit import list_events
from app.services.settings_service import set_setting

STAR = "919999999999"  # STANDARD tier: no tier discount, so the maths is easy by hand


def mid(db, sku):
    return db.scalar(select(Medicine.id).where(Medicine.sku == sku))


@pytest.fixture
def star_with_orders(seeded_db, today):
    """Hand-calculated example (STANDARD tier, 5% GST):
      order 1: PCM650 x10 = 290.00 + 14.50 GST = 304.50
               AZI500 x2  = 130.00 +  6.50 GST = 136.50   -> 441.00
      order 2: PCM650 x5  = 145.00 +  7.25 GST = 152.25
      order 3: cancelled             -> not counted
      order 4: ON_HOLD (qty above max) -> not counted
    Lifetime value = 441.00 + 152.25 = 593.25 from 2 orders.
    """
    db = seeded_db
    star = pharmacies.get_by_phone(db, STAR)
    start_balance = star.outstanding_balance
    pcm, azi = mid(db, "PCM650-15"), mid(db, "AZI500-3")
    place = lambda items: orders.place_order(db, star.id, items, today=today)  # noqa: E731
    first = place([(pcm, 10), (azi, 2)])
    place([(pcm, 5)])
    orders.cancel(db, place([(azi, 1)]).id, reason="changed mind")
    set_setting(db, "max_line_qty", 50)
    place([(pcm, 51)])
    return star, start_balance, first


def test_stats_match_hand_calculation(seeded_db, star_with_orders):
    star, start_balance, first = star_with_orders
    assert first.total_amount == D("441.00")

    d = pharmacies.pharmacy_detail(seeded_db, star.id)

    assert (d.order_count, d.lifetime_value) == (2, D("593.25"))
    assert d.last_order_at is not None
    assert d.outstanding_balance == start_balance + D("593.25")
    assert [(t.name, t.quantity, t.revenue) for t in d.top_medicines] == [
        ("Paracetamol 650mg", 15, D("456.75")),
        ("Azithromycin 500mg", 2, D("136.50")),
    ]
    assert [(c.category, c.revenue, c.share_pct) for c in d.category_mix] == [
        (Category.FEVER_PAIN, D("456.75"), D("77.0")),
        (Category.ANTIBIOTIC, D("136.50"), D("23.0")),
    ]


def test_list_puts_best_customer_first_and_counts_zero_for_others(seeded_db, star_with_orders):
    rows = pharmacies.list_pharmacies(seeded_db)
    assert len(rows) == 40
    assert rows[0].phone == STAR and rows[0].lifetime_value == D("593.25")
    assert all(r.order_count == 0 and r.lifetime_value == 0 and r.last_order_at is None
               for r in rows[1:])


def test_list_filters(seeded_db):
    assert {r.tier for r in pharmacies.list_pharmacies(seeded_db, tier=Tier.GOLD)} == {Tier.GOLD}
    assert {r.zone for r in pharmacies.list_pharmacies(seeded_db, zone=Zone.EAST)} == {Zone.EAST}
    assert [r.phone for r in pharmacies.list_pharmacies(seeded_db, q="star pharm")] == [STAR]


@pytest.mark.parametrize("phone", [STAR, "+91 99999-99999", "9999999999"])
def test_get_by_phone_accepts_common_formats(seeded_db, phone):
    assert pharmacies.get_by_phone(seeded_db, phone).name == "Star Pharmacy"


def test_unknown_or_inactive_phone_is_none(seeded_db):
    assert pharmacies.get_by_phone(seeded_db, "910000000000") is None
    star = pharmacies.get_by_phone(seeded_db, STAR)
    pharmacies.update_pharmacy(seeded_db, star.id, is_active=False)
    assert pharmacies.get_by_phone(seeded_db, STAR) is None


def test_record_payment(seeded_db, star_with_orders):
    star, start_balance, _ = star_with_orders
    pharmacies.record_payment(seeded_db, star.id, D("93.25"), note="UPI ref 123")
    assert star.outstanding_balance == start_balance + D("500.00")
    event = list_events(seeded_db, entity_type="pharmacy", entity_id=star.id)[0]
    assert event.action == "PAYMENT_RECORDED" and event.details["note"] == "UPI ref 123"


@pytest.mark.parametrize("amount", [D("0"), D("-5"), D("1000000")])
def test_bad_payments_are_rejected(seeded_db, star_with_orders, amount):
    star, *_ = star_with_orders
    with pytest.raises(ValidationFailedError):
        pharmacies.record_payment(seeded_db, star.id, amount)


def test_update_pharmacy_audits_only_real_changes(seeded_db):
    star = pharmacies.get_by_phone(seeded_db, STAR)
    pharmacies.update_pharmacy(seeded_db, star.id, tier=Tier.SILVER, credit_limit=D("75000"))
    pharmacies.update_pharmacy(seeded_db, star.id, tier=Tier.SILVER)  # no change -> no audit
    assert (star.tier, star.credit_limit) == (Tier.SILVER, D("75000.00"))
    events = list_events(seeded_db, entity_type="pharmacy", entity_id=star.id)
    assert len(events) == 1
    assert events[0].details["tier"] == {"from": "STANDARD", "to": "SILVER"}


def test_missing_pharmacy(seeded_db):
    with pytest.raises(NotFoundError):
        pharmacies.pharmacy_detail(seeded_db, 999_999)
    with pytest.raises(ValidationFailedError):
        pharmacies.update_pharmacy(seeded_db, pharmacies.get_by_phone(seeded_db, STAR).id,
                                   credit_limit=D("-1"))
