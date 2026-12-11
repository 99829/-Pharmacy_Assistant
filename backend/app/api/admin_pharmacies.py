from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.api.deps import ERROR_RESPONSES, DbSession, Paging, paginate_list, paginate_query
from app.db.enums import Tier, Zone
from app.db.models import Order
from app.schemas.common import Page
from app.schemas.orders import OrderSummaryOut
from app.schemas.pharmacies import (
    PaymentIn, PharmacyCreate, PharmacyDetail, PharmacySummary, PharmacyUpdate,
)
from app.services import pharmacies

router = APIRouter(prefix="/api/admin/pharmacies", tags=["admin: customers"],
                   responses=ERROR_RESPONSES)


@router.get("", response_model=Page[PharmacySummary])
def list_pharmacies(db: DbSession, page: Paging, tier: Tier | None = None,
                    zone: Zone | None = None, q: str | None = None):
    """Customers: lifetime value, order count, last order. Best customers first."""
    return paginate_list(pharmacies.list_pharmacies(db, tier=tier, zone=zone, q=q), page)


@router.get("/{pharmacy_id}", response_model=PharmacyDetail)
def get_pharmacy(pharmacy_id: int, db: DbSession):
    """Stats + top medicines + category mix."""
    return pharmacies.pharmacy_detail(db, pharmacy_id)


@router.post("", response_model=PharmacySummary, status_code=201)
def create_pharmacy(body: PharmacyCreate, db: DbSession):
    """Register a pharmacy. Its phone number is how the chat bot recognises it."""
    pharmacy = pharmacies.create_pharmacy(db, **body.model_dump())
    db.commit()
    return pharmacies.pharmacy_detail(db, pharmacy.id)


@router.patch("/{pharmacy_id}", response_model=PharmacySummary)
def update_pharmacy(pharmacy_id: int, body: PharmacyUpdate, db: DbSession):
    """Edit tier, credit limit or active flag (send only what changes)."""
    pharmacies.update_pharmacy(db, pharmacy_id, **body.model_dump(exclude_unset=True))
    db.commit()
    return pharmacies.pharmacy_detail(db, pharmacy_id)


@router.get("/{pharmacy_id}/orders", response_model=Page[OrderSummaryOut])
def pharmacy_orders(pharmacy_id: int, db: DbSession, page: Paging):
    """Order history (all statuses), newest first."""
    pharmacies.get_pharmacy(db, pharmacy_id)  # 404 if missing
    query = (select(Order).where(Order.pharmacy_id == pharmacy_id).options(joinedload(Order.pharmacy))
             .order_by(Order.placed_at.desc(), Order.id.desc()))
    items, total = paginate_query(db, query, page)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.post("/{pharmacy_id}/payments", response_model=PharmacySummary)
def record_payment(pharmacy_id: int, body: PaymentIn, db: DbSession):
    """Money received: lowers the outstanding balance."""
    pharmacies.record_payment(db, pharmacy_id, body.amount, note=body.note)
    db.commit()
    return pharmacies.pharmacy_detail(db, pharmacy_id)
