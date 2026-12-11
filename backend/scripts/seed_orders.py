"""Seed part 2: ~12 months of realistic order history, made through the real services.

Every order goes through orders.place_order / change_status, so prices, discounts,
GST, stock reservation, the ledger and the audit log are exactly what the live
system would produce. Rows are then backdated to the simulated moment.

Realism:
- each pharmacy has a usual basket and order frequency (bigger tiers order more)
- seasonality: fever/antibiotics Jul-Sep, cough/cold Nov-Feb, allergy Mar-Apr
- mild growth over the year; a few pharmacies stop ordering (churn)
- old orders DELIVERED (paid on delivery), ~4% CANCELLED; recent ones PLACED/DISPATCHED,
  plus a few recent bulk orders over the credit limit left ON_HOLD for the admin
- stock is restocked before it would run out; a final dated "stock take" returns
  every medicine to its seeded level so the demo's low/out/expiring alerts remain
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db import models as m
from app.db.enums import ActorType, Category, OrderStatus, Tier
from app.services import inventory, orders, pharmacies

ORDERS_PER_MONTH = {Tier.GOLD: 14, Tier.SILVER: 9, Tier.STANDARD: 5}
QTY_MULTIPLIER = {Tier.GOLD: 3, Tier.SILVER: 2, Tier.STANDARD: 1}
POPULARITY = {  # how often a category appears in a usual basket
    Category.FEVER_PAIN: 5, Category.GASTRO: 4, Category.ANTIBIOTIC: 4, Category.COUGH_COLD: 3,
    Category.ALLERGY: 3, Category.VITAMINS: 3, Category.DIABETES: 2, Category.CARDIAC: 2,
}
CANCEL_REASONS = ["Ordered by mistake", "Duplicate order", "Pharmacy changed quantity",
                  "Bought locally instead", "Delivery date not suitable"]
CHURNED = 3
DEMO_PHONES = {"919876543210", "918765432109", "919999999999"}


def season(category: Category, month: int) -> float:
    if category in (Category.FEVER_PAIN, Category.ANTIBIOTIC) and month in (7, 8, 9):
        return 1.8  # monsoon fevers and infections
    if category == Category.COUGH_COLD and month in (11, 12, 1, 2):
        return 2.0  # winter
    if category == Category.ALLERGY and month in (3, 4):
        return 1.4  # spring pollen
    return 1.0


@dataclass
class HistoryReport:
    orders: int = 0
    statuses: Counter = field(default_factory=Counter)
    restocks: int = 0
    payments: int = 0
    churned: list[str] = field(default_factory=list)
    first_day: date | None = None


class Clock:
    """Backdates the audit/ledger rows each service call just created."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.audit_mark = db.scalar(select(func.max(m.AuditLog.id))) or 0
        self.move_mark = db.scalar(select(func.max(m.StockMovement.id))) or 0

    def stamp(self, when: datetime) -> None:
        self.db.flush()
        for model, mark in ((m.AuditLog, "audit_mark"), (m.StockMovement, "move_mark")):
            last = getattr(self, mark)
            self.db.execute(update(model).where(model.id > last).values(created_at=when)
                            .execution_options(synchronize_session=False))
            setattr(self, mark, self.db.scalar(select(func.max(model.id))) or last)


def _plan_orders(rng, pharmacy_list, medicines, start: date, today: date):
    """Return [(when, pharmacy, [(medicine, qty)])] for the whole period, sorted by time."""
    plan = []
    candidates = [p for p in pharmacy_list if p.phone not in DEMO_PHONES and p.tier == Tier.STANDARD]
    churn_after = {p.id: start + timedelta(days=rng.randint(120, 240))
                   for p in rng.sample(candidates, min(CHURNED, len(candidates)))}
    weights = [POPULARITY[med.category] for med in medicines]
    total_days = (today - start).days

    for p in pharmacy_list:
        usual = list({id(x): x for x in rng.choices(medicines, weights, k=rng.randint(10, 16))}.values())
        day = start
        while day < today:
            month_start, month = day, day.month
            next_month = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
            month_end = min(next_month, today)
            growth = 0.85 + 0.3 * (day - start).days / total_days  # mild growth over the year
            busy = max(season(c, month) for c in {x.category for x in usual})
            expected = ORDERS_PER_MONTH[p.tier] * growth * (1 + 0.15 * (busy > 1))
            expected *= (month_end - month_start).days / 30
            for _ in range(max(0, round(rng.gauss(expected, expected * 0.25)))):
                when_day = month_start + timedelta(days=rng.randrange((month_end - month_start).days))
                if p.id in churn_after and when_day >= churn_after[p.id]:
                    continue
                lines = rng.choices(usual, [season(x.category, month) for x in usual],
                                    k=rng.randint(2, min(6, len(usual))))
                big_order = (today - when_day).days < 3 and rng.random() < 0.15
                basket = {}
                for med in lines:
                    qty = rng.choice([2, 3, 5, 5, 10, 10, 20]) * QTY_MULTIPLIER[p.tier]
                    if big_order:  # a few recent bulk orders: over credit -> ON_HOLD demo
                        qty *= 25
                    basket[med.id] = (med.id, max(1, round(qty * season(med.category, month))))
                when = datetime.combine(when_day, time(rng.randint(9, 19), rng.randint(0, 59)))
                plan.append((when, p.id, list(basket.values())))
            day = next_month
    plan.sort(key=lambda item: (item[0], item[1]))
    return plan, [p.name for p in pharmacy_list if p.id in churn_after]


