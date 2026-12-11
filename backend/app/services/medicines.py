"""Catalogue edits from the dashboard: add a medicine, edit price/reorder level/etc."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalogue_data import normalize_name
from app.db.enums import ActorType
from app.db.models import Medicine, MedicineAlias
from app.errors import ConflictError, NotFoundError, ValidationFailedError
from app.services.audit import log_event

EDITABLE = ("unit_price", "mrp", "gst_rate", "reorder_level", "is_active", "pack_size")


def get_medicine(db: Session, medicine_id: int) -> Medicine:
    medicine = db.get(Medicine, medicine_id)
    if medicine is None:
        raise NotFoundError("Medicine not found", medicine_id=medicine_id)
    return medicine


def _check_price(unit_price: Decimal, mrp: Decimal | None) -> None:
    if mrp is not None and unit_price > mrp:
        raise ValidationFailedError(f"Price ₹{unit_price} is above MRP ₹{mrp}",
                                    unit_price=unit_price, mrp=mrp)


def _add_aliases(db: Session, medicine: Medicine, aliases: list[str]) -> None:
    for alias in {normalize_name(a) for a in aliases if a.strip()}:
        taken = db.scalar(select(MedicineAlias).where(MedicineAlias.alias == alias))
        if taken is not None and taken.medicine_id != medicine.id:
            raise ConflictError(f"Alias '{alias}' already belongs to another medicine", alias=alias)
        if taken is None:
            medicine.aliases.append(MedicineAlias(alias=alias))


def create_medicine(
    db: Session, data: dict[str, Any], *, aliases: list[str] = (), admin_id: int | None = None
) -> Medicine:
    """New catalogue item with zero stock (add stock with a restock)."""
    for field in ("sku", "name"):
        if db.scalar(select(Medicine).where(getattr(Medicine, field) == data[field])):
            raise ConflictError(f"A medicine with this {field} already exists", **{field: data[field]})
    _check_price(data["unit_price"], data.get("mrp"))
    medicine = Medicine(**data, stock=0)
    db.add(medicine)
    db.flush()
    _add_aliases(db, medicine, [*aliases, medicine.name])
    log_event(db, actor_type=ActorType.ADMIN, actor_id=admin_id, action="MEDICINE_CREATED",
              entity_type="medicine", entity_id=medicine.id, details={"sku": medicine.sku})
    db.flush()
    return medicine


def update_medicine(
    db: Session,
    medicine_id: int,
    changes: dict[str, Any],
    *,
    add_aliases: list[str] = (),
    admin_id: int | None = None,
) -> Medicine:
    """PATCH: only EDITABLE fields; stock changes go through restock/adjust instead."""
    medicine = get_medicine(db, medicine_id)
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise ValidationFailedError(f"Can't edit: {', '.join(sorted(unknown))}")
    _check_price(changes.get("unit_price", medicine.unit_price), changes.get("mrp", medicine.mrp))

    diff = {}
    for field, value in changes.items():
        if getattr(medicine, field) != value:
            diff[field] = {"from": getattr(medicine, field), "to": value}
            setattr(medicine, field, value)
    _add_aliases(db, medicine, list(add_aliases))
    if diff or add_aliases:
        log_event(db, actor_type=ActorType.ADMIN, actor_id=admin_id, action="MEDICINE_UPDATED",
                  entity_type="medicine", entity_id=medicine.id,
                  details={**diff, "added_aliases": list(add_aliases)})
    db.flush()
    return medicine
