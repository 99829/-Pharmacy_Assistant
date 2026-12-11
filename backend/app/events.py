"""In-process event bus: services announce what happened, the dashboard hears it live.

Services call `emit(db, type, data)`. Events wait in the session until COMMIT,
so a rolled-back order is never announced. Then they go to every subscriber
(the admin WebSockets, the pharmacy notifier) on the server's event loop.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.db.models import utcnow

log = logging.getLogger(__name__)


class EventBus:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queues: set[asyncio.Queue] = set()

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self.queues.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self.queues.discard(queue)

    def publish(self, evt: dict[str, Any]) -> None:
        """Thread-safe: services run in worker threads, subscribers on the loop."""
        if self.loop is None or self.loop.is_closed():
            return
        for queue in list(self.queues):
            self.loop.call_soon_threadsafe(self._put, queue, evt)

    @staticmethod
    def _put(queue: asyncio.Queue, evt: dict[str, Any]) -> None:
        if not queue.full():
            queue.put_nowait(evt)


bus = EventBus()


def emit(db: Session, type_: str, **data: Any) -> None:
    db.info.setdefault("pending_events", []).append({"type": type_, "at": utcnow().isoformat(), **data})


@event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session) -> None:
    for evt in session.info.pop("pending_events", []):
        bus.publish(evt)


@event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    session.info.pop("pending_events", None)
