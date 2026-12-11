"""Conversation state store: one row per pharmacy (state + draft JSON + context)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ConversationState
from app.db.models import Conversation, utcnow
from app.services.settings_service import get_typed


def load_conversation(db: Session, pharmacy_id: int) -> Conversation:
    conv = db.scalar(select(Conversation).where(Conversation.pharmacy_id == pharmacy_id))
    if conv is None:
        conv = Conversation(pharmacy_id=pharmacy_id, state=ConversationState.IDLE, context={})
        db.add(conv)
        db.flush()
    return conv


def is_expired(conv: Conversation, now: datetime | None = None) -> bool:
    return (conv.state != ConversationState.IDLE and conv.draft_expires_at is not None
            and conv.draft_expires_at < (now or utcnow()))


def save_conversation(db: Session, conv: Conversation, *, state: str, draft: dict[str, Any] | None,
                      context: dict[str, Any]) -> None:
    conv.state = ConversationState(state)
    conv.draft = draft if state != ConversationState.IDLE else None
    conv.draft_expires_at = (
        utcnow() + timedelta(minutes=get_typed(db, "draft_ttl_minutes")) if conv.draft else None
    )
    conv.context = dict(context)  # new object so SQLAlchemy notices the JSON change
    db.flush()
