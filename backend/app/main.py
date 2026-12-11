"""FastAPI entry point.

Run from the backend/ folder:
    uvicorn app.main:app --reload
Then open http://localhost:8000/docs
"""

import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api import admin_demo, admin_kb, admin_medicines, admin_orders, admin_pharmacies, auth_routes, chat
from app.api.deps import get_session_factory
from app.auth import get_current_user
from app.events import bus
from app.notifications import run_notifier
from app.config import get_settings
from app.db.session import get_db
from app.errors import register_error_handlers


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start the event bus and the pharmacy notifier with the server."""
    bus.bind(asyncio.get_running_loop())
    factory = lambda: app.dependency_overrides.get(get_session_factory, get_session_factory)()  # noqa: E731
    task = asyncio.create_task(run_notifier(factory))
    yield
    task.cancel()


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Conversational ordering + medicine information for pharma distributors.",
        lifespan=lifespan,
    )

    # Allow the React dashboard (different port/domain) to call this API.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_error_handlers(app)
    # Admin API needs a logged-in user; chat/simulator/auth routes are open.
    for module in (admin_orders, admin_medicines, admin_pharmacies, admin_kb, admin_demo):
        app.include_router(module.router, dependencies=[Depends(get_current_user)])
    for module in (auth_routes, chat):
        app.include_router(module.router)

    @app.get("/health", tags=["system"])
    def health(db: Session = Depends(get_db)) -> dict[str, str]:
        """Check that the server and the database are up. Used by hosting platforms too."""
        try:
            db.execute(text("SELECT 1"))
            database = "ok"
        except SQLAlchemyError:
            database = "unavailable"

        return {
            "status": "ok" if database == "ok" else "degraded",
            "database": database,
            "env": settings.app_env,
            "version": settings.app_version,
        }

    return app


app = create_app()
