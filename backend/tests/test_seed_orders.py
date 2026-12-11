"""Order-history seed, on a small scale (8 pharmacies, 2 months) to stay fast."""

from datetime import datetime, time

import pytest
from sqlalchemy import func, select

from app.db import models as m
from app.db.enums import Category, OrderStatus
from scripts.seed import seed_master_data
from scripts.seed_orders import season, seed_order_history


@pytest.fixture(scope="module")
def history(tmp_path_factory, request):
    from sqlalchemy.orm import Session

    from app.db.base import Base
    from app.db.session import build_engine
    from tests.conftest import TEST_TODAY

    engine = build_engine(f"sqlite:///{tmp_path_factory.mktemp('hist') / 'h.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        seed_master_data(db, pharmacy_count=8, today=TEST_TODAY)
        targets = dict(db.execute(select(m.Medicine.id, m.Medicine.stock)).all())
        report = seed_order_history(db, months=2, today=TEST_TODAY)
        yield db, report, targets, TEST_TODAY
    engine.dispose()


def test_orders_were_created(history):
    db, report, _, _ = history
    assert report.orders == db.scalar(select(func.count(m.Order.id))) > 50
    assert report.statuses[OrderStatus.DELIVERED] > report.statuses[OrderStatus.CANCELLED] > 0


def test_timestamps_are_inside_the_period_and_in_order(history):
    db, report, _, today = history
    first = datetime.combine(report.first_day, time.min)
    end = datetime.combine(today, time(23, 59))
    for o in db.scalars(select(m.Order)):
        assert first <= o.placed_at < end
        if o.dispatched_at:
            assert o.placed_at < o.dispatched_at <= end
        if o.delivered_at:
            assert o.dispatched_at <= o.delivered_at <= end


def test_recent_orders_are_still_open_old_ones_closed(history):
    db, _, _, today = history
    for o in db.scalars(select(m.Order)):
        age = (today - o.placed_at.date()).days
        if o.status in (OrderStatus.PLACED, OrderStatus.ON_HOLD):
            assert age < 3
        if age >= 7:
            assert o.status in (OrderStatus.DELIVERED, OrderStatus.CANCELLED)


def test_stock_is_never_negative_and_ledger_adds_up(history):
    db, _, targets, _ = history
    ledger = dict(db.execute(select(m.StockMovement.medicine_id, func.sum(m.StockMovement.change))
                             .group_by(m.StockMovement.medicine_id)).all())
    for med in db.scalars(select(m.Medicine)):
        assert med.stock >= 0
        assert ledger.get(med.id, 0) == med.stock
        assert med.stock == targets[med.id]  # stock take restored the demo levels


def test_old_orders_are_paid(history):
    db, report, _, _ = history
    assert report.payments > 0
    for p in db.scalars(select(m.Pharmacy)):
        assert 0 <= p.outstanding_balance <= p.credit_limit * 3


def test_season_multipliers():
    assert season(Category.ANTIBIOTIC, 8) > 1 and season(Category.ANTIBIOTIC, 12) == 1
    assert season(Category.COUGH_COLD, 1) > 1 and season(Category.COUGH_COLD, 6) == 1
    assert season(Category.CARDIAC, 8) == 1
