"""Tell the pharmacy on chat when staff change its order (dispatched, delivered, ...).

Listens on the event bus. Changes made by the agent itself (the pharmacy
cancelling on chat) are skipped: the bot already replied there.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi.concurrency import run_in_threadpool

from app.agent.memory import load_conversation
from app.agent.replies import inr
from app.channels.simulator import SimulatorAdapter
from app.db.enums import ActorType, MessageDirection
from app.db.models import Message, Pharmacy
from app.events import bus

log = logging.getLogger(__name__)
adapter = SimulatorAdapter()

TEMPLATES = {
    ("ON_HOLD", "PLACED"): "✅ Good news! Order *{n}* ({total}) is approved and being packed.",
    ("PLACED", "DISPATCHED"): "🚚 Order *{n}* has been dispatched and is on the way.",
    ("DISPATCHED", "DELIVERED"): "📦 Order *{n}* has been delivered. Thank you!",
    ("ON_HOLD", "CANCELLED"): "❌ Order *{n}* could not be approved{why}. Please call us for help.",
    ("PLACED", "CANCELLED"): "❌ Order *{n}* has been cancelled by our team{why}.",
}


def _save(session_factory, pharmacy_id: int, text: str) -> tuple[str, dict]:
    with session_factory() as db:
        conv = load_conversation(db, pharmacy_id)
        msg = Message(conversation_id=conv.id, direction=MessageDirection.OUT, text=text, intent="NOTIFICATION")
        db.add(msg)
        db.commit()
        phone = db.get(Pharmacy, pharmacy_id).phone
        return phone, {"direction": "OUT", "id": msg.id, "text": text, "intent": "NOTIFICATION",
                       "created_at": msg.created_at.isoformat()}


async def run_notifier(get_factory) -> None:
    queue = bus.subscribe()
    try:
        while True:
            evt = await queue.get()
            if evt["type"] != "order.status_changed" or evt.get("actor_type") == ActorType.AGENT:
                continue
            template = TEMPLATES.get((evt["from"], evt["to"]))
            if template is None:
                continue
            text = template.format(n=evt["order_number"], total=inr(evt["total"]),
                                   why=f" ({evt['reason']})" if evt.get("reason") else "")
            try:
                phone, payload = await run_in_threadpool(_save, get_factory(), evt["pharmacy_id"], text)
                await adapter.send(phone, payload)
            except Exception:
                log.exception("Could not notify pharmacy about %s", evt.get("order_number"))
    except asyncio.CancelledError:
        pass
    finally:
        bus.unsubscribe(queue)
