import csv
import io
from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Response
from sqlalchemy import Select, or_, select
from sqlalchemy.orm import joinedload

from app.api.deps import ERROR_RESPONSES, DbSession, Paging, Today, paginate_query
from app.db.enums import ActorType, OrderStatus
from app.db.models import Order, Pharmacy
from app.schemas.common import AuditEventOut, Page
from app.schemas.orders import CancelIn, NotesIn, OrderCreate, OrderDetailOut, OrderOut, OrderSummaryOut
from app.services import orders
from app.services.audit import list_events

router = APIRouter(prefix="/api/admin/orders", tags=["admin: orders"], responses=ERROR_RESPONSES)


def _filtered(
    status: OrderStatus | None, date_from: date | None, date_to: date | None, q: str | None
) -> Select:
    query = select(Order).join(Order.pharmacy).options(joinedload(Order.pharmacy))
    if status:
        query = query.where(Order.status == status)
    if date_from:
        query = query.where(Order.placed_at >= datetime.combine(date_from, time.min))
    if date_to:  # inclusive: the whole "to" day
        query = query.where(Order.placed_at < datetime.combine(date_to + timedelta(days=1), time.min))
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(Order.order_number.ilike(like), Pharmacy.name.ilike(like),
                                Pharmacy.phone.like(like)))
    return query.order_by(Order.placed_at.desc(), Order.id.desc())


Status = Annotated[OrderStatus | None, Query()]
From = Annotated[date | None, Query(alias="from")]
To = Annotated[date | None, Query(alias="to")]


@router.get("", response_model=Page[OrderSummaryOut])
def list_orders(db: DbSession, page: Paging, status: Status = None, date_from: From = None,
                date_to: To = None, q: str | None = None):
    """Orders table: newest first, filter by status / date range / search text."""
    items, total = paginate_query(db, _filtered(status, date_from, date_to, q), page)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/export.csv", response_class=Response)
def export_csv(db: DbSession, status: Status = None, date_from: From = None,
               date_to: To = None, q: str | None = None):
    """Same filters as the list, every matching row, as a spreadsheet."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["order_number", "placed_at", "pharmacy", "phone", "status", "items",
                     "subtotal", "discount", "gst", "total"])
    for o in db.scalars(_filtered(status, date_from, date_to, q).options(joinedload(Order.items))).unique():
        writer.writerow([o.order_number, o.placed_at.isoformat(timespec="seconds"), o.pharmacy.name,
                         o.pharmacy.phone, o.status, len(o.items), o.subtotal, o.discount_amount,
                         o.gst_amount, o.total_amount])
    return Response(buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="orders.csv"'})


@router.post("", response_model=OrderOut, status_code=201)
def create_order(body: OrderCreate, db: DbSession, today: Today):
    """Place an order on a pharmacy's behalf (e.g. taken over the phone)."""
    order = orders.place_order(db, body.pharmacy_id, [(i.medicine_id, i.quantity) for i in body.items],
                               channel=body.channel, actor_type=ActorType.ADMIN, today=today)
    db.commit()
    return order


@router.get("/{order_id}", response_model=OrderDetailOut)
def get_order(order_id: int, db: DbSession):
    """Detail drawer: items, price breakdown and the audit timeline."""
    order = orders.get_order(db, order_id)
    out = OrderDetailOut.model_validate(order)
    out.timeline = [AuditEventOut.model_validate(e)
                    for e in list_events(db, entity_type="order", entity_id=order_id)]
    return out


def _action(fn, order_id: int, db: DbSession, **kw):
    order = fn(db, order_id, **kw)
    db.commit()
    return order


@router.post("/{order_id}/approve", response_model=OrderOut)
def approve(order_id: int, db: DbSession):
    """ON_HOLD -> PLACED."""
    return _action(orders.approve, order_id, db)


@router.post("/{order_id}/dispatch", response_model=OrderOut)
def dispatch(order_id: int, db: DbSession):
    """PLACED -> DISPATCHED."""
    return _action(orders.dispatch, order_id, db)


@router.post("/{order_id}/deliver", response_model=OrderOut)
def deliver(order_id: int, db: DbSession):
    """DISPATCHED -> DELIVERED."""
    return _action(orders.deliver, order_id, db)


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel(order_id: int, body: CancelIn, db: DbSession):
    """ON_HOLD or PLACED -> CANCELLED. Gives the stock back."""
    return _action(orders.cancel, order_id, db, reason=body.reason)


@router.patch("/{order_id}/notes", response_model=OrderOut)
def set_notes(order_id: int, body: NotesIn, db: DbSession):
    return _action(orders.set_notes, order_id, db, notes=body.notes)
