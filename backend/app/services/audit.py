"""Audit log: a permanent record of who did what, and when.

Every important change (order placed, stock restocked, settings changed, ...)
writes one row. Rows are only ever added, never edited or deleted.
"""

from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ActorType
from app.db.models import AuditLog


def log_event(
    db: Session,
    *,
    actor_type: ActorType,
    action: str,
    entity_type: str,
    entity_id: int | None = None,
    actor_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit entry to the current transaction (the caller commits).

    `details` may contain Decimal, date, datetime, enums... they are converted to
    JSON-safe values (e.g. Decimal("15.00") -> "15.00").
    """
    entry = AuditLog(
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=to_jsonable_python(details) if details is not None else None,
    )
    db.add(entry)
    db.flush()  # assigns entry.id now, still inside the caller's transaction
    return entry


def list_events(
    db: Session, *, entity_type: str, entity_id: int | None = None, limit: int = 100
) -> list[AuditLog]:
    """History for one thing (e.g. an order's timeline), oldest first."""
    query = select(AuditLog).where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        query = query.where(AuditLog.entity_id == entity_id)
    return list(db.scalars(query.order_by(AuditLog.created_at, AuditLog.id).limit(limit)))
