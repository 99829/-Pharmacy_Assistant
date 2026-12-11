"""Demo-only admin tools: put the public demo back to a clean, known state."""

import threading
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends

from app.api.deps import ERROR_RESPONSES, get_session_factory
from app.auth import AdminOnly
from app.errors import ConflictError
from app.ratelimit import ask_limiter, chat_limiter

router = APIRouter(prefix="/api/admin/demo", tags=["admin: demo"], responses=ERROR_RESPONSES)

RESET_MONTHS = 1  # one month of orders keeps the reset to about a minute
_lock = threading.Lock()
_status: dict[str, Any] = {"running": False, "finished_at": None, "error": None}


def reset_demo(session_factory, months: int = RESET_MONTHS) -> None:
    """Wipe demo data (keeps logins + knowledge base) and seed it again."""
    from scripts.seed import KB_TABLES, reset_database, seed_master_data
    from scripts.seed_orders import seed_order_history

    try:
        with session_factory() as db:
            reset_database(db, keep=KB_TABLES | {"admin_users"})
            seed_master_data(db)
            if months:
                seed_order_history(db, months=months)
        chat_limiter.clear()
        ask_limiter.clear()
        _status["error"] = None
    except Exception as exc:  # noqa: BLE001 - show the failure on the Settings page
        _status["error"] = str(exc)[:300]
    finally:
        _status.update(running=False, finished_at=datetime.now(timezone.utc).isoformat())
        _lock.release()


@router.post("/reset", status_code=202)
def start_reset(background: BackgroundTasks, _: AdminOnly,
                session_factory: Annotated[Any, Depends(get_session_factory)]):
    if not _lock.acquire(blocking=False):
        raise ConflictError("A reset is already running")
    _status.update(running=True, error=None)
    background.add_task(reset_demo, session_factory)
    return {"status": "started", "months": RESET_MONTHS}


@router.get("/status")
def reset_status(_: AdminOnly):
    return _status
