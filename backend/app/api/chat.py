"""Chat endpoints.

- Webhook: WhatsApp-format messages in (secret header).
- Pharmacy app (/api/pharmacy/*, /ws/pharmacy): a pharmacy logs in with its phone and sees only its own chat.
- Staff (/api/admin/conversations/*, /ws/admin/chat/{phone}): watch any chat live, with the agent trace.
"""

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
from app.auth import CurrentPharmacy, CurrentUser, create_pharmacy_token, pharmacy_from_token, user_from_token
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


def watch_key(phone: str) -> str:
    """Staff watching a pharmacy's chat listen on a separate channel (they also get the trace)."""
    return f"watch:{phone}"


def public(message: dict[str, Any]) -> dict[str, Any]:
    """What the pharmacy sees: the reply, never the agent's internals (intent, trace, timings)."""
    return {k: v for k, v in message.items() if k not in ("trace", "intent", "latency_ms")}


async def _process_and_push(session_factory, phone: str, pharmacy_id: int, message_id: int) -> None:
    reply = await run_in_threadpool(_process, session_factory, pharmacy_id, message_id)
    await adapter.send(phone, public(reply))
    await manager.push(watch_key(phone), reply)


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
        # staff see the pharmacy's message live, then the agent's reply when it's ready
        background.add_task(manager.push, watch_key(pharmacy.phone), _message_out(incoming))
        background.add_task(_process_and_push, session_factory, pharmacy.phone, pharmacy.id, incoming.id)
    return {"status": "ok", "accepted": accepted, "duplicates": duplicates, "unknown": unknown, "limited": limited}


def _message_out(m: Message) -> dict[str, Any]:
    return {"id": m.id, "direction": m.direction, "text": m.text, "intent": m.intent,
            "latency_ms": m.latency_ms, "trace": m.trace, "created_at": m.created_at.isoformat()}


def history(db, pharmacy: Pharmacy, limit: int = 100, *, internals: bool = True) -> dict[str, Any]:
    """Chat history, oldest first. `internals=False` hides the agent trace (pharmacy view)."""
    conv = db.scalar(select(Conversation).where(Conversation.pharmacy_id == pharmacy.id))
    if conv is None:
        return {"state": "IDLE", "messages": []}
    rows = db.scalars(select(Message).where(Message.conversation_id == conv.id)
                      .order_by(Message.id.desc()).limit(min(limit, 500)))
    messages = [_message_out(m) for m in reversed(list(rows))]
    if not internals:
        return {"messages": [public(m) for m in messages]}
    return {"state": conv.state, "draft": conv.draft, "messages": messages}


async def _hold(websocket: WebSocket, key: str) -> None:
    await manager.connect(key, websocket)
    try:
        while True:
            await websocket.receive_text()  # keep-alive pings; nothing to do
    except WebSocketDisconnect:
        manager.disconnect(key, websocket)


def _socket_auth(check, token: str, session_factory):
    with session_factory() as db:
        try:
            return check(db, token)
        except AppError:
            return None


# --------------------------------------------------------------------------- pharmacy app (/chat)

class PharmacyLoginIn(BaseModel):
    phone: str = Field(min_length=10, max_length=20)


class SendIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


def _pharmacy_out(p: Pharmacy) -> dict[str, Any]:
    return {"id": p.id, "name": p.name, "phone": p.phone, "tier": p.tier}


@router.get("/api/pharmacy/demo-accounts")
def demo_accounts(db: DbSession):
    """A few registered pharmacies to log in as (demo only; real login would be phone + OTP)."""
    rows = db.scalars(select(Pharmacy).where(Pharmacy.is_active.is_(True)).order_by(Pharmacy.id).limit(5))
    return [_pharmacy_out(p) for p in rows]


@router.post("/api/pharmacy/login")
def pharmacy_login(body: PharmacyLoginIn, db: DbSession):
    pharmacy = get_by_phone(db, body.phone)
    if pharmacy is None or not pharmacy.is_active:
        raise Unauthorized("This number isn't registered with the distributor")
    return {"access_token": create_pharmacy_token(pharmacy), "pharmacy": _pharmacy_out(pharmacy)}


@router.get("/api/pharmacy/messages")
def pharmacy_messages(pharmacy: CurrentPharmacy, db: DbSession, limit: int = 100):
    return history(db, pharmacy, limit, internals=False)


@router.post("/api/pharmacy/send")
async def pharmacy_send(body: SendIn, pharmacy: CurrentPharmacy, background: BackgroundTasks, db: DbSession,
                        session_factory: Annotated[Any, Depends(get_session_factory)]):
    """The pharmacy app sends through the same WhatsApp-format path as the webhook."""
    payload = make_payload(pharmacy.phone, body.text, f"app-{uuid.uuid4().hex[:16]}", int(time.time()))
    return _accept(payload, background, db, session_factory)


@router.websocket("/ws/pharmacy")
async def pharmacy_socket(websocket: WebSocket, session_factory: Annotated[Any, Depends(get_session_factory)],
                          token: str = ""):
    """The pharmacy's own replies (no internals)."""
    pharmacy = _socket_auth(pharmacy_from_token, token, session_factory)
    if pharmacy is None:
        await websocket.close(code=4401)
        return
    await _hold(websocket, pharmacy.phone)


# --------------------------------------------------------------------------- staff: live conversations

@router.get("/api/admin/conversations/pharmacies")
def conversation_pharmacies(db: DbSession, _: CurrentUser):
    rows = db.scalars(select(Pharmacy).where(Pharmacy.is_active.is_(True)).order_by(Pharmacy.id))
    return [{**_pharmacy_out(p), "zone": p.zone} for p in rows]


@router.get("/api/admin/conversations/{phone}/messages")
def conversation_messages(phone: str, db: DbSession, _: CurrentUser, limit: int = 100):
    pharmacy = get_by_phone(db, phone)
    if pharmacy is None:
        raise NotFoundError("Pharmacy not found", phone=phone)
    return history(db, pharmacy, limit)


@router.websocket("/ws/admin/chat/{phone}")
async def watch_socket(websocket: WebSocket, phone: str, session_factory: Annotated[Any, Depends(get_session_factory)],
                       token: str = ""):
    """Staff watch one pharmacy's chat live, including the agent trace."""
    if _socket_auth(user_from_token, token, session_factory) is None:
        await websocket.close(code=4401)
        return
    await _hold(websocket, watch_key(normalize_phone(phone)))
