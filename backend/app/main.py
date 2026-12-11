"""FastAPI entry point.

Run from the backend/ folder:
    uvicorn app.main:app --reload
Then open http://localhost:8000/docs
"""

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api import admin_medicines, admin_orders, admin_pharmacies, chat
from app.config import get_settings
from app.db.session import get_db
from app.errors import register_error_handlers


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Conversational ordering + medicine information for pharma distributors.",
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
    for module in (admin_orders, admin_medicines, admin_pharmacies, chat):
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
