from datetime import date
from decimal import Decimal

from app.db.enums import ActorType, OrderStatus
from app.services.audit import list_events, log_event


def test_log_event_stores_json_safe_details(db):
    entry = log_event(
        db,
        actor_type=ActorType.AGENT,
        action="ORDER_PLACED",
        entity_type="ORDER",
        entity_id=125,
        details={"total": Decimal("2454.38"), "status": OrderStatus.PLACED, "day": date(2026, 12, 10)},
    )
    db.commit()

    assert entry.id is not None
    assert entry.details == {"total": "2454.38", "status": "PLACED", "day": "2026-12-10"}


def test_list_events_returns_one_entitys_history_in_order(db):
    for action in ["ORDER_PLACED", "ORDER_DISPATCHED", "ORDER_DELIVERED"]:
        log_event(db, actor_type=ActorType.ADMIN, action=action, entity_type="ORDER", entity_id=1)
    log_event(db, actor_type=ActorType.ADMIN, action="ORDER_PLACED", entity_type="ORDER", entity_id=2)
    db.commit()

    history = list_events(db, entity_type="ORDER", entity_id=1)
    assert [e.action for e in history] == ["ORDER_PLACED", "ORDER_DISPATCHED", "ORDER_DELIVERED"]
