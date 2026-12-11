from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import OrderStatus as S
from app.db.enums import StockMovementReason
from app.db.models import Medicine, Order, Pharmacy, StockMovement
from app.errors import ConflictError, NotFoundError, ValidationFailedError
from app.services import orders
from app.services.audit import list_events
from app.services.settings_service import set_setting

STAR = "919999999999"  # STANDARD tier, credit ₹50,000


def med(db, sku):
    return db.scalar(select(Medicine).where(Medicine.sku == sku))


def pharmacy(db, phone=STAR):
    return db.scalar(select(Pharmacy).where(Pharmacy.phone == phone))


def order_count(db):
    return db.scalar(select(func.count(Order.id)))


@pytest.fixture
def place(seeded_db, today):
    def _place(*items, phone=STAR, db=None):
        db = db or seeded_db
        return orders.place_order(
            db, pharmacy(db, phone).id, [(med(db, sku).id, qty) for sku, qty in items], today=today
        )
    return _place


def test_happy_path(seeded_db, place, today):
    pcm, azi, star = med(seeded_db, "PCM650-15"), med(seeded_db, "AZI500-3"), pharmacy(seeded_db)
    stock_pcm, stock_azi, balance = pcm.stock, azi.stock, star.outstanding_balance

    order = place(("PCM650-15", 10), ("AZI500-3", 2))

    assert order.status == S.PLACED and order.hold_reason is None
    assert order.order_number == f"ORD-{today.year}-00001"
    assert len(order.items) == 2
    assert order.total_amount == sum(i.line_total for i in order.items)
    assert (pcm.stock, azi.stock) == (stock_pcm - 10, stock_azi - 2)
    assert star.outstanding_balance == balance + order.total_amount
    reserved = seeded_db.scalars(select(StockMovement).where(StockMovement.order_id == order.id)).all()
    assert sorted(m.change for m in reserved) == [-10, -2]
    assert all(m.reason == StockMovementReason.ORDER_RESERVED for m in reserved)
    assert list_events(seeded_db, entity_type="order", entity_id=order.id)[0].action == "ORDER_PLACED"


def test_order_numbers_increase(place, today):
    first, second = place(("PCM650-15", 1)), place(("PCM650-15", 1))
    assert (first.order_number, second.order_number) == (
        f"ORD-{today.year}-00001", f"ORD-{today.year}-00002")


def test_insufficient_stock_rolls_back_everything(seeded_db, place):
    earlier = place(("PCM500-15", 1))  # uncommitted work in the same transaction
    pcm, azi = med(seeded_db, "PCM650-15"), med(seeded_db, "AZI500-3")
    stock_pcm, stock_azi = pcm.stock, azi.stock
    balance = pharmacy(seeded_db).outstanding_balance

    with pytest.raises(ConflictError, match="Not enough stock"):
        place(("PCM650-15", 5), ("AZI500-3", stock_azi + 1))

    seeded_db.expire_all()  # re-read everything from the database
    assert (pcm.stock, azi.stock) == (stock_pcm, stock_azi)  # first line was un-reserved too
    assert order_count(seeded_db) == 1  # only the failed order vanished
    assert seeded_db.get(Order, earlier.id).status == S.PLACED
    assert pharmacy(seeded_db).outstanding_balance == balance
    assert seeded_db.scalar(select(func.count(StockMovement.id)).where(
        StockMovement.reason == StockMovementReason.ORDER_RESERVED)) == 1


def test_two_orders_racing_for_the_last_stock(seeded_engine, place):
    """Both sessions read the same stock; only the first one to write wins."""
    with Session(seeded_engine) as a, Session(seeded_engine) as b:
        last = med(a, "AZI500-3").stock
        assert med(b, "AZI500-3").stock == last  # b has seen the stock too

        place(("AZI500-3", last), db=a)
        a.commit()

        with pytest.raises(ConflictError):
            place(("AZI500-3", last), db=b)
        b.rollback()
        assert med(b, "AZI500-3").stock == 0  # never negative
        assert order_count(b) == 1


