"""Pharmacies: lookup by phone, list with stats, detail analytics, edits, payments.

Stats count only real sales: PLACED, DISPATCHED and DELIVERED orders.
ON_HOLD (not approved yet) and CANCELLED orders are not revenue.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from app.db.enums import ActorType, Category, OrderStatus, Tier, Zone
from app.db.models import Medicine, Order, OrderItem, Pharmacy
from app.errors import ConflictError, NotFoundError, ValidationFailedError
from app.services.audit import log_event
from app.services.pricing import to_money

COUNTED = (OrderStatus.PLACED, OrderStatus.DISPATCHED, OrderStatus.DELIVERED)
ZERO = Decimal("0.00")


def normalize_phone(phone: str) -> str:
    """'+91 98765-43210' / '9876543210' -> '919876543210'."""
    digits = re.sub(r"\D", "", phone)
    return "91" + digits if len(digits) == 10 else digits


def get_by_phone(db: Session, phone: str) -> Pharmacy | None:
    """Who is chatting? Inactive pharmacies are treated as unknown."""
    return db.scalar(
        select(Pharmacy).where(Pharmacy.phone == normalize_phone(phone), Pharmacy.is_active.is_(True))
    )


def get_pharmacy(db: Session, pharmacy_id: int) -> Pharmacy:
    """The pharmacy, or NotFoundError (inactive ones too: admins can still see them)."""
    pharmacy = db.get(Pharmacy, pharmacy_id)
    if pharmacy is None:
        raise NotFoundError("Pharmacy not found", pharmacy_id=pharmacy_id)
    return pharmacy


class PharmacySummary(BaseModel):
    id: int
    name: str
    phone: str
    zone: Zone
    tier: Tier
    is_active: bool
    credit_limit: Decimal
    outstanding_balance: Decimal
    order_count: int
    lifetime_value: Decimal
    last_order_at: datetime | None


def _summary_query() -> Select:
    counted = and_(Order.pharmacy_id == Pharmacy.id, Order.status.in_(COUNTED))
    return (
        select(
            Pharmacy,
            func.count(Order.id),
            func.coalesce(func.sum(Order.total_amount), 0),
            func.max(Order.placed_at),
        )
        .outerjoin(Order, counted)
        .group_by(Pharmacy.id)
    )


def _summary(row) -> PharmacySummary:
    p, count, value, last = row
    return PharmacySummary(
        id=p.id, name=p.name, phone=p.phone, zone=p.zone, tier=p.tier, is_active=p.is_active,
        credit_limit=p.credit_limit, outstanding_balance=p.outstanding_balance,
        order_count=count, lifetime_value=to_money(Decimal(str(value))), last_order_at=last,
    )


def list_pharmacies(
    db: Session, *, tier: Tier | None = None, zone: Zone | None = None, q: str | None = None
) -> list[PharmacySummary]:
    """All pharmacies with stats, best customers first."""
    query = _summary_query()
    if tier:
        query = query.where(Pharmacy.tier == tier)
    if zone:
        query = query.where(Pharmacy.zone == zone)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(Pharmacy.name.ilike(like), Pharmacy.owner_name.ilike(like),
                                Pharmacy.phone.like(like)))
    rows = db.execute(query).all()
    return sorted((_summary(r) for r in rows), key=lambda s: (-s.lifetime_value, s.name))


class TopMedicine(BaseModel):
    medicine_id: int
    name: str
    quantity: int
    revenue: Decimal


class CategoryShare(BaseModel):
    category: Category
    revenue: Decimal
    share_pct: Decimal  # of this pharmacy's revenue, 1 decimal


class PharmacyDetail(PharmacySummary):
    top_medicines: list[TopMedicine]
    category_mix: list[CategoryShare]


def pharmacy_detail(db: Session, pharmacy_id: int, *, top_n: int = 5) -> PharmacyDetail:
    get_pharmacy(db, pharmacy_id)
    summary = _summary(db.execute(_summary_query().where(Pharmacy.id == pharmacy_id)).one())

    sales = (
        select(Medicine, func.sum(OrderItem.quantity), func.sum(OrderItem.line_total))
        .join(OrderItem, OrderItem.medicine_id == Medicine.id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.pharmacy_id == pharmacy_id, Order.status.in_(COUNTED))
        .group_by(Medicine.id)
    )
    per_medicine = [(m, int(qty), to_money(Decimal(str(rev)))) for m, qty, rev in db.execute(sales)]

    top = sorted(per_medicine, key=lambda r: (-r[1], r[0].name))[:top_n]
    by_category: dict[Category, Decimal] = {}
    for m, _, revenue in per_medicine:
        by_category[m.category] = by_category.get(m.category, ZERO) + revenue
    total = sum(by_category.values(), ZERO)
    mix = [
        CategoryShare(category=c, revenue=r, share_pct=(r * 100 / total).quantize(Decimal("0.1")))
        for c, r in sorted(by_category.items(), key=lambda i: -i[1])
    ]
    return PharmacyDetail(
        **summary.model_dump(),
        top_medicines=[TopMedicine(medicine_id=m.id, name=m.name, quantity=q, revenue=r) for m, q, r in top],
        category_mix=mix,
    )


def update_pharmacy(
    db: Session,
    pharmacy_id: int,
    *,
    tier: Tier | None = None,
    credit_limit: Decimal | None = None,
    is_active: bool | None = None,
    admin_id: int | None = None,
) -> Pharmacy:
    """Edit tier / credit limit / active flag. Records old -> new in the audit log."""
    pharmacy = get_pharmacy(db, pharmacy_id)
    if credit_limit is not None and credit_limit < 0:
        raise ValidationFailedError("Credit limit can't be negative")
    changes = {}
    for field, value in (("tier", tier), ("credit_limit", credit_limit), ("is_active", is_active)):
        if value is not None and getattr(pharmacy, field) != value:
            changes[field] = {"from": getattr(pharmacy, field), "to": value}
            setattr(pharmacy, field, to_money(value) if field == "credit_limit" else value)
    if changes:
        log_event(db, actor_type=ActorType.ADMIN, actor_id=admin_id, action="PHARMACY_UPDATED",
                  entity_type="pharmacy", entity_id=pharmacy.id, details=changes)
        db.flush()
    return pharmacy


def record_payment(
    db: Session,
    pharmacy_id: int,
    amount: Decimal,
    *,
    admin_id: int | None = None,
    note: str | None = None,
) -> Pharmacy:
    """Money received: reduces the outstanding balance (can't pay more than owed)."""
    pharmacy = get_pharmacy(db, pharmacy_id)
    amount = to_money(amount)
    if amount <= 0:
        raise ValidationFailedError("Payment must be more than zero", amount=amount)
    if amount > pharmacy.outstanding_balance:
        raise ValidationFailedError(
            f"Payment ₹{amount} is more than the outstanding ₹{pharmacy.outstanding_balance}",
            amount=amount, outstanding=pharmacy.outstanding_balance,
        )
    pharmacy.outstanding_balance -= amount
    log_event(db, actor_type=ActorType.ADMIN, actor_id=admin_id, action="PAYMENT_RECORDED",
              entity_type="pharmacy", entity_id=pharmacy.id,
              details={"amount": amount, "balance_after": pharmacy.outstanding_balance, "note": note})
    db.flush()
    return pharmacy


def create_pharmacy(
    db: Session,
    *,
    name: str,
    phone: str,
    zone: Zone,
    tier: Tier = Tier.STANDARD,
    credit_limit: Decimal = Decimal("50000"),
    owner_name: str | None = None,
    address: str | None = None,
    admin_id: int | None = None,
) -> Pharmacy:
    """Register a new customer. The phone is its chat identity, so it must be unique."""
    phone = normalize_phone(phone)
    if not re.fullmatch(r"91[6-9]\d{9}", phone):
        raise ValidationFailedError("Phone must be an Indian mobile number", phone=phone)
    if db.scalar(select(Pharmacy).where(Pharmacy.phone == phone)):
        raise ConflictError("A pharmacy with this phone already exists", phone=phone)
    pharmacy = Pharmacy(name=name, phone=phone, zone=zone, tier=tier, owner_name=owner_name,
                        address=address, credit_limit=to_money(credit_limit))
    db.add(pharmacy)
    db.flush()
    log_event(db, actor_type=ActorType.ADMIN, actor_id=admin_id, action="PHARMACY_CREATED",
              entity_type="pharmacy", entity_id=pharmacy.id, details={"name": name, "phone": phone})
    return pharmacy
