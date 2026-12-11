"""Chat endpoints: the webhook (messages in), the WebSocket (replies out), simulator helpers."""

from __future__ import annotations

import logging
import secrets
import time
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agent import replies
from app.agent.graph import run_agent
from app.agent.memory import load_conversation
from app.api.deps import DbSession, get_session_factory
from app.auth import CurrentUser
from app.channels.simulator import SimulatorAdapter, make_payload, manager
from app.config import get_settings
from app.db.enums import MessageDirection
from app.db.models import Conversation, Message, Pharmacy
from app.errors import AppError, NotFoundError
from app.ratelimit import chat_limiter
from app.services.pharmacies import get_by_phone, normalize_phone

log = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])
adapter = SimulatorAdapter()


class Unauthorized(AppError):
    status_code = 401
    code = "UNAUTHORIZED"


def _out(text: str, **extra: Any) -> dict[str, Any]:
    return {"direction": "OUT", "text": text, **extra}


def _process(session_factory, pharmacy_id: int, message_id: int) -> dict[str, Any]:
    """Run the agent for one saved IN message and store the reply. Runs in a worker thread."""
    with session_factory() as db:
        incoming = db.get(Message, message_id)
        try:
            result = run_agent(db, pharmacy_id, incoming.text)
            incoming.intent = result.intent
            out = Message(conversation_id=incoming.conversation_id, direction=MessageDirection.OUT,
                          text=result.reply, intent=result.intent, trace={"steps": result.trace},
                          latency_ms=result.latency_ms)
        except Exception:
            log.exception("Agent failed on message %s", message_id)
            db.rollback()
            out = Message(conversation_id=incoming.conversation_id, direction=MessageDirection.OUT,
                          text=replies.error(), intent="ERROR")
        db.add(out)
        db.commit()
        return _out(out.text, id=out.id, intent=out.intent, latency_ms=out.latency_ms,
                    trace=out.trace, created_at=out.created_at.isoformat())


async def _process_and_push(session_factory, phone: str, pharmacy_id: int, message_id: int) -> None:
    reply = await run_in_threadpool(_process, session_factory, pharmacy_id, message_id)
    await adapter.send(phone, reply)


@router.post("/api/channels/simulator/webhook")
async def simulator_webhook(
    payload: dict[str, Any],
    background: BackgroundTasks,
    db: DbSession,
    session_factory: Annotated[Any, Depends(get_session_factory)],
    x_simulator_secret: Annotated[str | None, Header()] = None,
):
    """WhatsApp-format webhook. Answers fast; the agent runs in the background."""
    expected = get_settings().simulator_webhook_secret.get_secret_value()
    if not x_simulator_secret or not secrets.compare_digest(x_simulator_secret, expected):
        raise Unauthorized("Bad or missing X-Simulator-Secret header")
    return _accept(payload, background, db, session_factory)


class SendIn(BaseModel):
    phone: str
    text: str = Field(min_length=1, max_length=2000)


@router.post("/api/simulator/send")
async def simulator_send(body: SendIn, background: BackgroundTasks, db: DbSession,
                         session_factory: Annotated[Any, Depends(get_session_factory)], _: CurrentUser):
    """Used by the React simulator (logged-in staff), so the webhook secret never reaches the browser."""
    payload = make_payload(normalize_phone(body.phone), body.text, f"sim-{uuid.uuid4().hex[:16]}", int(time.time()))
    return _accept(payload, background, db, session_factory)


def _accept(payload: dict[str, Any], background: BackgroundTasks, db, session_factory) -> dict[str, Any]:
    accepted = duplicates = unknown = limited = 0
    for msg in adapter.parse(payload):
        if db.scalar(select(Message.id).where(Message.external_id == msg.external_id)):
            duplicates += 1  # WhatsApp retries webhooks: never answer twice
            continue
        if not chat_limiter.allow(normalize_phone(msg.phone)):
            limited += 1  # protects the LLM budget on the public demo
            background.add_task(adapter.send, normalize_phone(msg.phone),
                                _out("You're sending messages very fast 🙂 Please wait a minute and try again."))
            continue
        pharmacy = get_by_phone(db, msg.phone)
        if pharmacy is None:
            unknown += 1
            background.add_task(adapter.send, normalize_phone(msg.phone), _out(replies.not_registered()))
            continue
        conv = load_conversation(db, pharmacy.id)
        incoming = Message(conversation_id=conv.id, direction=MessageDirection.IN,
                           external_id=msg.external_id, text=msg.text)
        db.add(incoming)
        db.commit()
        accepted += 1
        background.add_task(_process_and_push, session_factory, pharmacy.phone, pharmacy.id, incoming.id)
    return {"status": "ok", "accepted": accepted, "duplicates": duplicates, "unknown": unknown, "limited": limited}


@router.websocket("/ws/chat/{phone}")
async def chat_socket(websocket: WebSocket, phone: str):
    """The simulator listens here for bot replies to this phone number."""
    phone = normalize_phone(phone)
    await manager.connect(phone, websocket)
    try:
        while True:
            await websocket.receive_text()  # keep-alive pings; nothing to do
    except WebSocketDisconnect:
        manager.disconnect(phone, websocket)


@router.get("/api/simulator/pharmacies")
def simulator_pharmacies(db: DbSession):
    """Phone list for the simulator dropdown (demo pharmacies first)."""
    rows = db.scalars(select(Pharmacy).where(Pharmacy.is_active.is_(True)).order_by(Pharmacy.id))
    return [{"id": p.id, "name": p.name, "phone": p.phone, "tier": p.tier, "zone": p.zone} for p in rows]


@router.get("/api/simulator/conversations/{phone}/messages")
def simulator_messages(phone: str, db: DbSession, limit: int = 100):
    """Chat history (including the agent trace of each reply), oldest first."""
    pharmacy = get_by_phone(db, phone)
    if pharmacy is None:
        raise NotFoundError("Pharmacy not found", phone=phone)
    conv = db.scalar(select(Conversation).where(Conversation.pharmacy_id == pharmacy.id))
    if conv is None:
        return {"state": "IDLE", "messages": []}
    rows = db.scalars(select(Message).where(Message.conversation_id == conv.id)
                      .order_by(Message.id.desc()).limit(min(limit, 500)))
    messages = [{"id": m.id, "direction": m.direction, "text": m.text, "intent": m.intent,
                 "latency_ms": m.latency_ms, "trace": m.trace, "created_at": m.created_at.isoformat()}
                for m in reversed(list(rows))]
    return {"state": conv.state, "draft": conv.draft, "messages": messages}