def seed_order_history(db: Session, *, seed: int = 42, months: int = 12,
                       today: date | None = None) -> HistoryReport:
    """Generate order history up to `today`. Commits every 50 orders."""
    rng = random.Random(seed + 1)
    today = today or date.today()
    start = today - timedelta(days=round(months * 30.4))
    report = HistoryReport(first_day=start)
    clock = Clock(db)

    pharmacy_list = list(db.scalars(select(m.Pharmacy).order_by(m.Pharmacy.id)))
    medicines = list(db.scalars(select(m.Medicine).where(m.Medicine.is_active.is_(True))
                                .order_by(m.Medicine.id)))
    target_stock = {med.id: med.stock for med in medicines}

    # The seed's opening-stock entries happened "before" the history starts.
    db.execute(update(m.StockMovement).values(created_at=datetime.combine(start, time(8)))
               .execution_options(synchronize_session=False))
    clock.stamp(datetime.combine(start, time(8)))

    plan, report.churned = _plan_orders(rng, pharmacy_list, medicines, start, today)
    for n, (when, pharmacy_id, basket) in enumerate(plan, 1):
        if n % 50 == 0:  # keep the session small: flushes stay fast
            db.commit()
            db.expunge_all()

        for med_id, qty in basket:  # restock before it would run low
            med = db.get(m.Medicine, med_id)
            if med.stock - qty < med.reorder_level:
                packs = max(qty, med.reorder_level * rng.randint(4, 8))
                inventory.restock(db, med.id, packs, note="Supplier delivery (seed)")
                clock.stamp(when - timedelta(hours=2))
                report.restocks += 1

        order = orders.place_order(db, pharmacy_id, basket,
                                   actor_type=ActorType.AGENT, today=when.date())
        order.placed_at = when
        clock.stamp(when)
        _age_order(db, rng, order, when, today, clock, report)
        report.orders += 1
        report.statuses[order.status] += 1

    # Stock take: bring every medicine back to its seeded level (keeps demo alerts).
    stock_take = datetime.combine(today - timedelta(days=1), time(19))
    db.commit()
    db.expunge_all()
    for med_id, target in target_stock.items():
        if (diff := target - db.get(m.Medicine, med_id).stock) != 0:
            inventory.adjust(db, med_id, diff, note="Stock take (seed)")
    clock.stamp(stock_take)
    db.commit()
    return report


def _age_order(db, rng, order, when: datetime, today: date, clock: Clock, report) -> None:
    """Move an order along its life according to how old it is."""
    age = (today - when.date()).days
    after = lambda days, hours=0: when + timedelta(days=days, hours=hours)  # noqa: E731

    if order.status == OrderStatus.ON_HOLD:
        if age < 3:
            return  # still waiting for an admin: shows up in the dashboard
        if rng.random() < 0.85:
            orders.approve(db, order.id)
            clock.stamp(after(0, 3))
        else:
            orders.cancel(db, order.id, reason="Credit check failed")
            order.cancelled_at = after(0, 3)
            clock.stamp(order.cancelled_at)
            return

    if age >= 2 and rng.random() < 0.04:
        orders.cancel(db, order.id, reason=rng.choice(CANCEL_REASONS))
        order.cancelled_at = after(0, 1)
        clock.stamp(order.cancelled_at)
        return
    if age < 2:
        return  # recent: still PLACED
    orders.dispatch(db, order.id)
    order.dispatched_at = after(1)
    clock.stamp(order.dispatched_at)
    if age < 4 and rng.random() < 0.6:
        return  # still on the road
    orders.deliver(db, order.id)
    order.delivered_at = min(after(rng.randint(2, 3)), datetime.combine(today, time(9)))
    clock.stamp(order.delivered_at)
    if age >= 7:  # paid on delivery; the last week stays outstanding
        pharmacies.record_payment(db, order.pharmacy_id, order.total_amount, note="Paid on delivery (seed)")
        clock.stamp(order.delivered_at)
        report.payments += 1