def test_over_credit_limit_goes_on_hold(seeded_db, place):
    star = pharmacy(seeded_db)
    star.outstanding_balance = star.credit_limit - Decimal("10")
    order = place(("PCM650-15", 1))
    assert order.status == S.ON_HOLD
    assert order.hold_reason.startswith("CREDIT_LIMIT")
    assert star.outstanding_balance == star.credit_limit - Decimal("10")  # not charged while on hold
    assert list_events(seeded_db, entity_type="order", entity_id=order.id)[0].action == "ORDER_ON_HOLD"


def test_above_max_line_qty_goes_on_hold(seeded_db, place):
    set_setting(seeded_db, "max_line_qty", 5)
    order = place(("PCM650-15", 6))
    assert order.status == S.ON_HOLD and order.hold_reason == "MAX_QTY: 6 > 5"


def test_approve_on_hold_charges_the_balance(seeded_db, place):
    set_setting(seeded_db, "max_line_qty", 5)
    order = place(("PCM650-15", 6))
    before = pharmacy(seeded_db).outstanding_balance
    orders.approve(seeded_db, order.id)
    assert order.status == S.PLACED
    assert pharmacy(seeded_db).outstanding_balance == before + order.total_amount


def test_full_lifecycle_sets_timestamps(seeded_db, place):
    order = place(("PCM650-15", 1))
    orders.dispatch(seeded_db, order.id)
    orders.deliver(seeded_db, order.id)
    assert order.status == S.DELIVERED
    assert order.dispatched_at and order.delivered_at and not order.cancelled_at


@pytest.mark.parametrize(
    ("path", "illegal"),
    [
        ([orders.dispatch, orders.deliver], S.PLACED),  # DELIVERED -> PLACED
        ([orders.dispatch], S.CANCELLED),  # can't cancel once on the truck
        ([orders.dispatch], S.PLACED),
        ([], S.DELIVERED),  # skip dispatch
    ],
)
def test_illegal_transitions_are_rejected(seeded_db, place, path, illegal):
    order = place(("PCM650-15", 1))
    for step in path:
        step(seeded_db, order.id)
    before = order.status
    with pytest.raises(ConflictError, match="can't go from"):
        orders.change_status(seeded_db, order.id, illegal, reason="x")
    assert order.status == before


def test_cancel_restores_stock_and_balance(seeded_db, place):
    pcm, star = med(seeded_db, "PCM650-15"), pharmacy(seeded_db)
    stock, balance = pcm.stock, star.outstanding_balance
    order = place(("PCM650-15", 10))

    orders.cancel(seeded_db, order.id, reason=" Ordered by mistake ")

    assert order.status == S.CANCELLED and order.cancel_reason == "Ordered by mistake"
    assert order.cancelled_at is not None
    assert pcm.stock == stock and star.outstanding_balance == balance
    released = seeded_db.scalars(select(StockMovement).where(
        StockMovement.order_id == order.id,
        StockMovement.reason == StockMovementReason.ORDER_CANCELLED)).all()
    assert [m.change for m in released] == [10]


def test_cancel_on_hold_releases_stock_without_touching_balance(seeded_db, place):
    set_setting(seeded_db, "max_line_qty", 5)
    pcm, star = med(seeded_db, "PCM650-15"), pharmacy(seeded_db)
    stock, balance = pcm.stock, star.outstanding_balance
    order = place(("PCM650-15", 6))
    orders.cancel(seeded_db, order.id, reason="rejected by admin")
    assert pcm.stock == stock and star.outstanding_balance == balance


def test_cancel_needs_a_reason(seeded_db, place):
    order = place(("PCM650-15", 1))
    with pytest.raises(ValidationFailedError):
        orders.cancel(seeded_db, order.id, reason="  ")


def test_expired_medicine_cannot_be_ordered(seeded_db, place, today):
    med(seeded_db, "PCM650-15").expiry_date = today
    with pytest.raises(ConflictError, match="expired"):
        place(("PCM650-15", 1))


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ((999_999, [(1, 1)]), NotFoundError),  # unknown pharmacy
        ((None, []), ValidationFailedError),  # no items
        ((None, [(999_999, 1)]), NotFoundError),  # unknown medicine
    ],
)
def test_bad_input(seeded_db, args, error):
    pharmacy_id, items = args
    with pytest.raises(error):
        orders.place_order(seeded_db, pharmacy_id or pharmacy(seeded_db).id, items)
