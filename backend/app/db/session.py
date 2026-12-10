"""Database connection.

- `engine`       : the connection to the database (one per app)
- `SessionLocal` : a factory that creates a Session (one per request / task)
- `get_db()`     : FastAPI dependency that gives an endpoint a Session and
                   always closes it afterwards
"""

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


def build_engine(database_url: str) -> Engine:
    """Create an engine. Works for both SQLite (local) and PostgreSQL (deployed)."""
    is_sqlite = database_url.startswith("sqlite")

    engine = create_engine(
        database_url,
        # SQLite: allow use from FastAPI's worker threads.
        connect_args={"check_same_thread": False} if is_sqlite else {},
        # Test a pooled connection before using it (avoids "connection closed" errors).
        pool_pre_ping=True,
    )

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            # SQLite ignores foreign keys unless you switch them on, per connection.
            cursor.execute("PRAGMA foreign_keys=ON")
            # Readers don't block the writer (API + background agent at the same time).
            cursor.execute("PRAGMA journal_mode=WAL")
            # If the file is briefly locked (e.g. by OneDrive), wait up to 5s instead of failing.
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


engine = build_engine(get_settings().database_url)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,  # we decide when to send changes to the DB
    expire_on_commit=False,  # objects stay readable after commit
)


def get_db() -> Iterator[Session]:
    """Give one Session to a request, then always close it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
