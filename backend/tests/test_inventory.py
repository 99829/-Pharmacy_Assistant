from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.db.enums import StockMovementReason
from app.db.models import Medicine, StockMovement
from app.errors import ConflictError, NotFoundError, ValidationFailedError
from app.services.audit import list_events
from app.services.inventory import (
    StockStatus, adjust, alerts, move_stock, restock, stock_issues, stock_status,
)

TODAY = date(2026, 12, 10)


def med(stock=500, reorder=100, expiry_in=365):
    expiry = None if expiry_in is None else TODAY + timedelta(days=expiry_in)
    return Medicine(stock=stock, reorder_level=reorder, expiry_date=expiry)


@pytest.mark.parametrize(
    ("medicine", "expected"),
    [
        (med(), StockStatus.OK),
        (med(expiry_in=None), StockStatus.OK),
        (med(stock=100), StockStatus.LOW),  # at reorder level counts as low
        (med(stock=0), StockStatus.OUT),
        (med(expiry_in=30), StockStatus.EXPIRING),  # boundary: exactly 30 days
        (med(expiry_in=31), StockStatus.OK),
        (med(expiry_in=0), StockStatus.EXPIRED),
        (med(stock=0, expiry_in=10), StockStatus.OUT),  # worst one wins
    ],
)
def test_stock_status(medicine, expected):
    assert stock_status(medicine, today=TODAY, expiry_days=30) == expected


def test_all_issues_are_reported_worst_first():
    issues = stock_issues(med(stock=5, expiry_in=5), today=TODAY, expiry_days=30)
    assert issues == [StockStatus.EXPIRING, StockStatus.LOW]


def by_sku(db, sku):
    return db.scalar(select(Medicine).where(Medicine.sku == sku))


def movements(db, medicine_id):
    return db.scalars(
        select(StockMovement).where(StockMovement.medicine_id == medicine_id).order_by(StockMovement.id)
    ).all()


def test_alerts_on_seeded_data(seeded_db, today):
    found = alerts(seeded_db, today=today)
    statuses = [a.status for a in found]
    assert StockStatus.OUT in statuses
    assert statuses.count(StockStatus.LOW) >= 5
    assert sum(StockStatus.EXPIRING in a.issues for a in found) >= 3
    assert statuses == sorted(statuses, key=list(StockStatus).index)  # worst first
    assert all(a.status != StockStatus.OK for a in found)


def test_restock_adds_stock_and_records_movement_and_audit(seeded_db):
    m = by_sku(seeded_db, "PCM650-15")
    before, new_expiry = m.stock, date(2028, 6, 30)

    restock(seeded_db, m.id, 200, admin_id=None, expiry_date=new_expiry, note="Invoice 77")

    assert m.stock == before + 200
    assert m.expiry_date == new_expiry
    last = movements(seeded_db, m.id)[-1]
    assert (last.change, last.reason, last.note) == (200, StockMovementReason.RESTOCK, "Invoice 77")
    event = list_events(seeded_db, entity_type="medicine", entity_id=m.id)[0]
    assert event.action == "STOCK_RESTOCKED"
    assert event.details["stock_after"] == before + 200


def test_adjust_down_with_note(seeded_db):
    m = by_sku(seeded_db, "AZI500-3")
    before = m.stock
    adjust(seeded_db, m.id, -3, note="  Damaged in transit ")
    assert m.stock == before - 3
    last = movements(seeded_db, m.id)[-1]
    assert (last.change, last.reason, last.note) == (-3, StockMovementReason.ADJUSTMENT, "Damaged in transit")
    assert list_events(seeded_db, entity_type="medicine", entity_id=m.id)[0].action == "STOCK_ADJUSTED"


def test_stock_can_never_go_negative(seeded_db):
    m = by_sku(seeded_db, "AZI500-3")
    count_before = len(movements(seeded_db, m.id))
    with pytest.raises(ConflictError, match="Not enough stock"):
        adjust(seeded_db, m.id, -(m.stock + 1), note="too much")
    assert m.stock >= 0
    assert len(movements(seeded_db, m.id)) == count_before  # nothing recorded


def test_reserve_exactly_all_stock_reaches_zero(seeded_db):
    m = by_sku(seeded_db, "PCM500-15")
    move_stock(seeded_db, m.id, -m.stock, StockMovementReason.ORDER_RESERVED)
    assert m.stock == 0


@pytest.mark.parametrize(
    ("call", "error"),
    [
        (lambda db, mid: restock(db, mid, 0), ValidationFailedError),
        (lambda db, mid: restock(db, mid, -5), ValidationFailedError),
        (lambda db, mid: adjust(db, mid, 5, note="   "), ValidationFailedError),
        (lambda db, mid: adjust(db, mid, 0, note="zero"), ValidationFailedError),
        (lambda db, mid: restock(db, 999_999, 10), NotFoundError),
    ],
)
def test_bad_input_is_rejected(seeded_db, call, error):
    with pytest.raises(error):
        call(seeded_db, by_sku(seeded_db, "PCM650-15").id)


def test_ledger_explains_current_stock(seeded_db):
    """Opening stock + every movement = current stock."""
    m = by_sku(seeded_db, "PCM650-15")
    restock(seeded_db, m.id, 50)
    adjust(seeded_db, m.id, -7, note="count fix")
    assert sum(mv.change for mv in movements(seeded_db, m.id)) == m.stock
