"""Orders: place an order safely, then move it through its life (state machine).

place_order() runs inside a SAVEPOINT: if any line can't be reserved, every
reservation and the order row itself are undone, and the error is raised.
Like all services, it flushes but never commits; the caller commits.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import ActorType, Channel, OrderStatus, StockMovementReason
from app.db.models import Medicine, Order, OrderItem, Pharmacy, utcnow
from app.errors import ConflictError, InvalidTransitionError, NotFoundError, ValidationFailedError
from app.events import emit
from app.services.audit import log_event
from app.services.inventory import move_stock
from app.services.pricing import line_for, load_pricing_rules, price_order
from app.services.settings_service import get_typed

S = OrderStatus
ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    S.ON_HOLD: {S.PLACED, S.CANCELLED},  # admin approves / rejects
    S.PLACED: {S.DISPATCHED, S.CANCELLED},
    S.DISPATCHED: {S.DELIVERED},  # on the truck: can't cancel any more
    S.DELIVERED: set(),
    S.CANCELLED: set(),
}
_TIMESTAMP = {S.DISPATCHED: "dispatched_at", S.DELIVERED: "delivered_at", S.CANCELLED: "cancelled_at"}


def get_order(db: Session, order_id: int) -> Order:
    order = db.get(Order, order_id)
    if order is None:
        raise NotFoundError("Order not found", order_id=order_id)
    return order


def next_order_number(db: Session, year: int) -> str:
    """ORD-2026-00001, ORD-2026-00002, ... (restarts each year)."""
    prefix = f"ORD-{year}-"
    last = db.scalar(select(func.max(Order.order_number)).where(Order.order_number.like(f"{prefix}%")))
    seq = int(last.removeprefix(prefix)) + 1 if last else 1
    return f"{prefix}{seq:05d}"


def _hold_reasons(pharmacy: Pharmacy, total: Decimal, quantities: list[int], max_qty: int) -> list[str]:
    reasons = []
    if pharmacy.outstanding_balance + total > pharmacy.credit_limit:
        reasons.append(
            f"CREDIT_LIMIT: {pharmacy.outstanding_balance + total} > {pharmacy.credit_limit}"
        )
    if (biggest := max(quantities)) > max_qty:
        reasons.append(f"MAX_QTY: {biggest} > {max_qty}")
    return reasons


def place_order(
    db: Session,
    pharmacy_id: int,
    items: Sequence[tuple[int, int]],
    *,
    channel: Channel = Channel.SIMULATOR,
    actor_type: ActorType = ActorType.AGENT,
    actor_id: int | None = None,
    today: date | None = None,
) -> Order:
    """items = [(medicine_id, quantity), ...]. Returns a PLACED or ON_HOLD order."""
    today = today or date.today()
    pharmacy = db.get(Pharmacy, pharmacy_id)
    if pharmacy is None or not pharmacy.is_active:
        raise NotFoundError("Pharmacy not found", pharmacy_id=pharmacy_id)
    if not items:
        raise ValidationFailedError("An order needs at least one item")

    # 1. Re-price from the database (never trust prices from the chat).
    medicines: dict[int, Medicine] = {}
    for medicine_id, _ in items:
        med = db.get(Medicine, medicine_id)
        if med is None or not med.is_active:
            raise NotFoundError("Medicine not found", medicine_id=medicine_id)
        if med.expiry_date is not None and med.expiry_date <= today:
            raise ConflictError(f"{med.name} is expired and can't be sold", medicine_id=medicine_id)
        medicines[medicine_id] = med
    quote = price_order(
        [line_for(medicines[mid], qty) for mid, qty in items],
        load_pricing_rules(db, pharmacy.tier),
    )

    # 2. Business rules -> PLACED or ON_HOLD.
    reasons = _hold_reasons(pharmacy, quote.total_amount, [q for _, q in items],
                            get_typed(db, "max_line_qty"))
    status = S.ON_HOLD if reasons else S.PLACED

    # 3. Everything that writes happens in one savepoint: all or nothing.
    with db.begin_nested():
        order = Order(
            order_number=next_order_number(db, today.year),
            pharmacy_id=pharmacy.id, status=status, channel=channel,
            subtotal=quote.subtotal, discount_amount=quote.discount_amount,
            taxable_amount=quote.taxable_amount, gst_amount=quote.gst_amount,
            total_amount=quote.total_amount, hold_reason="; ".join(reasons) or None,
            items=[
                OrderItem(
                    medicine_id=line.medicine_id, quantity=line.quantity,
                    unit_price=line.unit_price, discount_pct=line.discount_pct,
                    gst_rate=line.gst_rate, line_total=line.line_total,
                )
                for line in quote.lines
            ],
        )
        db.add(order)
        db.flush()
        for line in quote.lines:  # conditional UPDATE: fails if stock ran out
            move_stock(db, line.medicine_id, -line.quantity, StockMovementReason.ORDER_RESERVED,
                       order_id=order.id)
        if status == S.PLACED:
            pharmacy.outstanding_balance += order.total_amount
        log_event(
            db, actor_type=actor_type, actor_id=actor_id,
            action="ORDER_PLACED" if status == S.PLACED else "ORDER_ON_HOLD",
            entity_type="order", entity_id=order.id,
            details={"order_number": order.order_number, "total": order.total_amount,
                     "hold_reason": order.hold_reason},
        )
    summary = {"order_id": order.id, "order_number": order.order_number, "status": order.status,
               "pharmacy_id": pharmacy.id, "pharmacy_name": pharmacy.name,
               "total": str(order.total_amount), "channel": channel}
    emit(db, "order.created", **summary)
    if status == S.ON_HOLD:
        emit(db, "order.flagged", **summary, hold_reason=order.hold_reason)
    return order


def change_status(
    db: Session,
    order_id: int,
    new_status: OrderStatus,
    *,
    actor_type: ActorType = ActorType.ADMIN,
    actor_id: int | None = None,
    reason: str | None = None,
) -> Order:
    """The only way an order's status changes. Illegal moves raise ConflictError."""
    order = get_order(db, order_id)
    old = order.status
    if new_status not in ALLOWED_TRANSITIONS[old]:
        raise InvalidTransitionError(f"Order {order.order_number} can't go from {old} to {new_status}",
                            order_id=order_id, current=old, requested=new_status)
    if new_status == S.CANCELLED and not (reason and reason.strip()):
        raise ValidationFailedError("A cancel reason is required")

    with db.begin_nested():
        if new_status == S.CANCELLED:
            for item in order.items:  # give the stock back
                move_stock(db, item.medicine_id, item.quantity, StockMovementReason.ORDER_CANCELLED,
                           order_id=order.id)
            order.cancel_reason = reason.strip()
            if old == S.PLACED:  # only PLACED orders were added to the balance
                order.pharmacy.outstanding_balance -= order.total_amount
        if old == S.ON_HOLD and new_status == S.PLACED:  # admin approved
            order.pharmacy.outstanding_balance += order.total_amount
        if field := _TIMESTAMP.get(new_status):
            setattr(order, field, utcnow())
        order.status = new_status
        log_event(
            db, actor_type=actor_type, actor_id=actor_id, action="ORDER_STATUS_CHANGED",
            entity_type="order", entity_id=order.id,
            details={"from": old, "to": new_status, "reason": reason},
        )
    emit(db, "order.status_changed", order_id=order.id, order_number=order.order_number,
         pharmacy_id=order.pharmacy_id, pharmacy_name=order.pharmacy.name, actor_type=actor_type,
         total=str(order.total_amount), reason=reason, **{"from": old, "to": new_status})
    return order


def approve(db: Session, order_id: int, **kw) -> Order:
    return change_status(db, order_id, S.PLACED, **kw)


def dispatch(db: Session, order_id: int, **kw) -> Order:
    return change_status(db, order_id, S.DISPATCHED, **kw)


def deliver(db: Session, order_id: int, **kw) -> Order:
    return change_status(db, order_id, S.DELIVERED, **kw)


def cancel(db: Session, order_id: int, reason: str, **kw) -> Order:
    return change_status(db, order_id, S.CANCELLED, reason=reason, **kw)


def set_notes(db: Session, order_id: int, notes: str | None, *, actor_id: int | None = None) -> Order:
    """Free-text admin notes on an order (any status)."""
    order = get_order(db, order_id)
    order.admin_notes = (notes or "").strip() or None
    log_event(db, actor_type=ActorType.ADMIN, actor_id=actor_id, action="ORDER_NOTES_UPDATED",
              entity_type="order", entity_id=order.id, details={"notes": order.admin_notes})
    db.flush()
    return order
