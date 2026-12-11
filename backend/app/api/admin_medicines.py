from fastapi import APIRouter
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import ERROR_RESPONSES, DbSession, Paging, Today, paginate_list
from app.db.enums import Category
from app.db.models import Medicine, MedicineIngredient, StockMovement
from app.schemas.common import AuditEventOut, Page
from app.schemas.medicines import (
    AdjustIn, IngredientOut, MedicineCreate, MedicineDetailOut, MedicineOut, MedicineUpdate,
    RestockIn, StockMovementOut,
)
from app.services import inventory, medicines
from app.services.audit import list_events
from app.services.inventory import InventoryAlert, StockStatus
from app.services.settings_service import get_typed

router = APIRouter(prefix="/api/admin", tags=["admin: stock"], responses=ERROR_RESPONSES)


def _with_status(db: Session, medicine: Medicine, today) -> MedicineOut:
    status = inventory.stock_status(medicine, today=today, expiry_days=get_typed(db, "expiry_alert_days"))
    return MedicineOut.model_validate(medicine).model_copy(update={"status": status})


@router.get("/medicines", response_model=Page[MedicineOut])
def list_medicines(db: DbSession, page: Paging, today: Today, category: Category | None = None,
                   status: StockStatus | None = None, q: str | None = None):
    """Inventory list with a stock status badge per medicine."""
    query = select(Medicine).order_by(Medicine.name)
    if category:
        query = query.where(Medicine.category == category)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(Medicine.name.ilike(like), Medicine.sku.ilike(like),
                                Medicine.generic_name.ilike(like)))
    rows = [_with_status(db, m, today) for m in db.scalars(query)]
    if status:  # status depends on "today", so it is filtered after loading (catalogue is small)
        rows = [r for r in rows if r.status == status]
    return paginate_list(rows, page)


@router.get("/stock/alerts", response_model=list[InventoryAlert])
def stock_alerts(db: DbSession, today: Today):
    """Expired, out of stock, expiring soon and low stock: worst first."""
    return inventory.alerts(db, today=today)


@router.get("/medicines/{medicine_id}", response_model=MedicineDetailOut)
def get_medicine(medicine_id: int, db: DbSession, today: Today):
    """Detail: composition, aliases, recent stock movements, audit timeline."""
    medicines.get_medicine(db, medicine_id)  # 404 if missing
    m = db.scalar(select(Medicine).where(Medicine.id == medicine_id).options(
        selectinload(Medicine.aliases),
        selectinload(Medicine.ingredients).selectinload(MedicineIngredient.ingredient)))
    movements = db.scalars(select(StockMovement).where(StockMovement.medicine_id == medicine_id)
                           .order_by(StockMovement.id.desc()).limit(50))
    return MedicineDetailOut(
        **_with_status(db, m, today).model_dump(),
        aliases=sorted(a.alias for a in m.aliases),
        ingredients=[IngredientOut(name=i.ingredient.name, strength=i.strength) for i in m.ingredients],
        movements=[StockMovementOut.model_validate(mv) for mv in movements],
        timeline=[AuditEventOut.model_validate(e)
                  for e in list_events(db, entity_type="medicine", entity_id=medicine_id)],
    )


@router.post("/medicines", response_model=MedicineOut, status_code=201)
def create_medicine(body: MedicineCreate, db: DbSession, today: Today):
    """Add a catalogue item (starts with 0 stock; then restock it)."""
    data = body.model_dump(exclude={"aliases"})
    medicine = medicines.create_medicine(db, data, aliases=body.aliases)
    db.commit()
    return _with_status(db, medicine, today)


@router.patch("/medicines/{medicine_id}", response_model=MedicineOut)
def update_medicine(medicine_id: int, body: MedicineUpdate, db: DbSession, today: Today):
    """Edit price, MRP, GST, reorder level, pack size, active flag; add aliases."""
    data = body.model_dump(exclude_unset=True)
    add_aliases = data.pop("add_aliases", [])
    nullable = {"mrp", "pack_size"}
    changes = {k: v for k, v in data.items() if v is not None or k in nullable}
    medicine = medicines.update_medicine(db, medicine_id, changes, add_aliases=add_aliases)
    db.commit()
    return _with_status(db, medicine, today)


@router.post("/medicines/{medicine_id}/restock", response_model=MedicineOut)
def restock(medicine_id: int, body: RestockIn, db: DbSession, today: Today):
    medicine = inventory.restock(db, medicine_id, body.packs, expiry_date=body.expiry_date, note=body.note)
    db.commit()
    return _with_status(db, medicine, today)


@router.post("/medicines/{medicine_id}/adjust", response_model=MedicineOut)
def adjust(medicine_id: int, body: AdjustIn, db: DbSession, today: Today):
    """Manual correction (damaged, count mismatch). A note is required."""
    medicine = inventory.adjust(db, medicine_id, body.change, note=body.note)
    db.commit()
    return _with_status(db, medicine, today)
