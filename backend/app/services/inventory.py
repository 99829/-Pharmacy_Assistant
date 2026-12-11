"""Inventory: stock status, restock/adjust, and the alerts list for the dashboard.

Every stock change goes through `move_stock()`, which writes a `stock_movements`
row (the ledger), so stock can always be explained line by line.
"""

from __future__ import annotations

from datetime import date, timedelta
from enum import StrEnum

from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.enums import ActorType, StockMovementReason
from app.db.models import Medicine, StockMovement
from app.errors import InsufficientStockError, NotFoundError, ValidationFailedError
from app.events import emit
from app.services.audit import log_event
from app.services.settings_service import get_typed


class StockStatus(StrEnum):
    # Ordered worst -> best; alerts are sorted in this order.
    EXPIRED = "EXPIRED"
    OUT = "OUT"
    EXPIRING = "EXPIRING"
    LOW = "LOW"
    OK = "OK"


_SEVERITY = {status: rank for rank, status in enumerate(StockStatus)}


def stock_issues(medicine: Medicine, *, today: date, expiry_days: int) -> list[StockStatus]:
    """Every problem with this medicine, worst first ([] = all fine)."""
    issues: list[StockStatus] = []
    if medicine.expiry_date is not None:
        if medicine.expiry_date <= today:
            issues.append(StockStatus.EXPIRED)
        elif medicine.expiry_date <= today + timedelta(days=expiry_days):
            issues.append(StockStatus.EXPIRING)
    if medicine.stock <= 0:
        issues.append(StockStatus.OUT)
    elif medicine.stock <= medicine.reorder_level:
        issues.append(StockStatus.LOW)
    return sorted(issues, key=_SEVERITY.__getitem__)


def stock_status(medicine: Medicine, *, today: date, expiry_days: int) -> StockStatus:
    """The single worst status (what a badge on the dashboard shows)."""
    issues = stock_issues(medicine, today=today, expiry_days=expiry_days)
    return issues[0] if issues else StockStatus.OK


class InventoryAlert(BaseModel):
    medicine_id: int
    sku: str
    name: str
    status: StockStatus
    issues: list[StockStatus]
    stock: int
    reorder_level: int
    expiry_date: date | None


def alerts(db: Session, *, today: date | None = None) -> list[InventoryAlert]:
    """Active medicines that need attention, worst first."""
    today = today or date.today()
    expiry_days = get_typed(db, "expiry_alert_days")
    found: list[InventoryAlert] = []
    for med in db.scalars(select(Medicine).where(Medicine.is_active.is_(True))):
        issues = stock_issues(med, today=today, expiry_days=expiry_days)
        if issues:
            found.append(
                InventoryAlert(
                    medicine_id=med.id, sku=med.sku, name=med.name, status=issues[0],
                    issues=issues, stock=med.stock, reorder_level=med.reorder_level,
                    expiry_date=med.expiry_date,
                )
            )
    return sorted(found, key=lambda a: (_SEVERITY[a.status], a.stock, a.name))


def move_stock(
    db: Session,
    medicine_id: int,
    change: int,
    reason: StockMovementReason,
    *,
    order_id: int | None = None,
    admin_id: int | None = None,
    note: str | None = None,
) -> StockMovement:
    """Change stock atomically and record it in the ledger.

    The UPDATE only succeeds if stock stays >= 0, so two orders racing for the
    last packs can never push stock negative.
    """
    if change == 0:
        raise ValidationFailedError("Stock change cannot be zero")
    if db.get(Medicine, medicine_id) is None:
        raise NotFoundError("Medicine not found", medicine_id=medicine_id)

    result = db.execute(
        update(Medicine)
        .where(Medicine.id == medicine_id, Medicine.stock + change >= 0)
        .values(stock=Medicine.stock + change)
        .execution_options(synchronize_session=False)
    )
    medicine = db.get(Medicine, medicine_id)
    db.refresh(medicine, ["stock"])
    if result.rowcount == 0:
        raise InsufficientStockError(
            f"Not enough stock for {medicine.name}: have {medicine.stock}, need {-change}",
            medicine_id=medicine_id, available=medicine.stock, requested=-change,
        )

    movement = StockMovement(
        medicine_id=medicine_id, change=change, reason=reason,
        order_id=order_id, admin_user_id=admin_id, note=note,
    )
    db.add(movement)
    db.flush()
    if change < 0 and medicine.stock <= medicine.reorder_level:
        emit(db, "stock.low", medicine_id=medicine.id, name=medicine.name, stock=medicine.stock,
             reorder_level=medicine.reorder_level)
    return movement


def _audit(db: Session, action: str, movement: StockMovement, admin_id: int | None, **extra) -> None:
    log_event(
        db,
        actor_type=ActorType.ADMIN if admin_id else ActorType.SYSTEM,
        actor_id=admin_id,
        action=action,
        entity_type="medicine",
        entity_id=movement.medicine_id,
        details={"change": movement.change, "stock_after": movement.medicine.stock,
                 "note": movement.note, **extra},
    )


def restock(
    db: Session,
    medicine_id: int,
    packs: int,
    *,
    admin_id: int | None = None,
    expiry_date: date | None = None,
    note: str | None = None,
) -> Medicine:
    """New stock arrived. Optionally record the new batch's expiry date."""
    if packs <= 0:
        raise ValidationFailedError("Restock quantity must be positive", packs=packs)
    movement = move_stock(db, medicine_id, packs, StockMovementReason.RESTOCK,
                          admin_id=admin_id, note=note)
    if expiry_date is not None:
        movement.medicine.expiry_date = expiry_date
    _audit(db, "STOCK_RESTOCKED", movement, admin_id, expiry_date=expiry_date)
    return movement.medicine


def adjust(
    db: Session,
    medicine_id: int,
    change: int,
    *,
    note: str,
    admin_id: int | None = None,
) -> Medicine:
    """Manual correction (damaged, stock count mismatch...). A reason note is required."""
    if not note or not note.strip():
        raise ValidationFailedError("A note explaining the adjustment is required")
    movement = move_stock(db, medicine_id, change, StockMovementReason.ADJUSTMENT,
                          admin_id=admin_id, note=note.strip())
    _audit(db, "STOCK_ADJUSTED", movement, admin_id)
    return movement.medicine
