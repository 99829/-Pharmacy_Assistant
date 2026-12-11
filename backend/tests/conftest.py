"""Shared test fixtures. pytest loads this file automatically before any test.

Fixtures (ask for them by name in a test's arguments):
    db          empty database (all tables, no rows)
    seeded_db   database with the demo master data (40 pharmacies, 62 medicines, ...)
    client      FastAPI TestClient whose endpoints use the seeded test database
    today       the fixed "today" the seed data was built for

Every test gets its OWN fresh database file in a temp folder, so tests can't
affect each other, and they never touch backend/pharma.sqlite.
"""

import os
import shutil
import tempfile
from collections.abc import Iterator
from datetime import date
from pathlib import Path

# --- Safety net: before the app is imported, point it at a throwaway database. ---
# app.db.session creates its engine at import time from DATABASE_URL, so this must
# run first. Environment variables take priority over backend/.env.
_SAFETY_DIR = Path(tempfile.mkdtemp(prefix="pharma-tests-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_SAFETY_DIR / 'unused.sqlite').as_posix()}"
os.environ["APP_ENV"] = "test"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.api.deps import get_session_factory, get_today  # noqa: E402
from app.auth import get_current_user  # noqa: E402
from app.db.enums import AdminRole  # noqa: E402
from app.db.models import AdminUser  # noqa: E402
from app.db.session import build_engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from scripts.seed import seed_master_data  # noqa: E402

TEST_TODAY = date(2026, 12, 10)


def _sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


# ---------------------------------------------------------------------------
# Seeded template: built ONCE per test run, then copied for each test.
# Seeding takes ~1s (password hashing, 62 medicines); copying a file takes ~1ms.
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def _seeded_template(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("template") / "seeded.sqlite"
    engine = build_engine(_sqlite_url(path))
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_master_data(session, seed=42, pharmacy_count=40, today=TEST_TODAY)
    engine.dispose()  # closes connections and flushes the WAL file into the main file
    return path


# ---------------------------------------------------------------------------
# Per-test databases
# ---------------------------------------------------------------------------


@pytest.fixture
def today() -> date:
    return TEST_TODAY


@pytest.fixture
def empty_engine(tmp_path) -> Iterator[Engine]:
    engine = build_engine(_sqlite_url(tmp_path / "empty.sqlite"))
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def seeded_engine(tmp_path, _seeded_template) -> Iterator[Engine]:
    path = tmp_path / "seeded.sqlite"
    shutil.copyfile(_seeded_template, path)
    engine = build_engine(_sqlite_url(path))
    yield engine
    engine.dispose()


@pytest.fixture
def db(empty_engine) -> Iterator[Session]:
    """A session on an empty database (tables exist, no rows)."""
    with Session(empty_engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def seeded_db(seeded_engine) -> Iterator[Session]:
    """A session on a database that already holds the demo master data."""
    with Session(seeded_engine, expire_on_commit=False) as session:
        yield session


# ---------------------------------------------------------------------------
# API client
# ---------------------------------------------------------------------------


@pytest.fixture
def client(seeded_engine) -> Iterator[TestClient]:
    """TestClient where every request's `get_db` uses the seeded test database."""
    TestSession = sessionmaker(bind=seeded_engine, autoflush=False, expire_on_commit=False)

    def override_get_db() -> Iterator[Session]:
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: TestSession
    with TestSession() as s:  # the admin API needs a logged-in user
        admin = s.scalar(select(AdminUser).where(AdminUser.role == AdminRole.ADMIN))
    app.dependency_overrides[get_current_user] = lambda: admin
    app.dependency_overrides[get_today] = lambda: TEST_TODAY  # statuses don't drift with the calendar
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Rate limits are process-wide; give every test a clean slate."""
    from app.ratelimit import ask_limiter, chat_limiter

    chat_limiter.clear()
    ask_limiter.clear()
